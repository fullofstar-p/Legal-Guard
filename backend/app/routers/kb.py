from collections import Counter
import csv
import io
import json
import math
from pathlib import Path
import re
import shutil
from typing import Optional
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_permission
from app.config import settings
from app.database import get_db
from app.pagination import paginate_query
from app.models import (
    AuditTask,
    ComplianceRule,
    DocumentType,
    KBChunk,
    KBDocument,
    RuleFeedbackExample,
    RuleSet,
    User,
)
from app.schemas import (
    BatchDeleteRequest,
    BatchPublishRulesRequest,
    DocTypeCreate,
    DocTypeUpdate,
    ExtractRulesRequest,
    KBChunkUpdate,
    KBSearchRequest,
    RuleCreate,
    RuleSetCreate,
    RuleSetUpdate,
    RuleUpdate,
    XlsxImportCommitRequest,
)
from app.security import read_upload_bytes_limited, save_upload_file_limited
from app.services.embedding_client import embed_single, embed_texts, load_embedding_config
from app.services.parser import parse_document
from app.services.retriever import extract_key_terms, hybrid_rank
from app.services.rule_extractor import extract_rules_from_kb_document
from app.services.xlsx_xml import (
    normalize_multi_value_cell,
    normalize_severity,
    parse_xlsx_workbook,
)

router = APIRouter(prefix="/api/kb", tags=["Knowledge Base & Rules"])


def _serialize_doc_type(db: Session, dt: DocumentType) -> dict:
    rs_count = db.query(RuleSet).filter(RuleSet.doc_type == dt.code).count()
    task_count = db.query(AuditTask).filter(AuditTask.doc_type == dt.code).count()
    return {
        "id": dt.id,
        "code": dt.code,
        "name": dt.name,
        "description": dt.description or "",
        "sort_order": dt.sort_order or 0,
        "is_system": bool(dt.is_system),
        "rule_set_count": rs_count,
        "task_count": task_count,
        "created_at": dt.created_at.isoformat() if dt.created_at else None,
    }


@router.get("/doc-types")
def list_doc_types(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(DocumentType)
        .order_by(DocumentType.sort_order.asc(), DocumentType.created_at.asc())
        .all()
    )
    return [_serialize_doc_type(db, dt) for dt in rows]


