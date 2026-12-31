from dataclasses import dataclass, asdict
from difflib import SequenceMatcher
from typing import Iterable, List, Optional, Set, Tuple
import re


@dataclass
class ConfidenceBreakdown:
    grounding_score: float
    grounding_label: str
    rule_clarity_score: float
    rule_clarity_label: str
    consistency_score: float
    consistency_label: str
    llm_rubric_score: float
    llm_rubric_label: str
    hallucination_breaker_triggered: bool
    summary_tags: List[str]


_RULE_CLARITY_BASE = {
    "THRESHOLD_CHECK": (0.95, "硬性阈值规则"),
    "MANDATORY_PRESENCE": (0.90, "必备条款存在性规则"),
    "SEMANTIC_RISK": (0.74, "主观语义评估条款"),
}

_RUBRIC_MAP = {
    "EXACT_TEXT_MATCH": (0.96, "明文条款直接匹配"),
    "SINGLE_STEP_LOGIC": (0.86, "单步逻辑清晰推导"),
    "CROSS_SECTION_CONTEXT": (0.72, "依赖跨段落上下文"),
    "AMBIGUOUS_PHRASING": (0.52, "表述存在歧义空间"),
}

_PUNCT_SPACE_RE = re.compile(r"[\s，。；：、,.!！?？“”\"'‘’（）()【】\[\]《》<>—\-_]+")


def _normalize(text: str) -> str:
    return _PUNCT_SPACE_RE.sub("", (text or "")).strip().lower()


