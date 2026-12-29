from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
from typing import List, Optional
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.pagination import paginate_query
from app.models import (
    AuditFinding,
    AuditTask,
    ComplianceRule,
    CustomSensitiveTerm,
    DesensitizationVault,
    DocumentBlock,
    RuleFeedbackExample,
    RuleSet,
    SystemSetting,
    User,
)
from app.schemas import BatchDeleteRequest, FindingReviewUpdate, FromSampleRequest, UpdateEntitiesRequest
from app.security import decrypt_mapping, encrypt_mapping
from app.services.audit_engine import run_dual_engine_audit
from app.services.confidence import verify_quote_grounding
from app.services.desensitizer import (
    CATEGORY_LABELS,
    DetectedEntity,
    apply_entity_list,
    detect_and_mask_blocks,
    dicts_to_entities,
    entities_to_dicts,
    restore_text,
)
from app.services.llm_client import load_llm_config
from app.services.ocr_engine import get_ocr_capabilities
from app.services.parser import parse_document
from app.services.report_exporter import (
    export_annotated_docx,
    export_findings_csv,
    export_printable_html_report,
    export_summary_report_docx,
)

router = APIRouter(prefix="/api/tasks", tags=["Audit Tasks"])


def _get_current_user(
    db: Session,
    x_user_username: Optional[str] = None,
) -> User:
    uname = (x_user_username or "legal").strip()
    user = db.query(User).filter(User.username == uname).first()
    if not user:
        user = db.query(User).first()
    if not user:
        raise HTTPException(status_code=500, detail="系统未初始化默认用户")
    return user


def _create_task_from_file(
    db: Session,
    *,
    user: User,
    src_path: Path,
    original_filename: str,
    rule_set_id: str,
    amount_strategy: str,
) -> AuditTask:
    rule_set = db.get(RuleSet, rule_set_id)
    if not rule_set:
        raise HTTPException(status_code=404, detail="未找到指定的合规规则集")

    parse_res = parse_document(src_path)
    if not parse_res.blocks:
        raise HTTPException(status_code=400, detail="文档中未解析到有效正文内容")

    terms = db.query(CustomSensitiveTerm).all()
    custom_terms = [(t.term, t.entity_type) for t in terms if not t.is_whitelist]
    whitelist = [t.term for t in terms if t.is_whitelist]

    raw_texts = [b.raw_text for b in parse_res.blocks]
    masked_texts, entities, mapping = detect_and_mask_blocks(
        raw_texts,
        amount_strategy=amount_strategy,
        custom_terms=custom_terms,
        whitelist=whitelist,
    )

    ret_row = db.get(SystemSetting, "file_retention_days")
    ret_days = int(ret_row.value) if ret_row and ret_row.value.isdigit() else settings.file_retention_days
    expires_at = datetime.now(timezone.utc) + timedelta(days=ret_days)
    ocr_note = f"（其中 {parse_res.ocr_pages_count} 页扫描件经本地 RapidOCR 识别）" if parse_res.ocr_pages_count else ""
    task = AuditTask(
        user_id=user.id,
        rule_set_id=rule_set.id,
        file_name=original_filename,
        file_ext=src_path.suffix.lower(),
        file_path=str(src_path),
        doc_type=rule_set.doc_type,
        party_stance=rule_set.party_stance,
        amount_strategy=amount_strategy,
        status="AWAITING_CONFIRM",
        progress_pct=25,
        progress_message=f"本地解析与三层实体脱敏已完成{ocr_note}，等待人工确认放行",
        has_tracked_changes=parse_res.has_tracked_changes,
        file_expires_at=expires_at,
    )
    db.add(task)
    db.flush()

    for pb, masked in zip(parse_res.blocks, masked_texts):
        db.add(
            DocumentBlock(
                task_id=task.id,
                order_index=pb.order_index,
                block_type=pb.block_type,
                section_path=pb.section_path,
                page_num=pb.page_num,
                xml_xpath=pb.xml_xpath,
                raw_text=pb.raw_text,
                desensitized_text=masked,
            )
        )

    vault = DesensitizationVault(
        task_id=task.id,
        encrypted_mapping=encrypt_mapping(mapping),
        entities_json=json.dumps(entities_to_dicts(entities), ensure_ascii=False),
        expires_at=expires_at,
    )
    db.add(vault)
    db.commit()
    db.refresh(task)
    return task


