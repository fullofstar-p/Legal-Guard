import time
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.pagination import paginate_query
from app.models import (
    AuditTask,
    CustomSensitiveTerm,
    OutboundAPIAuditLog,
    SystemSetting,
    User,
)
from app.schemas import (
    BatchDeleteRequest,
    LLMConnectionTestRequest,
    SensitiveTermCreate,
    SystemSettingsUpdate,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.services.llm_client import load_llm_config
from app.services.ocr_engine import get_ocr_capabilities
from app.services.scheduler import execute_purge_once

router = APIRouter(prefix="/api/governance", tags=["Governance & Security"])


def _require_admin_role(db: Session, x_user: Optional[str]) -> User:
    user = db.query(User).filter(User.username == (x_user or "legal")).first()
    if not user or user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="权限不足：仅系统管理员（ADMIN）可执行成员与角色管理操作")
    return user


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


@router.post("/users")
def create_user(
    body: UserCreateRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_admin_role(db, x_user)
    uname = body.username.strip().lower()
    if not uname or not body.display_name.strip():
        raise HTTPException(status_code=400, detail="登录账号与显示名称不能为空")
    role = body.role.strip().upper()
    if role not in {"ADMIN", "LEGAL", "BUSINESS"}:
        raise HTTPException(status_code=400, detail="角色必须为 ADMIN / LEGAL / BUSINESS")
    if db.query(User).filter(User.username == uname).first():
        raise HTTPException(status_code=400, detail=f"账号 {uname} 已存在")

    u = User(
        username=uname,
        display_name=body.display_name.strip(),
        role=role,
        department=body.department.strip() or "业务部门",
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "role": u.role,
        "department": u.department,
    }


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdateRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_admin_role(db, x_user)
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="成员不存在")
    if body.display_name is not None and body.display_name.strip():
        u.display_name = body.display_name.strip()
    if body.department is not None:
        u.department = body.department.strip()
    if body.role is not None:
        role = body.role.strip().upper()
        if role not in {"ADMIN", "LEGAL", "BUSINESS"}:
            raise HTTPException(status_code=400, detail="无效角色")
        u.role = role
    db.commit()
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    admin = _require_admin_role(db, x_user)
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="成员不存在")
    if u.id == admin.id or u.username in {"admin", "legal"}:
        raise HTTPException(status_code=400, detail="不允许删除当前登录账号或系统内置核心角色")
    db.delete(u)
    db.commit()
    return {"ok": True}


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
    purge_flag = db.get(SystemSetting, "auto_purge_enabled")
    auto_purge_enabled = True if (not purge_flag or purge_flag.value.lower() != "false") else False
    last_purge_at = db.get(SystemSetting, "last_purge_at")
    last_purge_summary = db.get(SystemSetting, "last_purge_summary")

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
        "auto_purge_enabled": auto_purge_enabled,
        "last_purge_at": last_purge_at.value if last_purge_at else None,
        "last_purge_summary": last_purge_summary.value if last_purge_summary else "尚未执行定时清理",
        "ocr_capabilities": get_ocr_capabilities(),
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
        if isinstance(v, bool):
            val_str = "true" if v else "false"
        else:
            val_str = str(v).strip()
        row = db.get(SystemSetting, k)
        if row:
            row.value = val_str
        else:
            db.add(SystemSetting(key=k, value=val_str))
    db.commit()
    return get_system_settings(db)


@router.post("/settings/test-connection")
def test_llm_connection(
    body: LLMConnectionTestRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == (x_user or "legal")).first()
    if user and user.role == "BUSINESS":
        raise HTTPException(status_code=403, detail="权限不足：仅管理员或法务可测试模型连接")

    cfg = load_llm_config(db)
    api_key = (body.llm_api_key or "").strip() or cfg.api_key
    base_url = ((body.llm_base_url or "").strip() or cfg.base_url).rstrip("/")
    model = (body.llm_main_model or "").strip() or cfg.main_model

    if not api_key:
        return {
            "ok": False,
            "model": model,
            "latency_ms": 0,
            "reply_preview": "",
            "error": "尚未填写 API Key，请先输入后再测试连通性（未填写时系统会自动使用本地演示引擎）",
        }

    url = f"{base_url}/chat/completions"
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 16,
                    "temperature": 0,
                    "messages": [{"role": "user", "content": "请仅回复 OK"}],
                },
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "model": model,
                    "latency_ms": latency_ms,
                    "reply_preview": "",
                    "error": f"HTTP {resp.status_code}: {resp.text[:220]}",
                }
            data = resp.json()
            reply = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            return {
                "ok": True,
                "model": model,
                "latency_ms": latency_ms,
                "reply_preview": reply[:60] or "OK",
                "error": "",
            }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "model": model,
            "latency_ms": latency_ms,
            "reply_preview": "",
            "error": str(exc)[:220],
        }


@router.post("/purge-expired")
def purge_expired_files_and_vaults(db: Session = Depends(get_db)):
    """Deletes expired local original files & clears expired desensitization mapping vaults."""
    return execute_purge_once(db)