def verify_quote_grounding(
    quoted_text: str,
    candidate_blocks: List[Tuple[str, str]],  # List of (block_id, text)
    status: str,
    preferred_block_ids: Optional[Iterable[str]] = None,
) -> Tuple[float, str, Optional[str], bool]:
    """
    Anti-Hallucination Grounding Check:
    Verifies whether the LLM's quoted_text actually exists in the document blocks and
    returns the most accurate anchored block_id.
    Returns (grounding_score, label, matched_block_id, breaker_triggered).
    """
    if status == "MISSING":
        return 0.92, "全文检索确认必备条款缺失", None, False

    q_norm = _normalize(quoted_text)
    if not q_norm or len(q_norm) < 4:
        return 0.30, "未提供有效原文摘录（触发防幻觉熔断）", None, True

    preferred: Set[str] = set(preferred_block_ids or [])

    normalized_blocks: List[Tuple[str, str]] = []
    for block_id, block_text in candidate_blocks:
        b_norm = _normalize(block_text)
        if b_norm:
            normalized_blocks.append((block_id, b_norm))

    # Pass 1: Exact substring match (quote appears verbatim inside block).
    # Prefer retrieved top_blocks first, then the most concise/specific block containing the quote.
    exact_hits: List[Tuple[int, int, str]] = []
    for block_id, b_norm in normalized_blocks:
        if q_norm in b_norm:
            exact_hits.append((0 if block_id in preferred else 1, len(b_norm), block_id))
    if exact_hits:
        exact_hits.sort(key=lambda x: (x[0], x[1]))
        return 0.98, "原文已精准锚定", exact_hits[0][2], False

    # Pass 2: Block is a substantial substring of quote (e.g., quote spans adjacent text).
    # Guard against tiny noisy blocks like "甲方" stealing the anchor!
    reverse_hits: List[Tuple[int, float, str]] = []
    for block_id, b_norm in normalized_blocks:
        if len(b_norm) >= 12 and b_norm in q_norm:
            coverage = len(b_norm) / max(len(q_norm), 1)
            if coverage >= 0.45:
                reverse_hits.append((0 if block_id in preferred else 1, -coverage, block_id))
    if reverse_hits:
        reverse_hits.sort(key=lambda x: (x[0], x[1]))
        return 0.94, "原文已精准锚定", reverse_hits[0][2], False

    # Pass 3: Sliding-window fuzzy match across full block text (handles OCR / minor rewording)
    best_ratio = 0.0
    best_is_preferred = False
    best_block_id: Optional[str] = None
    q_sample = q_norm[:220]

    for block_id, b_norm in normalized_blocks:
        if len(b_norm) < 6:
            continue
        ratio = SequenceMatcher(None, q_sample, b_norm[: max(len(q_sample) * 2, 400)]).ratio()
        if len(b_norm) > len(q_sample):
            win = len(q_sample)
            step = max(1, win // 3)
            limit = min(len(b_norm) - win + 1, 2400)
            for start in range(0, limit, step):
                sub_ratio = SequenceMatcher(None, q_sample, b_norm[start : start + win]).ratio()
                if sub_ratio > ratio:
                    ratio = sub_ratio
        is_pref = block_id in preferred
        # Slight tie-break bonus for blocks actually retrieved for this rule
        effective_ratio = ratio + (0.03 if is_pref else 0.0)
        best_effective = best_ratio + (0.03 if best_is_preferred else 0.0)
        if effective_ratio > best_effective:
            best_ratio = ratio
            best_is_preferred = is_pref
            best_block_id = block_id

    if best_ratio >= 0.82:
        return 0.92, "原文高相似度锚定", best_block_id, False
    if best_ratio >= 0.62:
        return 0.72, "原文部分锚定（建议核对上下文）", best_block_id, False

    # Grounding failed: do NOT attach a random unrelated paragraph!
    return 0.25, "原文定位未命中（触发防幻觉熔断）", None, True


def compute_confidence(
    *,
    status: str,
    check_type: str,
    quoted_text: str,
    candidate_blocks: List[Tuple[str, str]],
    verifier_verdict: str,  # AGREED | PARTIAL | OVERTURNED | SKIPPED
    llm_rubric: str,  # EXACT_TEXT_MATCH | SINGLE_STEP_LOGIC | CROSS_SECTION_CONTEXT | AMBIGUOUS_PHRASING
    preferred_block_ids: Optional[Iterable[str]] = None,
) -> Tuple[float, str, str, Optional[str], dict]:
    """
    Computes multi-dimensional explainable confidence:
        C_final = 0.35 * S_grounding + 0.20 * S_rule_clarity + 0.30 * S_consistency + 0.15 * S_llm_rubric
    Returns (final_score, confidence_level, adjusted_status, matched_block_id, breakdown_dict).
    """
    s_grounding, grounding_label, matched_block_id, breaker = verify_quote_grounding(
        quoted_text,
        candidate_blocks,
        status,
        preferred_block_ids=preferred_block_ids,
    )

    s_clarity, clarity_label = _RULE_CLARITY_BASE.get(
        check_type, (0.78, "综合合规规则")
    )

    if verifier_verdict == "AGREED":
        s_consistency, cons_label = 0.95, "二次复核一致"
    elif verifier_verdict == "PARTIAL":
        s_consistency, cons_label = 0.65, "二次复核附条件保留"
    elif verifier_verdict == "OVERTURNED":
        s_consistency, cons_label = 0.30, "二次复核存在分歧"
    elif status == "COMPLIANT":
        # Routine COMPLIANT item where Verifier was skipped to save latency/cost
        s_consistency, cons_label = 0.86, "常规合规项已通过规则核验"
    else:
        # Fast-path or medium/low non-blocking finding where heavyweight Verifier was skipped for speed
        s_consistency, cons_label = 0.80, "单轮并发极速核查"

    s_rubric, rubric_label = _RUBRIC_MAP.get(
        llm_rubric, (0.80, "标准语义推理")
    )

    final_score = (
        0.35 * s_grounding
        + 0.20 * s_clarity
        + 0.30 * s_consistency
        + 0.15 * s_rubric
    )

    adjusted_status = status

    # Anti-Hallucination Circuit Breaker
    if breaker:
        final_score = min(final_score, 0.45)
        adjusted_status = "UNCERTAIN"

    # Verifier disagreement forces UNCERTAIN review
    if verifier_verdict == "OVERTURNED":
        final_score = min(final_score, 0.58)
        adjusted_status = "UNCERTAIN"

    final_score = round(max(0.05, min(0.99, final_score)), 4)

    if final_score >= 0.85:
        level = "HIGH"
    elif final_score >= 0.65:
        level = "MEDIUM"
    else:
        level = "LOW"

    tags = [clarity_label, grounding_label, cons_label]
    breakdown = ConfidenceBreakdown(
        grounding_score=round(s_grounding, 2),
        grounding_label=grounding_label,
        rule_clarity_score=round(s_clarity, 2),
        rule_clarity_label=clarity_label,
        consistency_score=round(s_consistency, 2),
        consistency_label=cons_label,
        llm_rubric_score=round(s_rubric, 2),
        llm_rubric_label=rubric_label,
        hallucination_breaker_triggered=breaker,
        summary_tags=tags,
    )
    return final_score, level, adjusted_status, matched_block_id, asdict(breakdown)