def _run_audit_background(task_id: str):
    db = SessionLocal()
    try:
        run_dual_engine_audit(db, task_id)
    finally:
        db.close()


@router.get("/dashboard")
def get_dashboard_stats(
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    task_q = db.query(AuditTask)
    if user.role == "BUSINESS":
        task_q = task_q.filter(AuditTask.user_id == user.id)
    tasks = task_q.all()
    task_ids = [t.id for t in tasks]

    high_risk_count = 0
    if task_ids:
        high_risk_count = (
            db.query(AuditFinding)
            .filter(
                AuditFinding.task_id.in_(task_ids),
                AuditFinding.severity == "HIGH",
                AuditFinding.status.in_(["NON_COMPLIANT", "MISSING"]),
                AuditFinding.human_review_status != "FALSE_POSITIVE",
            )
            .count()
        )

    published_rules = db.query(ComplianceRule).filter(ComplianceRule.status == "PUBLISHED").count()
    llm_cfg = load_llm_config(db)

    completed_durations = []
    for t in tasks:
        if t.completed_at and t.created_at:
            diff = (t.completed_at - t.created_at).total_seconds()
            if 0 < diff < 3600:
                completed_durations.append(diff)
    avg_sec = int(sum(completed_durations) / len(completed_durations)) if completed_durations else 42

    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
            "department": user.department,
        },
        "kpi": {
            "total_docs": len(tasks),
            "high_risk_intercepted": high_risk_count,
            "avg_seconds": avg_sec,
            "published_rules": published_rules,
        },
        "llm_mode": "LIVE" if llm_cfg.api_key else "DEMO",
        "llm_main_model": llm_cfg.main_model if llm_cfg.api_key else "本地演示推理引擎（未配置外部 API Key）",
        "ocr_capabilities": get_ocr_capabilities(),
        "samples": [
            {
                "key": "purchase_contract",
                "title": "2026年度IT设备采购框架合同_样本.docx",
                "desc": "含报价表格、违约金超限(35%)、质保不足(6个月)、缺失保密/廉洁条款、模糊知识产权及自动续约陷阱",
                "doc_type": "PURCHASE",
                "party_stance": "PARTY_A",
            },
            {
                "key": "tech_proposal",
                "title": "智慧园区数据平台技术方案_样本.docx",
                "desc": "含 AGPL-3.0 开源红线、99.999% SLA 超标承诺、缺失灾备方案及模糊验收措辞",
                "doc_type": "PROPOSAL",
                "party_stance": "NEUTRAL",
            },
            {
                "key": "bidding_pptx",
                "title": "智慧云底座招投标演示方案_样本.pptx",
                "desc": "PPTX 幻灯片方案样本，含原生架构表格、AGPL-3.0 闭源封装红线与 99.995% SLA 超标承诺",
                "doc_type": "PROPOSAL",
                "party_stance": "NEUTRAL",
            },
        ],
    }


@router.get("")
def list_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    status: str = Query(""),
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    q = db.query(AuditTask)
    if user.role == "BUSINESS":
        q = q.filter(AuditTask.user_id == user.id)
    if keyword.strip():
        q = q.filter(AuditTask.file_name.ilike(f"%{keyword.strip()}%"))
    if status.strip():
        q = q.filter(AuditTask.status == status.strip())

    tasks, meta = paginate_query(q.order_by(AuditTask.created_at.desc()), page=page, page_size=page_size)

    out = []
    for t in tasks:
        findings = db.query(AuditFinding).filter(AuditFinding.task_id == t.id).all()
        non_comp = sum(1 for f in findings if (f.human_override_status or f.status) == "NON_COMPLIANT")
        missing = sum(1 for f in findings if (f.human_override_status or f.status) == "MISSING")
        uncertain = sum(1 for f in findings if (f.human_override_status or f.status) == "UNCERTAIN")
        compliant = sum(1 for f in findings if (f.human_override_status or f.status) == "COMPLIANT")
        out.append(
            {
                "id": t.id,
                "file_name": t.file_name,
                "file_ext": t.file_ext,
                "doc_type": t.doc_type,
                "party_stance": t.party_stance,
                "amount_strategy": t.amount_strategy,
                "status": t.status,
                "progress_pct": t.progress_pct,
                "progress_message": t.progress_message,
                "used_demo_mode": t.used_demo_mode,
                "has_tracked_changes": t.has_tracked_changes,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                "summary": {
                    "non_compliant": non_comp,
                    "missing": missing,
                    "uncertain": uncertain,
                    "compliant": compliant,
                },
            }
        )
    return {"items": out, **meta}