@router.post("/doc-types")
def create_doc_type(
    body: DocTypeCreate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    code = re.sub(r"[^A-Za-z0-9_-]", "_", (body.code or "").strip()).upper()
    name = (body.name or "").strip()
    if not code or len(code) < 2 or not name:
        raise HTTPException(status_code=400, detail="类型编码（至少2位英文/数字）与类型名称不能为空")
    if db.query(DocumentType).filter(DocumentType.code == code).first():
        raise HTTPException(status_code=400, detail=f"文档类型编码 {code} 已存在")
    if db.query(DocumentType).filter(DocumentType.name == name).first():
        raise HTTPException(status_code=400, detail=f"文档类型名称「{name}」已存在")

    dt = DocumentType(
        code=code,
        name=name,
        description=(body.description or "").strip(),
        sort_order=int(body.sort_order or 0),
        is_system=False,
    )
    db.add(dt)
    db.commit()
    db.refresh(dt)
    return _serialize_doc_type(db, dt)


@router.put("/doc-types/{doc_type_id}")
def update_doc_type(
    doc_type_id: str,
    body: DocTypeUpdate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    dt = db.get(DocumentType, doc_type_id)
    if not dt:
        raise HTTPException(status_code=404, detail="文档类型不存在")

    old_code = dt.code
    if body.code is not None and body.code.strip():
        new_code = re.sub(r"[^A-Za-z0-9_-]", "_", body.code.strip()).upper()
        if len(new_code) < 2:
            raise HTTPException(status_code=400, detail="类型编码至少需要 2 位英文或数字")
        if new_code != old_code:
            if db.query(DocumentType).filter(DocumentType.code == new_code).first():
                raise HTTPException(status_code=400, detail=f"文档类型编码 {new_code} 已被占用")
            dt.code = new_code
            # Cascade code rename cleanly to RuleSets and AuditTasks
            db.query(RuleSet).filter(RuleSet.doc_type == old_code).update(
                {RuleSet.doc_type: new_code}, synchronize_session=False
            )
            db.query(AuditTask).filter(AuditTask.doc_type == old_code).update(
                {AuditTask.doc_type: new_code}, synchronize_session=False
            )

    if body.name is not None and body.name.strip():
        new_name = body.name.strip()
        if new_name != dt.name:
            if db.query(DocumentType).filter(DocumentType.name == new_name).first():
                raise HTTPException(status_code=400, detail=f"文档类型名称「{new_name}」已存在")
            dt.name = new_name

    if body.description is not None:
        dt.description = body.description.strip()
    if body.sort_order is not None:
        dt.sort_order = int(body.sort_order)

    db.commit()
    db.refresh(dt)
    return _serialize_doc_type(db, dt)


@router.delete("/doc-types/{doc_type_id}")
def delete_doc_type(
    doc_type_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    dt = db.get(DocumentType, doc_type_id)
    if not dt:
        raise HTTPException(status_code=404, detail="文档类型不存在")
    rs_cnt = db.query(RuleSet).filter(RuleSet.doc_type == dt.code).count()
    if rs_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该文档类型正被 {rs_cnt} 个审查清单使用，请先修改或删除对应审查清单后再删除",
        )
    task_cnt = db.query(AuditTask).filter(AuditTask.doc_type == dt.code).count()
    if task_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该文档类型正被 {task_cnt} 个历史审查任务引用，无法直接删除",
        )
    db.delete(dt)
    db.commit()
    return {"ok": True}


@router.get("/rule-sets")
def list_rule_sets(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sets = db.query(RuleSet).order_by(RuleSet.created_at.asc()).all()
    out = []
    for rs in sets:
        rule_count = db.query(ComplianceRule).filter(ComplianceRule.rule_set_id == rs.id).count()
        published_count = (
            db.query(ComplianceRule)
            .filter(ComplianceRule.rule_set_id == rs.id, ComplianceRule.status == "PUBLISHED")
            .count()
        )
        out.append(
            {
                "id": rs.id,
                "name": rs.name,
                "description": rs.description,
                "doc_type": rs.doc_type,
                "party_stance": rs.party_stance,
                "version": rs.version,
                "is_active": rs.is_active,
                "rule_count": rule_count,
                "published_count": published_count,
                "draft_count": max(0, rule_count - published_count),
            }
        )
    return out


@router.post("/rule-sets")
def create_rule_set(
    body: RuleSetCreate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    rs = RuleSet(
        name=body.name,
        description=body.description,
        doc_type=body.doc_type,
        party_stance=body.party_stance,
        version=body.version,
        is_active=True,
    )
    db.add(rs)
    db.commit()
    db.refresh(rs)
    return {"id": rs.id, "name": rs.name}


@router.put("/rule-sets/{rule_set_id}")
def update_rule_set(
    rule_set_id: str,
    body: RuleSetUpdate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    rs = db.get(RuleSet, rule_set_id)
    if not rs:
        raise HTTPException(status_code=404, detail="审查清单不存在")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        cleaned = data["name"].strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="审查清单名称不能为空")
        rs.name = cleaned
    if "description" in data and data["description"] is not None:
        rs.description = data["description"].strip()
    if "doc_type" in data and data["doc_type"] is not None:
        rs.doc_type = data["doc_type"].strip()
    if "party_stance" in data and data["party_stance"] is not None:
        rs.party_stance = data["party_stance"].strip()
    if "version" in data and data["version"] is not None:
        rs.version = data["version"].strip() or rs.version
    if "is_active" in data and data["is_active"] is not None:
        rs.is_active = bool(data["is_active"])
    db.commit()
    db.refresh(rs)
    return {
        "id": rs.id,
        "name": rs.name,
        "description": rs.description,
        "doc_type": rs.doc_type,
        "party_stance": rs.party_stance,
        "version": rs.version,
        "is_active": rs.is_active,
    }


@router.delete("/rule-sets/{rule_set_id}")
def delete_rule_set(
    rule_set_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    rs = db.get(RuleSet, rule_set_id)
    if not rs:
        raise HTTPException(status_code=404, detail="审查清单不存在")
    ref_count = db.query(AuditTask).filter(AuditTask.rule_set_id == rs.id).count()
    if ref_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该审查清单已被 {ref_count} 个历史审查任务引用，无法直接删除；请先删除相关审查任务或将该清单停用",
        )
    db.delete(rs)
    db.commit()
    return {"ok": True}


@router.get("/rule-sets/{rule_set_id}/rules")
def list_rules(
    rule_set_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(ComplianceRule).filter(ComplianceRule.rule_set_id == rule_set_id)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(
            or_(
                ComplianceRule.rule_code.ilike(kw),
                ComplianceRule.title.ilike(kw),
                ComplianceRule.category.ilike(kw),
                ComplianceRule.standard_desc.ilike(kw),
            )
        )
    rules, meta = paginate_query(q.order_by(ComplianceRule.rule_code.asc()), page=page, page_size=page_size)
    out = []
    for r in rules:
        exc_count = db.query(RuleFeedbackExample).filter(RuleFeedbackExample.rule_id == r.id).count()
        source_ids = json.loads(r.source_chunk_ids_json or "[]")
        out.append(
            {
                "id": r.id,
                "rule_set_id": r.rule_set_id,
                "rule_code": r.rule_code,
                "title": r.title,
                "category": r.category,
                "check_type": r.check_type,
                "default_severity": r.default_severity,
                "standard_desc": r.standard_desc,
                "redline_desc": r.redline_desc,
                "legal_source": r.legal_source or "",
                "source_type": r.source_type or "",
                "owner_department": r.owner_department or "",
                "keywords": json.loads(r.keywords_json or "[]"),
                "threshold_config": json.loads(r.threshold_config_json or "{}"),
                "source_chunk_count": len(source_ids),
                "exception_count": exc_count,
                "status": r.status,
            }
        )
    return {"items": out, **meta}


@router.post("/rule-sets/{rule_set_id}/rules")
def create_rule(
    rule_set_id: str,
    body: RuleCreate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not db.get(RuleSet, rule_set_id):
        raise HTTPException(status_code=404, detail="规则集不存在")

    rule_text = f"{body.title} {body.category} {body.standard_desc} {body.redline_desc} {body.legal_source}"
    kws = body.keywords if body.keywords else extract_key_terms(rule_text, top_k=8)
    rule = ComplianceRule(
        rule_set_id=rule_set_id,
        rule_code=body.rule_code,
        title=body.title,
        category=body.category,
        check_type=body.check_type,
        default_severity=body.default_severity,
        standard_desc=body.standard_desc,
        redline_desc=body.redline_desc,
        legal_source=body.legal_source,
        source_type=body.source_type,
        owner_department=body.owner_department,
        keywords_json=json.dumps(kws, ensure_ascii=False),
        threshold_config_json=json.dumps(body.threshold_config, ensure_ascii=False),
        embedding_json=json.dumps(embed_single(rule_text, db=db)),
        status=body.status,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return {"id": rule.id, "rule_code": rule.rule_code}


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    body: RuleUpdate,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    rule = db.get(ComplianceRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="规则不存在")

    data = body.model_dump(exclude_unset=True)
    if "keywords" in data:
        rule.keywords_json = json.dumps(data.pop("keywords"), ensure_ascii=False)
    if "threshold_config" in data:
        rule.threshold_config_json = json.dumps(data.pop("threshold_config"), ensure_ascii=False)
    for k, v in data.items():
        setattr(rule, k, v)
    db.commit()
    return {"ok": True}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    rule = db.get(ComplianceRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="规则不存在")
    db.delete(rule)
    db.commit()
    return {"ok": True}


@router.post("/rules/batch-delete")
def batch_delete_rules(
    body: BatchDeleteRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    rows = db.query(ComplianceRule).filter(ComplianceRule.id.in_(body.ids)).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return {"deleted_count": len(rows)}


@router.get("/documents")
def list_kb_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(5, ge=1, le=50),
    keyword: str = Query(""),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(KBDocument)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(or_(KBDocument.title.ilike(kw), KBDocument.source_filename.ilike(kw)))
    docs, meta = paginate_query(q.order_by(KBDocument.created_at.desc()), page=page, page_size=page_size)
    out = []
    for d in docs:
        chunks = (
            db.query(KBChunk)
            .filter(KBChunk.kb_document_id == d.id)
            .order_by(KBChunk.chunk_index.asc())
            .all()
        )
        out.append(
            {
                "id": d.id,
                "title": d.title,
                "doc_type": d.doc_type,
                "source_filename": d.source_filename,
                "chunk_count": d.chunk_count,
                "uploaded_by": d.uploaded_by,
                "created_at": d.created_at.isoformat() if d.created_at else None,
                "chunks": [
                    {
                        "id": c.id,
                        "chunk_index": c.chunk_index,
                        "section_title": c.section_title,
                        "content": c.content,
                        "char_count": len(c.content or ""),
                        "embedding_dim": len(json.loads(c.embedding_json or "[]")),
                    }
                    for c in chunks
                ],
            }
        )
    return {"items": out, **meta}


@router.get("/chunks/{chunk_id}")
def get_kb_chunk_detail(
    chunk_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    chunk = db.get(KBChunk, chunk_id)
    if not chunk:
        raise HTTPException(status_code=404, detail="切片不存在")

    doc = db.get(KBDocument, chunk.kb_document_id)
    siblings = (
        db.query(KBChunk)
        .filter(KBChunk.kb_document_id == chunk.kb_document_id)
        .order_by(KBChunk.chunk_index.asc())
        .all()
    )
    cur_pos = next((i for i, s in enumerate(siblings) if s.id == chunk.id), -1)
    prev_chunk = siblings[cur_pos - 1] if cur_pos > 0 else None
    next_chunk = siblings[cur_pos + 1] if 0 <= cur_pos < len(siblings) - 1 else None

    try:
        emb = json.loads(chunk.embedding_json or "[]")
    except Exception:
        emb = []
    emb_norm = round(math.sqrt(sum(float(v) * float(v) for v in emb)), 4) if emb else 0.0

    # Top indexed domain key terms for transparent BM25 inspection (jieba exact segmentation)
    top_tokens = extract_key_terms(f"{chunk.section_title} {chunk.content}", top_k=12)

    # Linked ComplianceRules referencing this chunk
    linked_rules = []
    for r in db.query(ComplianceRule).all():
        try:
            ids = json.loads(r.source_chunk_ids_json or "[]")
        except Exception:
            ids = []
        if chunk.id in ids:
            linked_rules.append(
                {
                    "id": r.id,
                    "rule_code": r.rule_code,
                    "title": r.title,
                    "default_severity": r.default_severity,
                }
            )

    return {
        "id": chunk.id,
        "kb_document_id": chunk.kb_document_id,
        "document_title": doc.title if doc else "",
        "source_filename": doc.source_filename if doc else "",
        "doc_type": doc.doc_type if doc else "",
        "uploaded_by": doc.uploaded_by if doc else "",
        "chunk_index": chunk.chunk_index,
        "position_1based": cur_pos + 1 if cur_pos >= 0 else chunk.chunk_index + 1,
        "total_chunks": len(siblings),
        "section_title": chunk.section_title,
        "content": chunk.content,
        "char_count": len(chunk.content or ""),
        "embedding_dim": len(emb),
        "embedding_norm": emb_norm,
        "embedding_preview": emb[:10],
        "top_tokens": top_tokens,
        "created_at": chunk.created_at.isoformat() if chunk.created_at else None,
        "prev_chunk": (
            {
                "id": prev_chunk.id,
                "chunk_index": prev_chunk.chunk_index,
                "section_title": prev_chunk.section_title,
                "snippet": prev_chunk.content[:90],
            }
            if prev_chunk
            else None
        ),
        "next_chunk": (
            {
                "id": next_chunk.id,
                "chunk_index": next_chunk.chunk_index,
                "section_title": next_chunk.section_title,
                "snippet": next_chunk.content[:90],
            }
            if next_chunk
            else None
        ),
        "linked_rules": linked_rules,
    }


@router.put("/chunks/{chunk_id}")
def update_kb_chunk(
    chunk_id: str,
    body: KBChunkUpdate,
    user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    chunk = db.get(KBChunk, chunk_id)
    if not chunk:
        raise HTTPException(status_code=404, detail="切片不存在")

    if body.section_title is not None:
        chunk.section_title = body.section_title.strip()
    if body.content is not None:
        new_content = body.content.strip()
        if not new_content:
            raise HTTPException(status_code=400, detail="切片正文不能为空")
        chunk.content = new_content

    # Recompute semantic embedding vector immediately after edit
    emb = embed_single(f"{chunk.section_title} {chunk.content}", db=db)
    chunk.embedding_json = json.dumps(emb)
    db.commit()
    return get_kb_chunk_detail(chunk_id, user, db)


@router.delete("/chunks/{chunk_id}")
def delete_kb_chunk(
    chunk_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    chunk = db.get(KBChunk, chunk_id)
    if not chunk:
        raise HTTPException(status_code=404, detail="切片不存在")
    doc = db.get(KBDocument, chunk.kb_document_id)
    db.delete(chunk)
    db.flush()
    if doc:
        doc.chunk_count = db.query(KBChunk).filter(KBChunk.kb_document_id == doc.id).count()
    db.commit()
    return {"ok": True}


@router.post("/chunks/batch-delete")
def batch_delete_kb_chunks(
    body: BatchDeleteRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    chunks = db.query(KBChunk).filter(KBChunk.id.in_(body.ids)).all()
    affected_doc_ids = {c.kb_document_id for c in chunks}
    for c in chunks:
        db.delete(c)
    db.flush()
    for did in affected_doc_ids:
        doc = db.get(KBDocument, did)
        if doc:
            doc.chunk_count = db.query(KBChunk).filter(KBChunk.kb_document_id == did).count()
    db.commit()
    return {"deleted_count": len(chunks)}


@router.post("/documents/batch-delete")
def batch_delete_kb_documents(
    body: BatchDeleteRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    docs = db.query(KBDocument).filter(KBDocument.id.in_(body.ids)).all()
    for d in docs:
        db.delete(d)
    db.commit()
    return {"deleted_count": len(docs)}


@router.post("/rule-sets/{rule_set_id}/rules/batch-publish")
def batch_publish_rules(
    rule_set_id: str,
    body: BatchPublishRulesRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    q = db.query(ComplianceRule).filter(
        ComplianceRule.rule_set_id == rule_set_id,
        ComplianceRule.status == "DRAFT",
    )
    if body.rule_ids:
        q = q.filter(ComplianceRule.id.in_(body.rule_ids))
    drafts = q.all()
    for r in drafts:
        r.status = "PUBLISHED"
    db.commit()
    return {"published_count": len(drafts)}


@router.get("/rule-sets/{rule_set_id}/export-csv")
def export_rule_set_csv(
    rule_set_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rs = db.get(RuleSet, rule_set_id)
    if not rs:
        raise HTTPException(status_code=404, detail="规则集不存在")
    rules = (
        db.query(ComplianceRule)
        .filter(ComplianceRule.rule_set_id == rule_set_id)
        .order_by(ComplianceRule.rule_code.asc())
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "规则编号",
            "规则标题",
            "规则分类",
            "检查类型(THRESHOLD_CHECK/MANDATORY_PRESENCE/SEMANTIC_RISK)",
            "风险等级(HIGH/MEDIUM/LOW)",
            "合规标准描述",
            "不合规红线条件",
            "检索关键词(逗号分隔)",
            "状态(PUBLISHED/DRAFT)",
        ]
    )
    for r in rules:
        try:
            kws = ",".join(json.loads(r.keywords_json or "[]"))
        except Exception:
            kws = ""
        writer.writerow(
            [
                r.rule_code,
                r.title,
                r.category,
                r.check_type,
                r.default_severity,
                r.standard_desc,
                r.redline_desc,
                kws,
                r.status,
            ]
        )
    encoded = quote(f"{rs.name}_{rs.version}_规则清单.csv")
    return Response(
        content=("\ufeff" + buf.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.post("/rule-sets/{rule_set_id}/import-csv")
async def import_rule_set_csv(
    rule_set_id: str,
    file: UploadFile = File(...),
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not db.get(RuleSet, rule_set_id):
        raise HTTPException(status_code=404, detail="规则集不存在")

    try:
        raw_bytes = read_upload_bytes_limited(file)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text.strip():
        raise HTTPException(status_code=400, detail="CSV 文件为空或编码无法识别（建议使用 UTF-8 或 GBK）")

    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if len(rows) < 2:
        raise HTTPException(status_code=400, detail="CSV 至少需要包含表头和 1 条规则记录")

    existing_codes = {
        r.rule_code.strip()
        for r in db.query(ComplianceRule).filter(ComplianceRule.rule_set_id == rule_set_id).all()
    }
    imported = 0
    skipped = 0

    for row in rows[1:]:
        if not row or len(row) < 6:
            skipped += 1
            continue
        code = row[0].strip()
        title = row[1].strip()
        category = (row[2].strip() if len(row) > 2 else "") or "通用条款"
        check_type = (row[3].strip().upper() if len(row) > 3 else "") or "SEMANTIC_RISK"
        if check_type not in {"THRESHOLD_CHECK", "MANDATORY_PRESENCE", "SEMANTIC_RISK"}:
            check_type = "SEMANTIC_RISK"
        severity = (row[4].strip().upper() if len(row) > 4 else "") or "MEDIUM"
        if severity not in {"HIGH", "MEDIUM", "LOW"}:
            severity = "MEDIUM"
        standard_desc = row[5].strip()
        redline_desc = (row[6].strip() if len(row) > 6 else "") or f"未满足「{title}」合规标准"
        kws_raw = row[7].strip() if len(row) > 7 else ""
        status = (row[8].strip().upper() if len(row) > 8 else "") or "PUBLISHED"
        if status not in {"PUBLISHED", "DRAFT"}:
            status = "PUBLISHED"

        if not code or not title or not standard_desc or code in existing_codes:
            skipped += 1
            continue

        kws = [k.strip() for k in kws_raw.replace("，", ",").split(",") if k.strip()]
        db.add(
            ComplianceRule(
                rule_set_id=rule_set_id,
                rule_code=code,
                title=title,
                category=category,
                check_type=check_type,
                default_severity=severity,
                standard_desc=standard_desc,
                redline_desc=redline_desc,
                keywords_json=json.dumps(kws, ensure_ascii=False),
                threshold_config_json="{}",
                status=status,
            )
        )
        existing_codes.add(code)
        imported += 1

    db.commit()
    return {"imported_count": imported, "skipped_count": skipped}


@router.post("/documents/{doc_id}/extract-rules")
def extract_rules_from_document(
    doc_id: str,
    body: ExtractRulesRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    try:
        return extract_rules_from_kb_document(
            db,
            doc_id=doc_id,
            rule_set_id=body.rule_set_id,
            max_rules=max(1, min(30, body.max_rules)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/documents/{doc_id}")
def delete_kb_document(
    doc_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    doc = db.get(KBDocument, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="制度文档不存在")
    db.delete(doc)
    db.commit()
    return {"ok": True}


@router.post("/documents/upload")
async def upload_kb_document(
    file: UploadFile = File(...),
    title: str = Form(""),
    doc_type: str = Form("GENERAL"),
    user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    orig_name = file.filename or "policy.docx"
    ext = Path(orig_name).suffix.lower()
    if ext not in {".doc", ".docx", ".pptx", ".xlsx", ".pdf", ".txt", ".md"}:
        raise HTTPException(
            status_code=400,
            detail=f"暂不支持 {ext} 格式（支持 .doc / .docx / .pptx / .xlsx / .pdf / .txt / .md）",
        )

    dest = settings.data_path / "uploads" / f"kb_{uuid.uuid4()}{ext}"
    try:
        save_upload_file_limited(file, dest)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc))

    parsed = parse_document(dest)
    if not parsed.blocks:
        raise HTTPException(status_code=400, detail="制度文档未解析到有效文本内容")

    kb_doc = KBDocument(
        title=title.strip() or Path(orig_name).stem,
        doc_type=doc_type,
        source_filename=orig_name,
        uploaded_by=user.display_name if user else "法务审核员",
    )
    db.add(kb_doc)
    db.flush()

    # Merge short consecutive blocks into semantically meaningful ~350-char chunks locally
    chunks_buffer = []
    cur_sec = "总则"
    cur_text = ""
    for b in parsed.blocks:
        if b.block_type == "heading":
            if cur_text.strip():
                chunks_buffer.append((cur_sec, cur_text.strip()))
                cur_text = ""
            cur_sec = b.raw_text[:80]
        else:
            if len(cur_text) + len(b.raw_text) > 450 and cur_text.strip():
                chunks_buffer.append((cur_sec, cur_text.strip()))
                cur_text = b.raw_text
            else:
                cur_text = (cur_text + "\n" + b.raw_text).strip()
    if cur_text.strip():
        chunks_buffer.append((cur_sec, cur_text.strip()))

    emb_cfg = load_embedding_config(db)
    chunk_texts = [f"{sec} {content}" for sec, content in chunks_buffer]
    vectors = embed_texts(chunk_texts, emb_cfg)

    for idx, ((sec, content), emb) in enumerate(zip(chunks_buffer, vectors)):
        db.add(
            KBChunk(
                kb_document_id=kb_doc.id,
                chunk_index=idx,
                section_title=sec,
                content=content,
                embedding_json=json.dumps(emb),
            )
        )

    kb_doc.chunk_count = len(chunks_buffer)
    db.commit()
    return {"id": kb_doc.id, "title": kb_doc.title, "chunk_count": kb_doc.chunk_count}


@router.post("/import-xlsx/preview")
async def preview_xlsx_compliance_library(
    file: UploadFile = File(...),
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    """
    Parses a multi-sheet .xlsx compliance matrix (e.g. 14 business-domain sheets)
    and returns sheet summaries, detected headers, sample rows, and smart column mapping.
    """
    orig_name = file.filename or "compliance.xlsx"
    if Path(orig_name).suffix.lower() != ".xlsx":
        raise HTTPException(status_code=400, detail="请上传标准 .xlsx Excel 文件（若是老版 .xls 请另存为 .xlsx）")

    temp_id = str(uuid.uuid4())
    dest = settings.data_path / "uploads" / f"xlsx_import_{temp_id}.xlsx"
    try:
        save_upload_file_limited(file, dest)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc))

    try:
        sheets = parse_xlsx_workbook(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}")

    if not sheets:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="未在 Excel 中解析到有效数据表")

    return {
        "temp_file_id": temp_id,
        "file_name": orig_name,
        "sheet_count": len(sheets),
        "total_rows": sum(len(s.rows) for s in sheets),
        "default_headers": sheets[0].headers,
        "suggested_mapping": sheets[0].suggested_mapping,
        "sheets": [
            {
                "name": s.name,
                "row_count": len(s.rows),
                "headers": s.headers,
                "suggested_mapping": s.suggested_mapping,
                "preview_rows": s.rows[:3],
            }
            for s in sheets
        ],
    }


@router.post("/import-xlsx/commit")
def commit_xlsx_compliance_library(
    body: XlsxImportCommitRequest,
    user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    """
    Imports selected sheets of a multi-sheet .xlsx compliance library into structured
    RuleSets & ComplianceRules (preserving 风险编号/业务领域/业务类别/合规义务/合规风险/风险等级/义务溯源/溯源类型/归口部门)
    and computes real semantic embeddings via the configured embedding engine.
    """
    src = settings.data_path / "uploads" / f"xlsx_import_{body.temp_file_id}.xlsx"
    if not src.exists():
        raise HTTPException(status_code=404, detail="预览临时文件已过期，请重新上传 Excel 文件")

    sheets = parse_xlsx_workbook(src)
    selected_set = set(body.selected_sheets) if body.selected_sheets else {s.name for s in sheets}
    target_sheets = [s for s in sheets if s.name in selected_set]
    if not target_sheets:
        raise HTTPException(status_code=400, detail="请至少勾选一个要导入的 Sheet")

    emb_cfg = load_embedding_config(db)
    created_rule_sets = []
    total_imported = 0
    total_skipped = 0
    created_kb_chunks = 0

    for sh in target_sheets:
        # Resolve effective column mapping (user overrides or per-sheet auto-detection)
        cmap = dict(sh.suggested_mapping)
        for k, v in (body.column_mapping or {}).items():
            if v is not None and v < len(sh.headers):
                cmap[k] = v

        # Determine target RuleSet
        if body.mode == "MERGE" and body.target_rule_set_id:
            rs = db.get(RuleSet, body.target_rule_set_id)
            if not rs:
                raise HTTPException(status_code=404, detail="目标规则集不存在")
        else:
            rs_name = f"{sh.name} · 合规义务清单"
            rs = db.query(RuleSet).filter(RuleSet.name == rs_name).first()
            if not rs:
                rs = RuleSet(
                    name=rs_name,
                    description=f"从 Excel 合规库工作表「{sh.name}」自动导入的结构化合规义务与风险清单。",
                    doc_type=body.doc_type,
                    party_stance=body.party_stance,
                    version="v1.0",
                    is_active=True,
                )
                db.add(rs)
                db.flush()
            created_rule_sets.append({"id": rs.id, "name": rs.name, "sheet": sh.name})

        # Optional RAG policy doc mirror for full traceability
        kb_doc = None
        if body.also_index_to_rag:
            kb_doc = KBDocument(
                title=f"《Excel合规库 · {sh.name}》",
                doc_type=body.doc_type,
                source_filename=f"{sh.name}.xlsx",
                uploaded_by=user.display_name if user else "法务审核员",
            )
            db.add(kb_doc)
            db.flush()

        existing_codes = {
            r.rule_code.strip()
            for r in db.query(ComplianceRule).filter(ComplianceRule.rule_set_id == rs.id).all()
        }

        pending_rules: List[ComplianceRule] = []
        pending_rule_texts: List[str] = []
        pending_chunks: List[KBChunk] = []
        pending_chunk_texts: List[str] = []

        def _cell(row: List[str], key: str) -> str:
            idx = cmap.get(key)
            if idx is None or idx < 0 or idx >= len(row):
                return ""
            return row[idx].strip()

        for r_i, row in enumerate(sh.rows, start=1):
            obligation = _cell(row, "standard_desc")
            risk = _cell(row, "redline_desc")
            if not obligation and not risk:
                total_skipped += 1
                continue

            domain = _cell(row, "domain") or sh.name
            category = _cell(row, "category") or domain
            code = _cell(row, "rule_code") or f"{sh.name[:4]}-{r_i:03d}"
            if code in existing_codes:
                total_skipped += 1
                continue
            existing_codes.add(code)

            raw_title = _cell(row, "title")
            if not raw_title:
                # Build crisp title from 业务类别 + concise head of 合规义务
                core = (obligation or risk).replace("\n", " ").strip()
                raw_title = f"{category}：{core[:24]}" if len(core) > 24 else f"{category}：{core}"

            sev = normalize_severity(_cell(row, "default_severity"))
            legal_src = _cell(row, "legal_source")
            src_type = _cell(row, "source_type")
            owner_dept = normalize_multi_value_cell(_cell(row, "owner_department"))

            combined_for_kw = f"{domain} {category} {raw_title} {obligation} {risk}"
            # Classify check_type heuristically
            if any(c in combined_for_kw for c in ("%", "％", "工作日", "日内", "个月", "小时", "上限", "下限", "不得超过", "不少于")):
                ctype = "THRESHOLD_CHECK"
            elif any(c in combined_for_kw for c in ("必须包含", "必须明确", "必须签署", "必备", "须提供", "须提交", "应当约定")):
                ctype = "MANDATORY_PRESENCE"
            else:
                ctype = "SEMANTIC_RISK"

            kws = extract_key_terms(combined_for_kw, top_k=8)

            chunk_id = None
            if kb_doc is not None:
                c_text = (
                    f"【{code} | {domain} / {category} | 风险等级：{sev}】\n"
                    f"合规义务：{obligation or '—'}\n"
                    f"合规风险：{risk or '—'}\n"
                    f"义务溯源：{legal_src or '—'}（{src_type or '内部规范'}）\n"
                    f"归口部门：{owner_dept or '—'}"
                )
                ch = KBChunk(
                    kb_document_id=kb_doc.id,
                    chunk_index=len(pending_chunks),
                    section_title=f"{code} {raw_title[:40]}",
                    content=c_text,
                    embedding_json="[]",
                )
                db.add(ch)
                db.flush()
                chunk_id = ch.id
                pending_chunks.append(ch)
                pending_chunk_texts.append(f"{ch.section_title} {c_text}")

            rule_obj = ComplianceRule(
                rule_set_id=rs.id,
                rule_code=code,
                title=raw_title[:180],
                category=category[:80],
                check_type=ctype,
                default_severity=sev,
                standard_desc=obligation or risk,
                redline_desc=risk or f"未履行合规义务：{obligation}",
                legal_source=legal_src,
                source_type=src_type[:80],
                owner_department=owner_dept[:100],
                keywords_json=json.dumps(kws, ensure_ascii=False),
                threshold_config_json="{}",
                source_chunk_ids_json=json.dumps([chunk_id] if chunk_id else []),
                embedding_json="[]",
                status="PUBLISHED",
            )
            db.add(rule_obj)
            pending_rules.append(rule_obj)
            pending_rule_texts.append(f"{domain} {category} {raw_title} {obligation} {risk} {legal_src}")
            total_imported += 1

        # Compute embeddings in batch via configured real embedding engine (Ollama bge-m3 / API / local)
        if pending_rule_texts:
            r_vecs = embed_texts(pending_rule_texts, emb_cfg)
            for robj, vec in zip(pending_rules, r_vecs):
                robj.embedding_json = json.dumps(vec)
        if kb_doc is not None and pending_chunk_texts:
            c_vecs = embed_texts(pending_chunk_texts, emb_cfg)
            for ch, vec in zip(pending_chunks, c_vecs):
                ch.embedding_json = json.dumps(vec)
            kb_doc.chunk_count = len(pending_chunks)
            created_kb_chunks += len(pending_chunks)

    db.commit()
    src.unlink(missing_ok=True)
    return {
        "imported_rules": total_imported,
        "skipped_rows": total_skipped,
        "created_rule_sets": created_rule_sets,
        "created_kb_chunks": created_kb_chunks,
        "embedding_provider": emb_cfg.provider,
    }


@router.post("/reindex-embeddings")
def reindex_all_embeddings(
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    """Recomputes vectors for all KBChunks and ComplianceRules using the active Embedding engine."""
    emb_cfg = load_embedding_config(db)

    chunks = db.query(KBChunk).all()
    if chunks:
        c_texts = [f"{c.section_title} {c.content}" for c in chunks]
        c_vecs = embed_texts(c_texts, emb_cfg)
        for ch, vec in zip(chunks, c_vecs):
            ch.embedding_json = json.dumps(vec)

    rules = db.query(ComplianceRule).all()
    if rules:
        r_texts = [
            f"{r.category} {r.title} {r.standard_desc} {r.redline_desc} {r.legal_source or ''}"
            for r in rules
        ]
        r_vecs = embed_texts(r_texts, emb_cfg)
        for r, vec in zip(rules, r_vecs):
            r.embedding_json = json.dumps(vec)
            r.keywords_json = json.dumps(
                extract_key_terms(f"{r.category} {r.title} {r.standard_desc} {r.redline_desc}", top_k=8),
                ensure_ascii=False,
            )

    db.commit()
    dim = len(json.loads(chunks[0].embedding_json)) if chunks else (len(json.loads(rules[0].embedding_json)) if rules else 0)
    return {
        "reindexed_chunks": len(chunks),
        "reindexed_rules": len(rules),
        "provider": emb_cfg.provider,
        "model": emb_cfg.model if emb_cfg.provider != "LOCAL_HASH" else "local-jieba-hash-128d",
        "dim": dim,
    }


@router.post("/rules/refresh-keywords")
def refresh_rule_keywords(
    rule_set_id: str = Query(""),
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    """Re-extracts clean domain keywords for existing ComplianceRules using jieba POS segmentation."""
    q = db.query(ComplianceRule)
    if rule_set_id.strip():
        q = q.filter(ComplianceRule.rule_set_id == rule_set_id.strip())
    rules = q.all()
    for r in rules:
        kws = extract_key_terms(
            f"{r.category} {r.title} {r.standard_desc} {r.redline_desc}",
            top_k=8,
        )
        r.keywords_json = json.dumps(kws, ensure_ascii=False)
    db.commit()
    return {"updated_count": len(rules)}


@router.post("/search")
def search_kb_chunks(
    body: KBSearchRequest,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    chunks = db.query(KBChunk).all()
    if not chunks or not body.query.strip():
        return []
    texts = [f"{c.section_title} {c.content}" for c in chunks]
    embs = [json.loads(c.embedding_json or "[]") for c in chunks]
    emb_cfg = load_embedding_config(db)
    q_emb = embed_single(body.query, cfg=emb_cfg)
    ranked = hybrid_rank(body.query, texts, doc_embeddings=embs, query_embedding=q_emb, top_k=body.top_k)

    doc_map = {d.id: d.title for d in db.query(KBDocument).all()}
    return [
        {
            "chunk_id": chunks[i].id,
            "document_title": doc_map.get(chunks[i].kb_document_id, ""),
            "section_title": chunks[i].section_title,
            "content": chunks[i].content,
            "score": round(score, 4),
        }
        for i, score in ranked
        if score > 0.05
    ]


@router.get("/exceptions")
def list_exceptions(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(RuleFeedbackExample)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(or_(RuleFeedbackExample.quoted_text.ilike(kw), RuleFeedbackExample.reason.ilike(kw)))
    rows, meta = paginate_query(q.order_by(RuleFeedbackExample.created_at.desc()), page=page, page_size=page_size)
    rule_map = {r.id: (r.rule_code, r.title) for r in db.query(ComplianceRule).all()}
    items = [
        {
            "id": e.id,
            "rule_id": e.rule_id,
            "rule_code": rule_map.get(e.rule_id, ("", ""))[0],
            "rule_title": rule_map.get(e.rule_id, ("", ""))[1],
            "quoted_text": e.quoted_text,
            "reason": e.reason,
            "created_by": e.created_by,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in rows
    ]
    return {"items": items, **meta}


@router.delete("/exceptions/{example_id}")
def delete_exception(
    example_id: str,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    ex = db.get(RuleFeedbackExample, example_id)
    if not ex:
        raise HTTPException(status_code=404, detail="例外案例不存在")
    db.delete(ex)
    db.commit()
    return {"ok": True}


@router.post("/exceptions/batch-delete")
def batch_delete_exceptions(
    body: BatchDeleteRequest,
    _user: User = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    rows = db.query(RuleFeedbackExample).filter(RuleFeedbackExample.id.in_(body.ids)).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return {"deleted_count": len(rows)}
