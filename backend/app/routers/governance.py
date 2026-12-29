from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.pagination import paginate_query
from app.models import (
    AuditTask,
    CustomSensitiveTerm,
    DesensitizationVault,
    OutboundAPIAuditLog,
    SystemSetting,
    User,
)
from app.schemas import BatchDeleteRequest, SensitiveTermCreate, SystemSettingsUpdate
from app.services.llm_client import load_llm_config

router = APIRouter(prefix="/api/governance", tags=["Governance & Security"])


@router.get("/users")
def list_users(db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "role": u.role,
            "department": u.department,
        }
        for u in users
    ]


@router.get("/outbound-logs")
def list_outbound_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == (x_user or "legal")).first()
    if user and user.role == "BUSINESS":
        raise HTTPException(status_code=403, detail="权限不足：仅管理员或法务可查看出境脱敏审计日志")

    q = db.query(OutboundAPIAuditLog)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(
            or_(
                OutboundAPIAuditLog.provider_model.ilike(kw),
                OutboundAPIAuditLog.stage.ilike(kw),
                OutboundAPIAuditLog.sent_desensitized_payload.ilike(kw),
            )
        )
    logs, meta = paginate_query(q.order_by(OutboundAPIAuditLog.created_at.desc()), page=page, page_size=page_size)
    task_map = {t.id: t.file_name for t in db.query(AuditTask).all()}
    items = [
        {
            "id": lg.id,
            "task_id": lg.task_id,
            "file_name": task_map.get(lg.task_id, ""),
            "provider_model": lg.provider_model,
            "stage": lg.stage,
            "sent_desensitized_payload": lg.sent_desensitized_payload,
            "prompt_tokens": lg.prompt_tokens,
            "completion_tokens": lg.completion_tokens,
            "latency_ms": lg.latency_ms,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in logs
    ]
    return {"items": items, **meta}


@router.get("/sensitive-terms")
def list_sensitive_terms(
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    keyword: str = Query(""),
    db: Session = Depends(get_db),
):
    q = db.query(CustomSensitiveTerm)
    if keyword.strip():
        q = q.filter(CustomSensitiveTerm.term.ilike(f"%{keyword.strip()}%"))
    terms, meta = paginate_query(q.order_by(CustomSensitiveTerm.created_at.desc()), page=page, page_size=page_size)
    items = [
        {
            "id": t.id,
            "term": t.term,
            "entity_type": t.entity_type,
            "is_whitelist": t.is_whitelist,
        }
        for t in terms
    ]
    return {"items": items, **meta}


@router.post("/sensitive-terms")
def add_sensitive_term(body: SensitiveTermCreate, db: Session = Depends(get_db)):
    term_str = body.term.strip()
    if not term_str:
        raise HTTPException(status_code=400, detail="词条不能为空")
    existing = db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.term == term_str).first()
    if existing:
        existing.entity_type = body.entity_type
        existing.is_whitelist = body.is_whitelist
        db.commit()
        return {"id": existing.id, "term": existing.term}
    t = CustomSensitiveTerm(
        term=term_str,
        entity_type=body.entity_type,
        is_whitelist=body.is_whitelist,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return {"id": t.id, "term": t.term}


@router.delete("/sensitive-terms/{term_id}")
def delete_sensitive_term(term_id: str, db: Session = Depends(get_db)):
    t = db.get(CustomSensitiveTerm, term_id)
    if not t:
        raise HTTPException(status_code=404, detail="词条不存在")
    db.delete(t)
    db.commit()
    return {"ok": True}


@router.post("/sensitive-terms/batch-delete")
def batch_delete_sensitive_terms(body: BatchDeleteRequest, db: Session = Depends(get_db)):
    if not body.ids:
        return {"deleted_count": 0}
    rows = db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.id.in_(body.ids)).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return {"deleted_count": len(rows)}


@router.get("/settings")
def get_system_settings(db: Session = Depends(get_db)):
    cfg = load_llm_config(db)
    ret_row = db.get(SystemSetting, "file_retention_days")
    ret_days = int(ret_row.value) if ret_row and ret_row.value.isdigit() else settings.file_retention_days
    masked_key = ""
    if cfg.api_key:
        masked_key = cfg.api_key[:4] + "****" + cfg.api_key[-4:] if len(cfg.api_key) > 10 else "****"
    return {
        "has_api_key": bool(cfg.api_key),
        "llm_api_key_masked": masked_key,
        "llm_base_url": cfg.base_url,
        "llm_main_model": cfg.main_model,
        "llm_verifier_model": cfg.verifier_model,
        "llm_fast_model": cfg.fast_model,
        "file_retention_days": ret_days,
        "presets": [
            {
                "name": "DeepSeek 官方 API",
                "base_url": "https://api.deepseek.com/v1",
                "main_model": "deepseek-chat",
                "verifier_model": "deepseek-reasoner",
                "fast_model": "deepseek-chat",
            },
            {
                "name": "阿里云百炼 · 通义千问 Qwen",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "main_model": "qwen-max",
                "verifier_model": "qwen-plus",
                "fast_model": "qwen-turbo",
            },
            {
                "name": "智谱清言 GLM",
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "main_model": "glm-4-plus",
                "verifier_model": "glm-4-plus",
                "fast_model": "glm-4-air",
            },
        ],
    }


@router.put("/settings")
def update_system_settings(
    body: SystemSettingsUpdate,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == (x_user or "legal")).first()
    if user and user.role == "BUSINESS":
        raise HTTPException(status_code=403, detail="权限不足：仅管理员或法务可修改模型与安全配置")

    updates = body.model_dump(exclude_unset=True)
    for k, v in updates.items():
        if v is None:
            continue
        val_str = str(v).strip()
        row = db.get(SystemSetting, k)
        if row:
            row.value = val_str
        else:
            db.add(SystemSetting(key=k, value=val_str))
    db.commit()
    return get_system_settings(db)


@router.post("/purge-expired")
def purge_expired_files_and_vaults(db: Session = Depends(get_db)):
    """Deletes expired local original files & clears expired desensitization mapping vaults."""
    now = datetime.now(timezone.utc)
    expired_tasks = (
        db.query(AuditTask)
        .filter(AuditTask.file_expires_at != None, AuditTask.file_expires_at < now)
        .all()
    )
    removed_files = 0
    for t in expired_tasks:
        p = Path(t.file_path)
        if p.exists():
            try:
                p.unlink()
                removed_files += 1
            except Exception:
                pass
    expired_vaults = (
        db.query(DesensitizationVault)
        .filter(DesensitizationVault.expires_at != None, DesensitizationVault.expires_at < now)
        .all()
    )
    cleared_vaults = 0
    for v in expired_vaults:
        if v.encrypted_mapping:
            v.encrypted_mapping = b""
            cleared_vaults += 1
    db.commit()
    return {"removed_files": removed_files, "cleared_vaults": cleared_vaults}
