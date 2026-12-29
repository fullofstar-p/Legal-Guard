"""
Policy Document -> Structured Checklist Rule Draft Extractor.
Supports both Live LLM extraction (fast_model via OpenAI-compatible API, batched concurrently)
and deterministic Local Clause Extraction when external LLM_API_KEY is not configured.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
from typing import Dict, List, Set, Tuple
from sqlalchemy.orm import Session

from app.models import ComplianceRule, KBChunk, KBDocument, RuleSet
from app.services.llm_client import LLMRuntimeConfig, invoke_llm_http, load_llm_config
from app.services.retriever import tokenize_zh


_RULE_EXTRACT_SYSTEM_PROMPT = """你是一位资深中国企业法务与合规制度专家。
你的任务是从企业内部管理制度/法规切片中，提炼出**可直接用于合同/方案自动审查的结构化检查清单规则（Checklist）**。

提炼要求：
1. 只提炼具有明确可核查约束力（如禁止红线、必须包含、数值/时限/比例要求、审批/验收边界、权责归属）的条款，跳过纯背景介绍或目录性描述。
2. 每条规则必须指明所属 `source_chunk_index`（对应输入切片的编号）。
3. `check_type` 只能取以下三值之一：
   - `THRESHOLD_CHECK`：有明确数字、百分比、天数、月数、SLA 指标等阈值；
   - `MANDATORY_PRESENCE`：强制要求必须包含某项条款、文档、清单或承诺；
   - `SEMANTIC_RISK`：涉及禁止性红线、权属、排他、责任限制等语义判断。
4. `default_severity` 取 `HIGH`（严禁/红线/一票否决/安全法律风险）、`MEDIUM`（常规制度要求）或 `LOW`（建议优化）。

