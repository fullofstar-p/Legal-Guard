import json
from pathlib import Path
import shutil
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    ComplianceRule,
    KBChunk,
    KBDocument,
    RuleFeedbackExample,
    RuleSet,
    User,
)
from app.schemas import KBSearchRequest, RuleCreate, RuleSetCreate, RuleUpdate
from app.services.parser import parse_document
from app.services.retriever import compute_local_embedding, hybrid_rank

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
def list_rules(rule_set_id: str, db: Session = Depends(get_db)):
    rules = (
        db.query(ComplianceRule)
        .filter(ComplianceRule.rule_set_id == rule_set_id)
        .order_by(ComplianceRule.rule_code.asc())
        .all()
    )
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
    return out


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


@router.get("/documents")
def list_kb_documents(db: Session = Depends(get_db)):
    docs = db.query(KBDocument).order_by(KBDocument.created_at.desc()).all()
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
                    }
                    for c in chunks
                ],
            }
        )
    return out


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
    if ext not in {".docx", ".pdf", ".txt", ".md"}:
        raise HTTPException(status_code=400, detail=f"暂不支持 {ext} 格式")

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
def list_exceptions(db: Session = Depends(get_db)):
    rows = db.query(RuleFeedbackExample).order_by(RuleFeedbackExample.created_at.desc()).all()
    rule_map = {r.id: (r.rule_code, r.title) for r in db.query(ComplianceRule).all()}
    return [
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