@router.delete("/{task_id}")
def delete_task(
    task_id: str,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="审查任务不存在")
    if user.role == "BUSINESS" and task.user_id != user.id:
        raise HTTPException(status_code=403, detail="权限不足：仅可删除本人创建的审查任务")
    p = Path(task.file_path)
    if p.exists():
        try:
            p.unlink()
        except Exception:
            pass
    db.delete(task)
    db.commit()
    return {"ok": True}


@router.post("/batch-delete")
def batch_delete_tasks(
    body: BatchDeleteRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    user = _get_current_user(db, x_user)
    q = db.query(AuditTask).filter(AuditTask.id.in_(body.ids))
    if user.role == "BUSINESS":
        q = q.filter(AuditTask.user_id == user.id)
    tasks = q.all()
    for task in tasks:
        p = Path(task.file_path)
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
        db.delete(task)
    db.commit()
    return {"deleted_count": len(tasks)}


@router.post("/upload")
async def upload_and_desensitize(
    file: UploadFile = File(...),
    rule_set_id: str = Form(...),
    amount_strategy: str = Form("RANGE"),
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    orig_name = file.filename or "document.docx"
    ext = Path(orig_name).suffix.lower()
    if ext not in {".docx", ".pptx", ".pdf", ".txt", ".md"}:
        raise HTTPException(
            status_code=400,
            detail=f"暂不支持 {ext}，请上传 .docx / .pptx / .pdf / .txt / .md 文件",
        )

    dest = settings.data_path / "uploads" / f"{uuid.uuid4()}{ext}"
    with dest.open("wb") as fp:
        shutil.copyfileobj(file.file, fp)

    task = _create_task_from_file(
        db,
        user=user,
        src_path=dest,
        original_filename=orig_name,
        rule_set_id=rule_set_id,
        amount_strategy=amount_strategy,
    )
    return {"task_id": task.id, "status": task.status}


@router.post("/from-sample")
def create_from_sample(
    body: FromSampleRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    sample_map = {
        "purchase_contract": ("2026年度IT设备采购框架合同_样本.docx", "PURCHASE"),
        "tech_proposal": ("智慧园区数据平台技术方案_样本.docx", "PROPOSAL"),
        "bidding_pptx": ("智慧云底座招投标演示方案_样本.pptx", "PROPOSAL"),
    }
    if body.sample_key not in sample_map:
        raise HTTPException(status_code=400, detail="未知的样本标识")

    fname, default_doc_type = sample_map[body.sample_key]
    sample_src = settings.data_path / "sample_docs" / fname
    if not sample_src.exists():
        raise HTTPException(status_code=404, detail="演示样本文件未生成，请重启后端初始化")

    rule_set_id = body.rule_set_id
    if not rule_set_id:
        rs = db.query(RuleSet).filter(RuleSet.doc_type == default_doc_type, RuleSet.is_active == True).first()
        if not rs:
            rs = db.query(RuleSet).first()
        if not rs:
            raise HTTPException(status_code=404, detail="系统中暂无可用规则集")
        rule_set_id = rs.id

    dest = settings.data_path / "uploads" / f"{uuid.uuid4()}{sample_src.suffix.lower()}"
    shutil.copy2(sample_src, dest)

    task = _create_task_from_file(
        db,
        user=user,
        src_path=dest,
        original_filename=fname,
        rule_set_id=rule_set_id,
        amount_strategy=body.amount_strategy,
    )
    return {"task_id": task.id, "status": task.status}


@router.get("/{task_id}/desensitization")
def get_desensitization_preview(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    entities = json.loads(task.vault.entities_json or "[]")
    return {
        "task": {
            "id": task.id,
            "file_name": task.file_name,
            "doc_type": task.doc_type,
            "party_stance": task.party_stance,
            "amount_strategy": task.amount_strategy,
            "status": task.status,
            "has_tracked_changes": task.has_tracked_changes,
            "confirmed_at": task.vault.confirmed_at.isoformat() if task.vault.confirmed_at else None,
        },
        "entities": entities,
        "blocks": [
            {
                "id": b.id,
                "order_index": b.order_index,
                "block_type": b.block_type,
                "section_path": b.section_path,
                "page_num": b.page_num,
                "raw_text": b.raw_text,
                "desensitized_text": b.desensitized_text,
            }
            for b in blocks
        ],
    }


@router.put("/{task_id}/desensitization/entities")
def update_desensitization_entities(
    task_id: str,
    body: UpdateEntitiesRequest,
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    raw_texts = [b.raw_text for b in blocks]
    full_text = "\n".join(raw_texts)

    if body.entities:
        entities = [DetectedEntity(**e.model_dump()) for e in body.entities]
    else:
        entities = dicts_to_entities(json.loads(task.vault.entities_json or "[]"))

    # Add newly selected missed sensitive term
    if body.add_term and body.add_term.strip():
        term = body.add_term.strip()
        existing = next((e for e in entities if e.original == term), None)
        if existing:
            existing.enabled = True
        else:
            idx = len(entities) + 1
            etype = body.add_entity_type or "CUSTOM"
            ph = f"[自定义敏感词_{idx}]"
            entities.append(
                DetectedEntity(
                    id=f"ent_manual_{idx}",
                    original=term,
                    placeholder=ph,
                    entity_type=etype,
                    category_label=CATEGORY_LABELS.get(etype, "自定义敏感词"),
                    count=max(1, full_text.count(term)),
                    enabled=True,
                    source="MANUAL",
                )
            )
        if body.add_to_global_dict:
            if not db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.term == term).first():
                db.add(CustomSensitiveTerm(term=term, entity_type=body.add_entity_type, is_whitelist=False))

    # Optionally save a whitelisted term globally
    if body.whitelist_term and body.whitelist_term.strip():
        wterm = body.whitelist_term.strip()
        existing_wt = db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.term == wterm).first()
        if existing_wt:
            existing_wt.is_whitelist = True
        else:
            db.add(CustomSensitiveTerm(term=wterm, entity_type="CUSTOM", is_whitelist=True))

    masked_texts, mapping = apply_entity_list(raw_texts, entities)
    for blk, masked in zip(blocks, masked_texts):
        blk.desensitized_text = masked

    task.vault.encrypted_mapping = encrypt_mapping(mapping)
    task.vault.entities_json = json.dumps(entities_to_dicts(entities), ensure_ascii=False)
    db.commit()

    return get_desensitization_preview(task_id, db)


@router.post("/{task_id}/confirm-and-audit")
def confirm_desensitization_and_start_audit(
    task_id: str,
    background_tasks: BackgroundTasks,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务")

    # Enforce human confirmation stamp
    task.vault.confirmed_at = datetime.now(timezone.utc)
    task.vault.confirmed_by = user.display_name
    task.status = "AUDITING"
    task.progress_pct = 8
    task.progress_message = "脱敏已确认放行，正在启动双引擎合规审查..."
    db.commit()

    background_tasks.add_task(_run_audit_background, task.id)
    return {"task_id": task.id, "status": task.status}


@router.post("/{task_id}/re-audit")
def re_audit_task(
    task_id: str,
    background_tasks: BackgroundTasks,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    """Re-run dual-engine audit on an already desensitization-confirmed task (e.g. after rule/model update)."""
    user = _get_current_user(db, x_user)
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    if user.role == "BUSINESS" and task.user_id != user.id:
        raise HTTPException(status_code=403, detail="权限不足：仅可重新审查本人提交的任务")
    if not task.vault.confirmed_at:
        raise HTTPException(status_code=400, detail="该任务尚未完成脱敏放行确认，请先进入脱敏网关确认")

    task.status = "AUDITING"
    task.error_message = ""
    task.progress_pct = 8
    task.progress_message = "正在按最新规则集与模型配置重新执行双引擎审查..."
    db.commit()

    background_tasks.add_task(_run_audit_background, task.id)
    return {"task_id": task.id, "status": task.status}


@router.get("/{task_id}/status")
def get_task_status(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    return {
        "id": task.id,
        "status": task.status,
        "progress_pct": task.progress_pct,
        "progress_message": task.progress_message,
        "error_message": task.error_message,
        "used_demo_mode": task.used_demo_mode,
    }


@router.get("/{task_id}/review")
def get_review_workspace(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")

    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    findings = (
        db.query(AuditFinding)
        .filter(AuditFinding.task_id == task_id)
        .order_by(AuditFinding.created_at.asc())
        .all()
    )

    counts = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MISSING": 0, "UNCERTAIN": 0}
    high_risk_or_low_conf = 0
    findings_out = []

    substantive_pairs = [
        (b.id, b.raw_text) for b in blocks if b.block_type != "heading"
    ] or [(b.id, b.raw_text) for b in blocks]
    block_text_map = {b.id: b.raw_text for b in blocks}

    for f in findings:
        eff_status = f.human_override_status or f.status
        if f.human_review_status != "FALSE_POSITIVE":
            counts[eff_status] = counts.get(eff_status, 0) + 1
            if (eff_status != "COMPLIANT" and f.severity == "HIGH") or f.confidence_score < 0.65:
                high_risk_or_low_conf += 1

        try:
            breakdown = json.loads(f.confidence_breakdown_json or "{}")
        except Exception:
            breakdown = {}

        restored_quote = restore_text(f.quoted_text, mapping)

        # Self-healing anchor verification: ensure block_id accurately matches the restored quote
        # (fixes any legacy tasks audited before improved grounding, and prevents stale mis-anchors)
        resolved_block_id = f.block_id
        if eff_status == "MISSING":
            resolved_block_id = None
        elif restored_quote.strip():
            preferred = {f.block_id} if f.block_id and f.block_id in block_text_map else None
            _, _, re_bid, breaker = verify_quote_grounding(
                restored_quote,
                substantive_pairs,
                eff_status,
                preferred_block_ids=preferred,
            )
            if not breaker and re_bid:
                resolved_block_id = re_bid
            elif breaker:
                resolved_block_id = None

        findings_out.append(
            {
                "id": f.id,
                "rule_id": f.rule_id,
                "block_id": resolved_block_id,
                "engine_source": f.engine_source,
                "rule_code": f.rule_code,
                "rule_title": f.rule_title,
                "status": f.status,
                "effective_status": eff_status,
                "severity": f.severity,
                "confidence_score": f.confidence_score,
                "confidence_pct": int(round(f.confidence_score * 100)),
                "confidence_level": f.confidence_level,
                "confidence_breakdown": breakdown,
                "quoted_text": restored_quote,
                "analysis": restore_text(f.analysis, mapping),
                "suggestion": restore_text(f.suggestion, mapping),
                "verifier_verdict": f.verifier_verdict,
                "verifier_notes": restore_text(f.verifier_notes, mapping),
                "source_citation": f.source_citation,
                "human_review_status": f.human_review_status,
                "human_override_status": f.human_override_status,
                "human_notes": f.human_notes,
            }
        )

    # Sort findings: High risk & low confidence first, compliant last
    priority_status = {"NON_COMPLIANT": 0, "MISSING": 1, "UNCERTAIN": 2, "COMPLIANT": 3}
    priority_sev = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    findings_out.sort(
        key=lambda x: (
            1 if x["human_review_status"] == "FALSE_POSITIVE" else 0,
            priority_status.get(x["effective_status"], 4),
            priority_sev.get(x["severity"], 3),
            x["confidence_score"],
        )
    )

    return {
        "task": {
            "id": task.id,
            "file_name": task.file_name,
            "file_ext": task.file_ext,
            "doc_type": task.doc_type,
            "party_stance": task.party_stance,
            "status": task.status,
            "used_demo_mode": task.used_demo_mode,
            "has_tracked_changes": task.has_tracked_changes,
            "can_export_annotated_docx": task.file_ext == ".docx",
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        },
        "counts": {
            "total": len(findings_out),
            "compliant": counts["COMPLIANT"],
            "non_compliant": counts["NON_COMPLIANT"],
            "missing": counts["MISSING"],
            "uncertain": counts["UNCERTAIN"],
            "focus_high_or_low_conf": high_risk_or_low_conf,
        },
        "blocks": [
            {
                "id": b.id,
                "order_index": b.order_index,
                "block_type": b.block_type,
                "section_path": b.section_path,
                "page_num": b.page_num,
                "text": b.raw_text,  # Locally restored original document text
            }
            for b in blocks
        ],
        "findings": findings_out,
    }


@router.patch("/{task_id}/findings/{finding_id}")
def review_finding(
    task_id: str,
    finding_id: str,
    body: FindingReviewUpdate,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _get_current_user(db, x_user)
    finding = (
        db.query(AuditFinding)
        .filter(AuditFinding.id == finding_id, AuditFinding.task_id == task_id)
        .first()
    )
    if not finding:
        raise HTTPException(status_code=404, detail="未找到对应审查结论")

    finding.human_review_status = body.human_review_status
    if body.human_override_status:
        finding.human_override_status = body.human_override_status
    elif body.human_review_status == "PENDING":
        finding.human_override_status = None
    finding.human_notes = body.human_notes

    # Close the continuous-improvement feedback loop!
    saved_exception = False
    if body.human_review_status == "FALSE_POSITIVE" and body.save_as_exception and finding.rule_id:
        db.add(
            RuleFeedbackExample(
                rule_id=finding.rule_id,
                quoted_text=finding.quoted_text or "(条款缺失类误报)",
                reason=body.human_notes or "法务人工复核确认为业务可接受例外",
                example_type="FALSE_POSITIVE_EXCEPTION",
                created_by=user.display_name,
            )
        )
        saved_exception = True

    db.commit()
    return {"ok": True, "saved_exception": saved_exception}


@router.post("/{task_id}/findings/accept-high-confidence")
def accept_high_confidence_findings(task_id: str, db: Session = Depends(get_db)):
    """One-click accept all pending high-confidence (>=85%) actionable findings."""
    findings = (
        db.query(AuditFinding)
        .filter(
            AuditFinding.task_id == task_id,
            AuditFinding.human_review_status == "PENDING",
            AuditFinding.confidence_score >= 0.85,
            AuditFinding.status.in_(["NON_COMPLIANT", "MISSING"]),
        )
        .all()
    )
    for f in findings:
        f.human_review_status = "ACCEPTED"
    db.commit()
    return {"accepted_count": len(findings)}


@router.get("/{task_id}/export/report-html")
def download_printable_html_report(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()
    html_str = export_printable_html_report(task, findings, mapping)
    return HTMLResponse(content=html_str)


@router.get("/{task_id}/export/findings-csv")
def download_findings_csv(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()
    csv_bytes = export_findings_csv(task, findings, mapping)
    stem = Path(task.file_name).stem
    encoded = quote(f"{stem}_合规审查台账.csv")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{task_id}/export/annotated-docx")
def download_annotated_docx(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    if task.file_ext != ".docx":
        raise HTTPException(status_code=400, detail="仅 .docx 原文档支持原生批注回写，请使用汇总报告导出")

    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = db.query(DocumentBlock).filter(DocumentBlock.task_id == task_id).all()
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()

    stem = Path(task.file_name).stem
    out_file = settings.data_path / "exports" / f"{task_id}_annotated.docx"
    export_annotated_docx(task, blocks, findings, mapping, out_file)

    download_name = f"{stem}_AI合规批注版.docx"
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{task_id}/export/report-docx")
def download_summary_report(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")

    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()

    stem = Path(task.file_name).stem
    out_file = settings.data_path / "exports" / f"{task_id}_report.docx"
    export_summary_report_docx(task, findings, mapping, out_file)

    download_name = f"{stem}_合规审查报告.docx"
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
