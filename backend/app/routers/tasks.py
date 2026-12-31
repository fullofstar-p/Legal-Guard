from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
from typing import List, Optional, Tuple
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy.orm import Session

from app.auth import (
    assert_task_access,
    get_current_user,
    get_visible_user_ids_for_scope,
    serialize_user,
    user_has_permission,
)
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
from app.schemas import BatchDeleteRequest, FindingReviewUpdate, ReAuditRequest, UpdateEntitiesRequest
from app.security import decrypt_mapping, encrypt_mapping, save_upload_file_limited
from app.services.audit_engine import (
    clear_task_cancel,
    get_task_elapsed_seconds,
    request_task_cancel,
    run_dual_engine_audit,
)
from app.services.confidence import verify_quote_grounding
from app.services.desensitizer import (
    CATEGORY_LABELS,
    DetectedEntity,
    apply_entity_list,
    detect_and_mask_blocks,
    dicts_to_entities,
    entities_to_dicts,
    generate_natural_placeholder,
    restore_text,
)
from app.services.embedding_client import load_embedding_config
from app.services.llm_client import load_llm_config
from app.services.ocr_engine import get_ocr_capabilities
from app.services.parser import parse_document
from app.services.report_exporter import (
    build_block_tag_section_map,
    clean_internal_block_tags,
    export_annotated_docx,
    export_desensitized_docx,
    export_desensitized_native,
    export_desensitized_text,
    export_findings_csv,
    export_printable_html_report,
    export_summary_report_docx,
)

router = APIRouter(prefix="/api/tasks", tags=["Audit Tasks"])


def _parse_rule_set_ids(
    rule_set_id: Optional[str] = None,
    rule_set_ids_raw: Optional[object] = None,
) -> List[str]:
    ids: List[str] = []
    if isinstance(rule_set_ids_raw, list):
        for item in rule_set_ids_raw:
            s = str(item or "").strip()
            if s and s not in ids:
                ids.append(s)
    elif isinstance(rule_set_ids_raw, str) and rule_set_ids_raw.strip():
        raw = rule_set_ids_raw.strip()
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    for item in parsed:
                        s = str(item or "").strip()
                        if s and s not in ids:
                            ids.append(s)
            except Exception:
                pass
        else:
            for part in raw.split(","):
                s = part.strip()
                if s and s not in ids:
                    ids.append(s)
    if rule_set_id and rule_set_id.strip():
        s = rule_set_id.strip()
        if s not in ids:
            ids.insert(0, s)
    return ids