请仅返回一个合法 JSON 对象：
{
  "rules": [
    {
      "title": "简明规则标题（8-24字）",
      "category": "规则分类（如开源合规/数据安全/违约责任/交付验收/商务财务）",
      "check_type": "THRESHOLD_CHECK | MANDATORY_PRESENCE | SEMANTIC_RISK",
      "default_severity": "HIGH | MEDIUM | LOW",
      "standard_desc": "合规标准描述（40-120字）",
      "redline_desc": "不合规红线判定条件（30-100字）",
      "keywords": ["关键词1", "关键词2", "关键词3", "关键词4"],
      "source_chunk_index": 0
    }
  ]
}"""

_PREFIX_BY_DOC_TYPE = {
    "PURCHASE": "PUR",
    "SALES": "SAL",
    "NDA": "NDA",
    "PROPOSAL": "PRO",
    "BIDDING": "BID",
}

_IMPERATIVE_CUES = [
    "严禁", "禁止", "不得", "必须", "应当", "须经", "须明确", "须提供", "须提交",
    "红线", "强制", "不少于", "不超过", "不低于", "不高于", "一票否决", "须符合",
]
_HIGH_SEV_CUES = [
    "严禁", "禁止", "红线", "一票否决", "强制", "越权", "泄密", "高危", "GPL", "AGPL",
    "跨境", "等保", "违约", "商业贿赂", "无限连带",
]
_THRESHOLD_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(%|％|小时|个?工作日|日|天|个?月|年|万元|万)")
_MANDATORY_CUES = ["必须包含", "必须明确", "必须建立", "须提供", "须提交", "必交", "强制性", "必备", "必须嵌入"]
_BRACKET_TITLE_RE = re.compile(r"【([^】]{2,26})】")
_STOP_TOKENS = {
    "甲方", "乙方", "本条", "规定", "要求", "相关", "应当", "必须", "进行", "以及",
    "或者", "不得", "包括", "通过", "以上", "以下", "其中", "作为", "用于", "需要",
}


def _infer_category(text: str) -> str:
    cat_rules = [
        ("开源与知识产权", ["开源", "GPL", "AGPL", "MIT", "Apache", "知识产权", "著作权", "专利", "源代码"]),
        ("数据与信息安全", ["数据安全", "等保", "保密", "越权", "漏洞", "隐私", "跨境", "安全"]),
        ("商务与财务", ["付款", "发票", "账期", "结算", "价格", "费用", "预算", "质保金"]),
        ("违约与赔偿", ["违约", "滞纳金", "赔偿", "罚则", "解约", "责任上限"]),
        ("交付与验收", ["验收", "交付", "里程碑", "质保", "SLA", "可用性", "运维", "测试", "上线"]),
        ("廉洁与履约管控", ["转包", "分包", "贿赂", "廉洁", "外包", "准入", "审计"]),
    ]
    for cat, kws in cat_rules:
        if any(k in text for k in kws):
            return cat
    return "制度合规"


def _local_extract_rules_from_chunks(
    chunks: List[KBChunk],
    max_rules: int = 15,
) -> List[dict]:
    """
    Deterministic high-signal local extractor for Demo Mode (no external API Key required).
    Parses real Chinese policy manuals (numbered articles, 【标题】, 严禁/必须/不得 clauses).
    """
    scored_candidates: List[Tuple[int, KBChunk, str, str]] = []

    for ch in chunks:
        full = f"{ch.section_title}\n{ch.content}"
        cue_hits = sum(1 for c in _IMPERATIVE_CUES if c in full)
        if cue_hits == 0 or len(ch.content.strip()) < 24:
            continue

        # Extract crisp title from 【...】 or section_title
        bm = _BRACKET_TITLE_RE.search(ch.content) or _BRACKET_TITLE_RE.search(ch.section_title or "")
        if bm:
            title = bm.group(1).strip()
        else:
            raw_sec = re.sub(r"^第[一二三四五六七八九十百零\d]+[条章节]\s*", "", (ch.section_title or "").strip())
            title = raw_sec[:24] if len(raw_sec) >= 3 else ch.content[:22].replace("\n", " ")

        # Prioritize high-signal redline/threshold clauses
        sev_bonus = sum(2 for c in _HIGH_SEV_CUES if c in full)
        thresh_bonus = 2 if _THRESHOLD_RE.search(full) else 0
        priority = cue_hits + sev_bonus + thresh_bonus
        scored_candidates.append((priority, ch, title, full))

    scored_candidates.sort(key=lambda x: (-x[0], x[1].chunk_index))
    seen_titles: Set[str] = set()
    extracted: List[dict] = []

    for _, ch, title, full in scored_candidates:
        if len(extracted) >= max_rules:
            break
        clean_title = title.strip("：:。；; ")
        if not clean_title or clean_title in seen_titles:
            continue
        seen_titles.add(clean_title)

        has_thresh = bool(_THRESHOLD_RE.search(ch.content))
        has_mandatory = any(m in ch.content for m in _MANDATORY_CUES)
        if has_thresh:
            check_type = "THRESHOLD_CHECK"
        elif has_mandatory:
            check_type = "MANDATORY_PRESENCE"
        else:
            check_type = "SEMANTIC_RISK"

        severity = "HIGH" if any(c in full for c in _HIGH_SEV_CUES) else "MEDIUM"
        category = _infer_category(full)

        # Build concise standard & redline summary from the actual policy text
        sentences = [s.strip() for s in re.split(r"[。；;\n]+", ch.content) if len(s.strip()) >= 8]
        redline_sents = [s for s in sentences if any(k in s for k in ("严禁", "禁止", "不得", "红线"))]
        std_sents = [s for s in sentences if any(k in s for k in ("必须", "应当", "须", "优先", "确保", "原则上"))]

        standard_desc = "；".join((std_sents or sentences)[:2])[:180]
        if redline_sents:
            redline_desc = "；".join(redline_sents[:2])[:160]
        else:
            redline_desc = f"待审文档未满足「{clean_title}」要求，或存在与本条制度相悖的约定。"

        tokens = [
            t
            for t in tokenize_zh(f"{clean_title} {ch.content}")
            if len(t) >= 2 and t not in _STOP_TOKENS and not t.isdigit()
        ]
        keywords = [tok for tok, _ in Counter(tokens).most_common(6)]

        extracted.append(
            {
                "title": clean_title,
                "category": category,
                "check_type": check_type,
                "default_severity": severity,
                "standard_desc": standard_desc,
                "redline_desc": redline_desc,
                "keywords": keywords,
                "source_chunk_index": ch.chunk_index,
                "source_chunk_id": ch.id,
            }
        )

    return extracted


def _extract_batch_live_llm(
    cfg: LLMRuntimeConfig,
    doc_title: str,
    rule_set_name: str,
    party_stance: str,
    batch_chunks: List[Tuple[int, str, str, str]],  # (chunk_index, chunk_id, section_title, content)
) -> List[dict]:
    chunks_text = "\n\n".join(
        f"[切片索引 {c_idx} | 章节: {sec}]\n{cnt}"
        for c_idx, _, sec, cnt in batch_chunks
    )
    user_prompt = (
        f"【来源制度文档】{doc_title}\n"
        f"【目标审查清单】{rule_set_name}（我方立场：{party_stance}）\n\n"
        f"请从以下制度切片中提炼结构化合规审查规则（最多提炼 5 条高价值规则）：\n\n"
        f"{chunks_text}"
    )
    resp = invoke_llm_http(
        cfg,
        stage="RULE_EXTRACT",
        system_prompt=_RULE_EXTRACT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        use_fast_model=True,
    )
    parsed = resp.parsed_json or {}
    raw_rules = parsed.get("rules", [])
    if not isinstance(raw_rules, list):
        return []

    idx_to_id = {c_idx: cid for c_idx, cid, _, _ in batch_chunks}
    default_cid = batch_chunks[0][1] if batch_chunks else ""
    cleaned: List[dict] = []

    for r in raw_rules:
        if not isinstance(r, dict) or not str(r.get("title", "")).strip():
            continue
        ctype = str(r.get("check_type", "SEMANTIC_RISK")).upper()
        if ctype not in {"THRESHOLD_CHECK", "MANDATORY_PRESENCE", "SEMANTIC_RISK"}:
            ctype = "SEMANTIC_RISK"
        sev = str(r.get("default_severity", "MEDIUM")).upper()
        if sev not in {"HIGH", "MEDIUM", "LOW"}:
            sev = "MEDIUM"
        src_idx = r.get("source_chunk_index")
        src_id = idx_to_id.get(src_idx, default_cid)
        kws = r.get("keywords", [])
        if not isinstance(kws, list):
            kws = []
        cleaned.append(
            {
                "title": str(r.get("title", "")).strip()[:80],
                "category": str(r.get("category", "制度合规")).strip()[:40] or "制度合规",
                "check_type": ctype,
                "default_severity": sev,
                "standard_desc": str(r.get("standard_desc", "")).strip() or str(r.get("title", "")),
                "redline_desc": str(r.get("redline_desc", "")).strip() or "违背该制度条文规定",
                "keywords": [str(k).strip() for k in kws if str(k).strip()][:8],
                "source_chunk_id": src_id,
            }
        )
    return cleaned


def extract_rules_from_kb_document(
    db: Session,
    *,
    doc_id: str,
    rule_set_id: str,
    max_rules: int = 15,
) -> Dict[str, object]:
    """
    Extracts structured DRAFT ComplianceRules from a KBDocument's chunks and inserts them
    into the target RuleSet with source_chunk_ids linked for full legal traceability.
    """
    doc = db.get(KBDocument, doc_id)
    if not doc:
        raise ValueError("制度文档不存在")
    rule_set = db.get(RuleSet, rule_set_id)
    if not rule_set:
        raise ValueError("目标规则集不存在")

    chunks = (
        db.query(KBChunk)
        .filter(KBChunk.kb_document_id == doc_id)
        .order_by(KBChunk.chunk_index.asc())
        .all()
    )
    if not chunks:
        raise ValueError("该制度文档暂无切片内容")

    cfg = load_llm_config(db)
    use_live = bool(cfg.api_key)
    candidates: List[dict] = []

    if use_live:
        # Batch 4 chunks per LLM prompt, run concurrently
        chunk_tuples = [(c.chunk_index, c.id, c.section_title, c.content) for c in chunks]
        batches = [chunk_tuples[i : i + 4] for i in range(0, len(chunk_tuples), 4)]
        # Limit to first 8 batches (32 chunks) to keep extraction snappy
        batches = batches[:8]
        workers = min(cfg.max_concurrency, max(1, len(batches)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(
                    _extract_batch_live_llm,
                    cfg,
                    doc.title,
                    rule_set.name,
                    rule_set.party_stance,
                    b,
                )
                for b in batches
            ]
            for fut in as_completed(futs):
                try:
                    candidates.extend(fut.result())
                except Exception:
                    continue
        if not candidates:
            # Fallback cleanly to local extractor if live LLM returned nothing
            candidates = _local_extract_rules_from_chunks(chunks, max_rules=max_rules)
            use_live = False
    else:
        candidates = _local_extract_rules_from_chunks(chunks, max_rules=max_rules)

    # Deduplicate against existing rules in target rule set & generate unique rule_codes
    existing_rules = db.query(ComplianceRule).filter(ComplianceRule.rule_set_id == rule_set_id).all()
    existing_titles = {r.title.strip() for r in existing_rules}
    existing_codes = {r.rule_code.strip() for r in existing_rules}

    prefix = _PREFIX_BY_DOC_TYPE.get(rule_set.doc_type, "AI")
    next_num = len(existing_rules) + 1

    created_rules: List[dict] = []
    for cand in candidates:
        if len(created_rules) >= max_rules:
            break
        title = cand["title"].strip()
        if not title or title in existing_titles:
            continue
        existing_titles.add(title)

        while f"{prefix}-AI{next_num:02d}" in existing_codes:
            next_num += 1
        code = f"{prefix}-AI{next_num:02d}"
        existing_codes.add(code)
        next_num += 1

        src_id = cand.get("source_chunk_id")
        rule = ComplianceRule(
            rule_set_id=rule_set_id,
            rule_code=code,
            title=title,
            category=cand["category"],
            check_type=cand["check_type"],
            default_severity=cand["default_severity"],
            standard_desc=cand["standard_desc"],
            redline_desc=cand["redline_desc"],
            keywords_json=json.dumps(cand.get("keywords", []), ensure_ascii=False),
            threshold_config_json="{}",
            source_chunk_ids_json=json.dumps([src_id] if src_id else []),
            status="DRAFT",
        )
        db.add(rule)
        db.flush()
        created_rules.append(
            {
                "id": rule.id,
                "rule_code": rule.rule_code,
                "title": rule.title,
                "check_type": rule.check_type,
                "default_severity": rule.default_severity,
                "status": rule.status,
            }
        )

    db.commit()
    return {
        "extracted_count": len(created_rules),
        "mode": "LIVE_LLM" if use_live else "LOCAL_EXTRACTOR",
        "rule_set_id": rule_set_id,
        "rule_set_name": rule_set.name,
        "rules": created_rules,
    }
