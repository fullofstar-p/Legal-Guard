from collections import Counter
import csv
import io
import json
import math
from pathlib import Path
import shutil
from typing import Optional
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.pagination import paginate_query
from app.models import (
    ComplianceRule,
    KBChunk,
    KBDocument,
    RuleFeedbackExample,
    RuleSet,
    User,
)
from app.schemas import (
    BatchDeleteRequest,
    BatchPublishRulesRequest,
    ExtractRulesRequest,
    KBChunkUpdate,
    KBSearchRequest,
    RuleCreate,
    RuleSetCreate,
    RuleUpdate,
)
from app.services.parser import parse_document
from app.services.retriever import compute_local_embedding, hybrid_rank, tokenize_zh
from app.services.rule_extractor import extract_rules_from_kb_document

router = APIRouter(prefix="/api/kb", tags=["Knowledge Base & Rules"])


def _require_editor_role(db: Session, x_user: Optional[str]):
    user = db.query(User).filter(User.username == (x_user or "legal")).first()
    if user and user.role == "BUSINESS":
        raise HTTPException(status_code=403, detail="权限不足：仅管理员或法务审核员可修改合规知识库与规则清单")
    return user


@router.get("/rule-sets")
def list_rule_sets(db: Session = Depends(get_db)):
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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


@router.get("/rule-sets/{rule_set_id}/rules")
def list_rules(
    rule_set_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
    if not db.get(RuleSet, rule_set_id):
        raise HTTPException(status_code=404, detail="规则集不存在")

    rule = ComplianceRule(
        rule_set_id=rule_set_id,
        rule_code=body.rule_code,
        title=body.title,
        category=body.category,
        check_type=body.check_type,
        default_severity=body.default_severity,
        standard_desc=body.standard_desc,
        redline_desc=body.redline_desc,
        keywords_json=json.dumps(body.keywords, ensure_ascii=False),
        threshold_config_json=json.dumps(body.threshold_config, ensure_ascii=False),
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
    rule = db.get(ComplianceRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="规则不存在")
    db.delete(rule)
    db.commit()
    return {"ok": True}


@router.post("/rules/batch-delete")
def batch_delete_rules(
    body: BatchDeleteRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
def get_kb_chunk_detail(chunk_id: str, db: Session = Depends(get_db)):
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

    # Top indexed multi-char tokens for transparent BM25 inspection
    tokens = [t for t in tokenize_zh(f"{chunk.section_title} {chunk.content}") if len(t) >= 2]
    top_tokens = [tok for tok, _ in Counter(tokens).most_common(12)]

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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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

    # Recompute local embedding vector immediately after edit
    emb = compute_local_embedding(f"{chunk.section_title} {chunk.content}")
    chunk.embedding_json = json.dumps(emb)
    db.commit()
    return get_kb_chunk_detail(chunk_id, db)


@router.delete("/chunks/{chunk_id}")
def delete_kb_chunk(
    chunk_id: str,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
def export_rule_set_csv(rule_set_id: str, db: Session = Depends(get_db)):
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
    if not db.get(RuleSet, rule_set_id):
        raise HTTPException(status_code=404, detail="规则集不存在")

    raw_bytes = await file.read()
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    user = _require_editor_role(db, x_user)
    orig_name = file.filename or "policy.docx"
    ext = Path(orig_name).suffix.lower()
    if ext not in {".docx", ".pptx", ".pdf", ".txt", ".md"}:
        raise HTTPException(status_code=400, detail=f"暂不支持 {ext} 格式（支持 .docx / .pptx / .pdf / .txt / .md）")

    dest = settings.data_path / "uploads" / f"kb_{uuid.uuid4()}{ext}"
    with dest.open("wb") as fp:
        shutil.copyfileobj(file.file, fp)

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

    for idx, (sec, content) in enumerate(chunks_buffer):
        emb = compute_local_embedding(f"{sec} {content}")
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


@router.post("/search")
def search_kb_chunks(body: KBSearchRequest, db: Session = Depends(get_db)):
    chunks = db.query(KBChunk).all()
    if not chunks or not body.query.strip():
        return []
    texts = [f"{c.section_title} {c.content}" for c in chunks]
    embs = [json.loads(c.embedding_json or "[]") for c in chunks]
    ranked = hybrid_rank(body.query, texts, doc_embeddings=embs, top_k=body.top_k)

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
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
    ex = db.get(RuleFeedbackExample, example_id)
    if not ex:
        raise HTTPException(status_code=404, detail="例外案例不存在")
    db.delete(ex)
    db.commit()
    return {"ok": True}


@router.post("/exceptions/batch-delete")
def batch_delete_exceptions(
    body: BatchDeleteRequest,
    x_user: Optional[str] = Header(default="legal", alias="X-User"),
    db: Session = Depends(get_db),
):
    _require_editor_role(db, x_user)
    if not body.ids:
        return {"deleted_count": 0}
    rows = db.query(RuleFeedbackExample).filter(RuleFeedbackExample.id.in_(body.ids)).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return {"deleted_count": len(rows)}