def _create_task_from_file(
    db: Session,
    *,
    user: User,
    src_path: Path,
    original_filename: str,
    rule_set_id: str,
    amount_strategy: str,
    rule_set_ids: Optional[List[str]] = None,
) -> AuditTask:
    all_rs_ids = _parse_rule_set_ids(rule_set_id, rule_set_ids)
    if not all_rs_ids:
        raise HTTPException(status_code=400, detail="请至少选择一个合规规则集")

    valid_sets: List[RuleSet] = []
    for rid in all_rs_ids:
        rs = db.get(RuleSet, rid)
        if rs:
            valid_sets.append(rs)
    if not valid_sets:
        raise HTTPException(status_code=404, detail="未找到指定的合规规则集")

    rule_set = valid_sets[0]
    valid_rs_ids = [rs.id for rs in valid_sets]

    parse_res = parse_document(src_path)
    if not parse_res.blocks:
        raise HTTPException(status_code=400, detail="文档中未解析到有效正文内容")

    terms = db.query(CustomSensitiveTerm).all()
    custom_terms = [(t.term, t.entity_type) for t in terms if not t.is_whitelist]
    whitelist = [t.term for t in terms if t.is_whitelist]

    raw_texts = [b.raw_text for b in parse_res.blocks]
    block_types = [b.block_type for b in parse_res.blocks]
    masked_texts, entities, mapping = detect_and_mask_blocks(
        raw_texts,
        amount_strategy=amount_strategy,
        custom_terms=custom_terms,
        whitelist=whitelist,
        block_types=block_types,
    )

    ret_row = db.get(SystemSetting, "file_retention_days")
    ret_days = int(ret_row.value) if ret_row and ret_row.value.isdigit() else settings.file_retention_days
    expires_at = datetime.now(timezone.utc) + timedelta(days=ret_days)
    ocr_note = f"（其中 {parse_res.ocr_pages_count} 页扫描件经本地 RapidOCR 识别）" if parse_res.ocr_pages_count else ""
    rs_note = f" · 已关联 {len(valid_rs_ids)} 个业务领域规则集" if len(valid_rs_ids) > 1 else ""
    task = AuditTask(
        user_id=user.id,
        rule_set_id=rule_set.id,
        rule_set_ids_json=json.dumps(valid_rs_ids, ensure_ascii=False),
        file_name=original_filename,
        file_ext=src_path.suffix.lower(),
        file_path=str(src_path),
        doc_type=rule_set.doc_type,
        party_stance=rule_set.party_stance,
        amount_strategy=amount_strategy,
        status="AWAITING_CONFIRM",
        progress_pct=25,
        progress_message=f"本地解析与三层实体脱敏已完成{ocr_note}{rs_note}，等待人工确认放行",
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
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task_q = db.query(AuditTask)
    visible_uids = get_visible_user_ids_for_scope(db, user)
    if visible_uids is not None:
        task_q = task_q.filter(AuditTask.user_id.in_(visible_uids))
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
    emb_cfg = load_embedding_config(db)

    completed_durations = []
    for t in tasks:
        if t.completed_at and t.created_at:
            diff = (t.completed_at - t.created_at).total_seconds()
            if 0 < diff < 3600:
                completed_durations.append(diff)
    avg_sec = int(sum(completed_durations) / len(completed_durations)) if completed_durations else 42

    return {
        "user": serialize_user(user, db),
        "kpi": {
            "total_docs": len(tasks),
            "high_risk_intercepted": high_risk_count,
            "avg_seconds": avg_sec,
            "published_rules": published_rules,
        },
        "llm_mode": "LIVE" if llm_cfg.api_key else "DEMO",
        "llm_main_model": llm_cfg.main_model if llm_cfg.api_key else "本地演示推理引擎（未配置外部 API Key）",
        "embedding_provider": emb_cfg.provider,
        "embedding_model": emb_cfg.model if emb_cfg.provider != "LOCAL_HASH" else "本地轻量字词哈希 (128d)",
        "ocr_capabilities": get_ocr_capabilities(),
    }


def _resolve_task_rule_sets(db: Session, task: AuditTask) -> Tuple[List[str], List[dict]]:
    """Resolve all selected RuleSets for a task in exact selection order."""
    try:
        rs_ids = json.loads(task.rule_set_ids_json or "[]")
        if not isinstance(rs_ids, list) or not rs_ids:
            rs_ids = [task.rule_set_id]
    except Exception:
        rs_ids = [task.rule_set_id]
    rs_ids = [str(rid) for rid in rs_ids if rid]

    if not rs_ids:
        return [], []
    rows = db.query(RuleSet).filter(RuleSet.id.in_(rs_ids)).all()
    by_id = {r.id: r for r in rows}
    resolved = [
        {
            "id": by_id[rid].id,
            "name": by_id[rid].name,
            "doc_type": by_id[rid].doc_type,
            "party_stance": by_id[rid].party_stance,
        }
        for rid in rs_ids
        if rid in by_id
    ]
    return rs_ids, resolved


@router.get("")
def list_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    status: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(AuditTask)
    visible_uids = get_visible_user_ids_for_scope(db, user)
    if visible_uids is not None:
        q = q.filter(AuditTask.user_id.in_(visible_uids))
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
        rs_ids, resolved_sets = _resolve_task_rule_sets(db, t)
        eff_doc_type = resolved_sets[0]["doc_type"] if resolved_sets else t.doc_type
        eff_stance = resolved_sets[0]["party_stance"] if resolved_sets else t.party_stance
        out.append(
            {
                "id": t.id,
                "file_name": t.file_name,
                "file_ext": t.file_ext,
                "doc_type": eff_doc_type,
                "party_stance": eff_stance,
                "rule_set_ids": rs_ids,
                "rule_sets": resolved_sets,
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
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="审查任务不存在")
    assert_task_access(task, user, db)
    p = Path(task.file_path)
    if p.exists():
        try:
            p.unlink()
        except Exception:
            pass
    for cached in (settings.data_path / "exports").glob(f"{task.id}_*"):
        try:
            cached.unlink()
        except Exception:
            pass
    db.delete(task)
    db.commit()
    return {"ok": True}


@router.post("/batch-delete")
def batch_delete_tasks(
    body: BatchDeleteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    q = db.query(AuditTask).filter(AuditTask.id.in_(body.ids))
    visible_uids = get_visible_user_ids_for_scope(db, user)
    if visible_uids is not None:
        q = q.filter(AuditTask.user_id.in_(visible_uids))
    tasks = q.all()
    for task in tasks:
        p = Path(task.file_path)
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
        for cached in (settings.data_path / "exports").glob(f"{task.id}_*"):
            try:
                cached.unlink()
            except Exception:
                pass
        db.delete(task)
    db.commit()
    return {"deleted_count": len(tasks)}


@router.post("/upload")
async def upload_and_desensitize(
    file: UploadFile = File(...),
    rule_set_id: str = Form(""),
    rule_set_ids: str = Form(""),
    amount_strategy: str = Form("RANGE"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orig_name = file.filename or "document.docx"
    ext = Path(orig_name).suffix.lower()
    if ext not in {".doc", ".docx", ".pptx", ".xlsx", ".pdf", ".txt", ".md"}:
        raise HTTPException(
            status_code=400,
            detail=f"暂不支持 {ext}，请上传 .doc / .docx / .pptx / .xlsx / .pdf / .txt / .md 文件",
        )

    parsed_ids = _parse_rule_set_ids(rule_set_id, rule_set_ids)
    if not parsed_ids:
        raise HTTPException(status_code=400, detail="请至少选择一个合规规则集")

    dest = settings.data_path / "uploads" / f"{uuid.uuid4()}{ext}"
    try:
        save_upload_file_limited(file, dest)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc))

    task = _create_task_from_file(
        db,
        user=user,
        src_path=dest,
        original_filename=orig_name,
        rule_set_id=parsed_ids[0],
        rule_set_ids=parsed_ids,
        amount_strategy=amount_strategy,
    )
    return {"task_id": task.id, "status": task.status}


@router.get("/{task_id}/desensitization")
def get_desensitization_preview(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")
    assert_task_access(task, user, db)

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
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")
    assert_task_access(task, user, db)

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
            if body.add_placeholder and body.add_placeholder.strip():
                existing.placeholder = body.add_placeholder.strip()
        else:
            idx = len(entities) + 1
            etype = body.add_entity_type or "CUSTOM"
            used_phs = {e.placeholder for e in entities if e.placeholder}
            if body.add_placeholder and body.add_placeholder.strip():
                ph = body.add_placeholder.strip()
            else:
                counters: dict = {}
                for e in entities:
                    counters[e.entity_type] = counters.get(e.entity_type, 0) + 1
                ph, _ = generate_natural_placeholder(
                    term,
                    etype,
                    counters,
                    used_phs,
                    full_text,
                )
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
        if body.add_to_global_dict and user_has_permission(user, "sensitive_terms:write", db):
            if not db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.term == term).first():
                db.add(CustomSensitiveTerm(term=term, entity_type=body.add_entity_type, is_whitelist=False))

    # Optionally save a whitelisted term globally (requires sensitive_terms:write)
    if body.whitelist_term and body.whitelist_term.strip() and user_has_permission(user, "sensitive_terms:write", db):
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

    return get_desensitization_preview(task_id, user, db)


def _redetect_task_desensitization(db: Session, task: AuditTask) -> List[DetectedEntity]:
    """Re-run latest desensitization rules on an existing task while preserving MANUAL entities."""
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")
    if task.status == "AUDITING":
        raise HTTPException(status_code=400, detail="当前任务正在审查中，请等待审查完成后再重新识别")

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task.id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    raw_texts = [b.raw_text for b in blocks]
    block_types = [b.block_type for b in blocks]
    full_text = "\n".join(raw_texts)

    terms = db.query(CustomSensitiveTerm).all()
    custom_terms = [(t.term, t.entity_type) for t in terms if not t.is_whitelist]
    whitelist = [t.term for t in terms if t.is_whitelist]

    prev_entities = dicts_to_entities(json.loads(task.vault.entities_json or "[]"))
    manual_entities = [e for e in prev_entities if e.source == "MANUAL" and e.original]

    masked_texts, entities, mapping = detect_and_mask_blocks(
        raw_texts,
        amount_strategy=task.amount_strategy or "RANGE",
        custom_terms=custom_terms,
        whitelist=whitelist,
        block_types=block_types,
    )

    if manual_entities:
        existing_by_orig = {e.original: e for e in entities}
        for idx, m_ent in enumerate(manual_entities, start=1):
            if m_ent.original in existing_by_orig:
                target = existing_by_orig[m_ent.original]
                target.placeholder = m_ent.placeholder or target.placeholder
                target.enabled = m_ent.enabled
                target.source = "MANUAL"
            else:
                entities.append(
                    DetectedEntity(
                        id=m_ent.id or f"ent_manual_{idx}",
                        original=m_ent.original,
                        placeholder=m_ent.placeholder,
                        entity_type=m_ent.entity_type or "CUSTOM",
                        category_label=m_ent.category_label
                        or CATEGORY_LABELS.get(m_ent.entity_type or "CUSTOM", "自定义敏感词"),
                        count=max(1, full_text.count(m_ent.original)),
                        enabled=m_ent.enabled,
                        source="MANUAL",
                    )
                )
        masked_texts, mapping = apply_entity_list(raw_texts, entities)

    for blk, masked in zip(blocks, masked_texts):
        blk.desensitized_text = masked

    task.vault.encrypted_mapping = encrypt_mapping(mapping)
    task.vault.entities_json = json.dumps(entities_to_dicts(entities), ensure_ascii=False)

    if task.status in {"COMPLETED", "FAILED"}:
        db.query(AuditFinding).filter(AuditFinding.task_id == task.id).delete(
            synchronize_session=False
        )
        task.vault.confirmed_at = None
        task.status = "AWAITING_CONFIRM"
        task.progress_pct = 25
        task.progress_message = "已按最新规则重新识别脱敏，请重新确认放行后审查"

    db.commit()
    return entities


@router.post("/{task_id}/desensitization/redetect")
def redetect_desensitization(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到任务或脱敏数据")
    assert_task_access(task, user, db)
    _redetect_task_desensitization(db, task)
    return get_desensitization_preview(task_id, user, db)


@router.post("/{task_id}/confirm-and-audit")
def confirm_desensitization_and_start_audit(
    task_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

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
    body: Optional[ReAuditRequest] = Body(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Re-run dual-engine audit on an already desensitization-confirmed task, optionally switching rule sets."""
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    if not task.vault.confirmed_at:
        raise HTTPException(status_code=400, detail="该任务尚未完成脱敏放行确认，请先进入脱敏网关确认")

    if body and body.rule_set_ids is not None:
        parsed_ids = _parse_rule_set_ids(None, body.rule_set_ids)
        if not parsed_ids:
            raise HTTPException(status_code=400, detail="请至少选择一个合规规则集")
        valid_sets: List[RuleSet] = []
        for rid in parsed_ids:
            rs = db.get(RuleSet, rid)
            if rs:
                valid_sets.append(rs)
        if not valid_sets:
            raise HTTPException(status_code=404, detail="未找到指定的合规规则集")
        valid_rs_ids = [rs.id for rs in valid_sets]
        task.rule_set_id = valid_sets[0].id
        task.rule_set_ids_json = json.dumps(valid_rs_ids, ensure_ascii=False)
        task.doc_type = valid_sets[0].doc_type
        task.party_stance = valid_sets[0].party_stance

    clear_task_cancel(task.id)
    task.status = "AUDITING"
    task.error_message = ""
    task.progress_pct = 8
    task.progress_message = "正在按最新规则集与模型配置重新执行双引擎审查..."
    db.commit()

    background_tasks.add_task(_run_audit_background, task.id)
    return {"task_id": task.id, "status": task.status}


@router.post("/{task_id}/cancel")
def cancel_audit_task(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cooperatively cancels a running AUDITING task and returns it cleanly to AWAITING_CONFIRM."""
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    if task.status != "AUDITING":
        return {"task_id": task.id, "status": task.status, "cancelled": False}

    request_task_cancel(task.id)
    task.status = "AWAITING_CONFIRM"
    task.error_message = ""
    task.progress_pct = 25
    task.progress_message = "审查已由人工手动中止，可调整规则集或模型后重新发起审查"
    db.commit()
    return {"task_id": task.id, "status": task.status, "cancelled": True}


@router.get("/{task_id}/status")
def get_task_status(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    cfg = load_llm_config(db)
    return {
        "id": task.id,
        "status": task.status,
        "progress_pct": task.progress_pct,
        "progress_message": task.progress_message,
        "error_message": task.error_message,
        "used_demo_mode": task.used_demo_mode,
        "elapsed_seconds": get_task_elapsed_seconds(task.id) or 0,
        "audit_speed_mode": cfg.audit_speed_mode,
        "llm_main_model": cfg.main_model if cfg.api_key else "本地演示引擎",
    }


@router.get("/{task_id}/review")
def get_review_workspace(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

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
        (b.id, b.raw_text) for b in blocks if b.block_type not in {"heading", "header", "footer"}
    ] or [(b.id, b.raw_text) for b in blocks]
    block_text_map = {b.id: b.raw_text for b in blocks}
    tag_to_section = build_block_tag_section_map(blocks)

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

        restored_quote = clean_internal_block_tags(
            restore_text(f.quoted_text, mapping), tag_to_section, is_quote=True
        )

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
                "analysis": clean_internal_block_tags(restore_text(f.analysis, mapping), tag_to_section),
                "suggestion": clean_internal_block_tags(restore_text(f.suggestion, mapping), tag_to_section),
                "verifier_verdict": f.verifier_verdict,
                "verifier_notes": clean_internal_block_tags(restore_text(f.verifier_notes, mapping), tag_to_section),
                "source_citation": f.source_citation,
                "owner_department": f.owner_department or "",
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

    rs_ids, resolved_sets = _resolve_task_rule_sets(db, task)
    eff_doc_type = resolved_sets[0]["doc_type"] if resolved_sets else task.doc_type
    eff_stance = resolved_sets[0]["party_stance"] if resolved_sets else task.party_stance

    return {
        "task": {
            "id": task.id,
            "file_name": task.file_name,
            "file_ext": task.file_ext,
            "doc_type": eff_doc_type,
            "party_stance": eff_stance,
            "rule_set_ids": rs_ids,
            "rule_sets": resolved_sets,
            "status": task.status,
            "used_demo_mode": task.used_demo_mode,
            "has_tracked_changes": task.has_tracked_changes,
            "can_export_annotated_docx": task.file_ext in {".docx", ".doc"},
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
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

    finding = (
        db.query(AuditFinding)
        .filter(AuditFinding.id == finding_id, AuditFinding.task_id == task_id)
        .first()
    )
    if not finding:
        raise HTTPException(status_code=404, detail="未找到对应审查结论")

    prev_review_status = finding.human_review_status
    prev_notes = finding.human_notes

    if body.suggestion is not None:
        finding.suggestion = body.suggestion.strip()

    saved_exception = False
    removed_exception = False
    if body.human_review_status is not None:
        finding.human_review_status = body.human_review_status
        if body.human_override_status:
            finding.human_override_status = body.human_override_status
        elif body.human_review_status in {"PENDING", "ACCEPTED", "FALSE_POSITIVE"}:
            finding.human_override_status = None
        if body.human_notes is not None:
            finding.human_notes = "" if body.human_review_status == "PENDING" else body.human_notes
        elif body.human_review_status == "PENDING":
            finding.human_notes = ""

        # Close the continuous-improvement feedback loop (requires tasks:review or kb:write)
        can_manage_exc = user_has_permission(user, "tasks:review", db) or user_has_permission(
            user, "kb:write", db
        )
        if (
            body.human_review_status == "FALSE_POSITIVE"
            and body.save_as_exception
            and finding.rule_id
            and can_manage_exc
        ):
            db.add(
                RuleFeedbackExample(
                    rule_id=finding.rule_id,
                    quoted_text=finding.quoted_text or "(条款缺失类误报)",
                    reason=(body.human_notes or "") or "法务人工复核确认为业务可接受例外",
                    example_type="FALSE_POSITIVE_EXCEPTION",
                    created_by=user.display_name,
                )
            )
            saved_exception = True
        elif (
            body.human_review_status == "PENDING"
            and prev_review_status == "FALSE_POSITIVE"
            and finding.rule_id
            and can_manage_exc
        ):
            # Undo false-positive marking: also withdraw the most recently precipitated matching exception
            expected_quote = finding.quoted_text or "(条款缺失类误报)"
            expected_reason = prev_notes or "法务人工复核确认为业务可接受例外"
            matched_exc = (
                db.query(RuleFeedbackExample)
                .filter(
                    RuleFeedbackExample.rule_id == finding.rule_id,
                    RuleFeedbackExample.quoted_text == expected_quote,
                    RuleFeedbackExample.reason == expected_reason,
                )
                .order_by(RuleFeedbackExample.created_at.desc())
                .first()
            )
            if matched_exc:
                db.delete(matched_exc)
                removed_exception = True
    elif body.human_notes is not None:
        finding.human_notes = body.human_notes

    db.commit()
    return {
        "ok": True,
        "saved_exception": saved_exception,
        "removed_exception": removed_exception,
        "suggestion": finding.suggestion,
    }


@router.post("/{task_id}/findings/accept-high-confidence")
def accept_high_confidence_findings(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One-click accept all pending high-confidence (>=85%) actionable findings."""
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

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
def download_printable_html_report(
    task_id: str,
    scope: str = Query("all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    only_accepted = scope.strip().lower() == "accepted"
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()
    try:
        html_str = export_printable_html_report(
            task, findings, mapping, blocks=blocks, only_accepted=only_accepted
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return HTMLResponse(content=html_str)


@router.get("/{task_id}/export/findings-csv")
def download_findings_csv(
    task_id: str,
    scope: str = Query("all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    only_accepted = scope.strip().lower() == "accepted"
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()
    try:
        csv_bytes = export_findings_csv(
            task, findings, mapping, blocks=blocks, only_accepted=only_accepted
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    stem = Path(task.file_name).stem
    suffix_name = "已采纳合规审查台账.csv" if only_accepted else "合规审查台账.csv"
    encoded = quote(f"{stem}_{suffix_name}")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{task_id}/export/annotated-docx")
def download_annotated_docx(
    task_id: str,
    scope: str = Query("all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)
    if task.file_ext not in {".docx", ".doc"}:
        raise HTTPException(status_code=400, detail="仅 .doc / .docx 原文档支持原生批注回写，请使用汇总报告导出")

    only_accepted = scope.strip().lower() == "accepted"
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = db.query(DocumentBlock).filter(DocumentBlock.task_id == task_id).all()
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()

    stem = Path(task.file_name).stem
    suffix_tag = "accepted_annotated" if only_accepted else "annotated"
    out_file = settings.data_path / "exports" / f"{task_id}_{suffix_tag}.docx"
    try:
        export_annotated_docx(task, blocks, findings, mapping, out_file, only_accepted=only_accepted)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    download_name = f"{stem}_{'已采纳批注版' if only_accepted else 'AI合规批注版'}.docx"
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{task_id}/export/desensitized")
def download_desensitized_native(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务或脱敏数据")
    assert_task_access(task, user, db)

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    entities = json.loads(task.vault.entities_json or "[]")
    out_file, download_name, media_type, preserved = export_desensitized_native(
        task, blocks, entities, settings.data_path / "exports"
    )
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "X-Format-Preserved": "true" if preserved else "false",
        },
    )


@router.get("/{task_id}/export/desensitized-docx")
def download_desensitized_docx(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task or not task.vault:
        raise HTTPException(status_code=404, detail="未找到审查任务或脱敏数据")
    assert_task_access(task, user, db)

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    entities = json.loads(task.vault.entities_json or "[]")
    stem = Path(task.file_name).stem
    out_file = settings.data_path / "exports" / f"{task_id}_desensitized.docx"
    _, preserved = export_desensitized_docx(task, blocks, entities, out_file)

    download_name = f"{stem}_脱敏版.docx"
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "X-Format-Preserved": "true" if preserved else "false",
        },
    )


@router.get("/{task_id}/export/desensitized-txt")
def download_desensitized_txt(
    task_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    txt_bytes = export_desensitized_text(task, blocks)
    stem = Path(task.file_name).stem
    encoded = quote(f"{stem}_脱敏版.txt")
    return Response(
        content=txt_bytes,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{task_id}/export/report-docx")
def download_summary_report(
    task_id: str,
    scope: str = Query("all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = db.get(AuditTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="未找到审查任务")
    assert_task_access(task, user, db)

    only_accepted = scope.strip().lower() == "accepted"
    mapping = decrypt_mapping(task.vault.encrypted_mapping) if task.vault else {}
    blocks = (
        db.query(DocumentBlock)
        .filter(DocumentBlock.task_id == task_id)
        .order_by(DocumentBlock.order_index.asc())
        .all()
    )
    findings = db.query(AuditFinding).filter(AuditFinding.task_id == task_id).all()

    stem = Path(task.file_name).stem
    suffix_tag = "accepted_report" if only_accepted else "report"
    out_file = settings.data_path / "exports" / f"{task_id}_{suffix_tag}.docx"
    try:
        export_summary_report_docx(
            task, findings, mapping, out_file, blocks=blocks, only_accepted=only_accepted
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    download_name = f"{stem}_{'已采纳合规审查报告' if only_accepted else '合规审查报告'}.docx"
    encoded = quote(download_name)
    return FileResponse(
        path=str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
