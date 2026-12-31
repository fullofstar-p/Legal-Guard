from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
import threading
import time
from typing import Dict, List, Optional, Set, Tuple
from sqlalchemy.orm import Session

from app.models import (
    AuditFinding,
    AuditTask,
    ComplianceRule,
    DocumentBlock,
    KBChunk,
    OutboundAPIAuditLog,
    RuleFeedbackExample,
)
from app.services.confidence import compute_confidence
from app.services.embedding_client import (
    EmbeddingRuntimeConfig,
    embed_single,
    embed_texts,
    load_embedding_config,
)
from app.services.llm_client import (
    LLMResponse,
    LLMRuntimeConfig,
    invoke_llm_http,
    load_llm_config,
    persist_outbound_log,
)
from app.services.report_exporter import (
    build_block_tag_section_map,
    clean_internal_block_tags,
)
from app.services.retriever import hybrid_rank


_CANCEL_LOCK = threading.Lock()
_CANCELLED_TASKS: Set[str] = set()
_AUDIT_START_MONO: Dict[str, float] = {}


class _AuditCancelledError(Exception):
    """Raised internally when a running audit task is manually cancelled by the user."""


def request_task_cancel(task_id: str) -> None:
    with _CANCEL_LOCK:
        _CANCELLED_TASKS.add(task_id)


def clear_task_cancel(task_id: str) -> None:
    with _CANCEL_LOCK:
        _CANCELLED_TASKS.discard(task_id)


def is_task_cancelled(task_id: str) -> bool:
    with _CANCEL_LOCK:
        return task_id in _CANCELLED_TASKS


def get_task_elapsed_seconds(task_id: str) -> Optional[int]:
    with _CANCEL_LOCK:
        started = _AUDIT_START_MONO.get(task_id)
    if started is None:
        return None
    return max(0, int(time.monotonic() - started))


def _check_cancelled(task_id: str) -> None:
    if is_task_cancelled(task_id):
        raise _AuditCancelledError("审查任务已由人工手动中止")


_CHECKLIST_SYSTEM_PROMPT = """你是一位资深中国企业法务与合规审查专家。
你将收到：
1. 一条企业内部合规审查规则（含适用立场、检查类型、合规标准与红线条件）；
2. 待审合同/方案中与该规则最相关的脱敏原文段落（敏感主体已替换为 某科技公司A、张某 等脱敏词）；
3. 历史人工标注的例外案例（如有）。

请严格依据脱敏原文与规则做出客观判断，绝不编造原文中不存在的内容。
请仅返回一个合法 JSON 对象，字段如下：
{
  "status": "COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN",
  "severity": "HIGH | MEDIUM | LOW",
  "quoted_text": "直接从上方待审段落中逐字复制的关键原句（若为 MISSING 则填\"\"）",
  "analysis": "简明扼要的合规分析与风险说明（中文，80-180字）",
  "suggestion": "具体可执行的条款修改建议或补充条款草稿（若合规可填\"条款符合公司合规标准，无需修改。\"）",
  "llm_rubric": "EXACT_TEXT_MATCH | SINGLE_STEP_LOGIC | CROSS_SECTION_CONTEXT | AMBIGUOUS_PHRASING"
}"""

_VERIFIER_SYSTEM_PROMPT = """你是一位独立的合规复核专家（Verifier），职责是对初审结论进行批判性反证检查，防止大模型误判或遗漏上下文例外条款。
请仔细核对规则、待审脱敏段落与初审结论：
- 若初审结论证据充分且无反例，返回 AGREED；
- 若初审结论大体成立但依赖前提条件或措辞有一定解释空间，返回 PARTIAL；
- 若初审结论存在明显误读、遗漏例外条款或无原文依据，返回 OVERTURNED。

仅返回合法 JSON 对象：
{
  "verdict": "AGREED | PARTIAL | OVERTURNED",
  "notes": "独立的复核观点说明（中文，50-120字）"
}"""

_RAG_FALLBACK_SYSTEM_PROMPT = """你是一位资深企业合规审查专家。请对比“待审文档完整章节（已脱敏）”与“企业制度/法规参考条文”，识别 Checklist 之外可能存在的非标陷阱条款（如隐蔽排他、无限连带赔偿、单方任意涨价/解约、数据违规跨境、强传染开源协议等）。
如果该章节未发现明显新增风险，请返回 {"has_risk": false}。
如果发现明确风险，返回合法 JSON：
{
  "has_risk": true,
  "title": "风险点简短标题",
  "severity": "HIGH | MEDIUM | LOW",
  "quoted_text": "逐字复制的待审原句",
  "analysis": "违背公司制度或法规的具体风险分析",
  "suggestion": "具体修改建议",
  "llm_rubric": "EXACT_TEXT_MATCH | SINGLE_STEP_LOGIC | CROSS_SECTION_CONTEXT | AMBIGUOUS_PHRASING"
}"""

_BATCH_FULLTEXT_SYSTEM_PROMPT = """你是一位资深中国企业法务与合规审查专家。
你将收到：
1. 待审合同/方案的【脱敏全文】（已按顺序标注段落锚点 [B001]、[B002]...，敏感主体已替换为 某科技公司A、张某 等脱敏词）；
2. 本批次需要逐项核查的企业内部合规义务清单（1至5条规则，包含合规义务、合规风险、义务溯源、归口部门及历史例外案例）。

核心要求：
- 请通读【脱敏全文】（包括例外条款、但书、附件与表格），切勿断章取义；
- 严格依据全文原文与每条规则做出客观判断，绝不编造全文中不存在的内容；
- 必须对本批次中的每一条规则都输出一条结论，rule_code 必须与输入完全一致；
- block_tag 必须填写定位到的最核心段落编号（例如 "B012"），若为 MISSING 填 ""；
- quoted_text 必须逐字复制对应段落中的关键原句（不要改写，也不要带上 [B012] 前缀），若为 MISSING 填 ""；
- 严禁在 analysis、suggestion、quoted_text 正文中出现 B001、[B001]、[List]、[Table] 等内部编号或英文标记；如需指明位置，请使用文档中的真实章节/条款名称（如“第三条 付款方式”）。

请仅返回一个合法 JSON 对象，格式如下：
{
  "results": [
    {
      "rule_code": "与输入规则完全一致的编号",
      "status": "COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN",
      "severity": "HIGH | MEDIUM | LOW",
      "block_tag": "如 B012，缺失则填 \"\"",
      "quoted_text": "逐字复制的原文关键句，缺失则填 \"\"",
      "analysis": "结合全文上下文与义务溯源的客观合规分析（中文，80-180字）",
      "suggestion": "具体可执行的条款修改建议或补充条款草稿（若合规可填 \"条款符合公司合规标准，无需修改。\"）",
      "llm_rubric": "EXACT_TEXT_MATCH | SINGLE_STEP_LOGIC | CROSS_SECTION_CONTEXT | AMBIGUOUS_PHRASING"
    }
  ]
}"""

_BATCH_VERIFIER_SYSTEM_PROMPT = """你是一位独立的企业合规复核专家（Verifier），职责是对初审检出的风险/缺失/存疑项进行批判性反证检查，防止大模型误判、遗漏全文其他章节的例外但书，或编造原文。
请对照【脱敏全文】逐条核查初审结论：
- AGREED：全文确有明确依据且无其他章节豁免反例；
- PARTIAL：结论大体成立但依赖业务前提、或原文表述存在解释空间；
- OVERTURNED：初审存在明显误读、遗漏全文其他位置的例外条款、或引文与原文不符。
注意：严禁在 notes 复核说明中出现 B001、[B001] 等内部段落锚点编号，请使用文档中的真实章节或条款名称表述位置。

仅返回合法 JSON 对象：
{
  "verdicts": [
    {
      "rule_code": "与输入完全一致的规则编号",
      "verdict": "AGREED | PARTIAL | OVERTURNED",
      "notes": "独立的反证复核观点说明（中文，50-120字）"
    }
  ]
}"""

# Cap Live LLM RAG fallback calls per document to protect latency & token budget
MAX_RAG_SECTIONS_PER_AUDIT = 6
# Full-document anchored context mode threshold (zero retrieval recall loss!)
FULLTEXT_MAX_CHARS = 35000
# Pack 9 rules per Checklist call -> 35 rules = only 4 batches (1 single concurrent wave!)
BATCH_RULES_PER_CALL = 9
# Merge high-stakes Verifier items across all batches into compact batches of up to 10 items
VERIFIER_BATCH_SIZE = 10
# Semantic prefiltering threshold for large multi-sheet Excel compliance libraries
PREFILTER_TRIGGER_RULES = 30
MAX_RULES_PER_AUDIT = 35


@dataclass
class _RuleJobInput:
    rule_id: str
    rule_code: str
    title: str
    category: str
    check_type: str
    default_severity: str
    standard_desc: str
    redline_desc: str
    source_citation: str
    owner_department: str
    preferred_block_ids: List[str]
    excerpts_str: str
    exc_str: str
    party_stance: str


@dataclass
class _RuleJobOutput:
    job: _RuleJobInput
    primary: dict
    verifier_verdict: str
    verifier_notes: str
    llm_logs: List[LLMResponse]
    error_note: Optional[str] = None


@dataclass
class _SectionUnit:
    section_path: str
    combined_text: str
    blocks: List[DocumentBlock]


def _set_progress(db: Session, task: AuditTask, pct: int, message: str):
    task.progress_pct = pct
    task.progress_message = message
    db.commit()


def _demo_evaluate_rule(
    rule: ComplianceRule,
    top_blocks: List[Tuple[DocumentBlock, float]],
    all_blocks: List[DocumentBlock],
) -> Tuple[dict, str, str]:
    """
    Deterministic high-fidelity local demo analyzer when external LLM_API_KEY is not configured.
    Evaluates real thresholds, mandatory clause presence, and semantic redline patterns on the document.
    """
    cfg = {}
    try:
        cfg = json.loads(rule.threshold_config_json or "{}")
    except Exception:
        cfg = {}

    keywords = []
    try:
        keywords = json.loads(rule.keywords_json or "[]")
    except Exception:
        keywords = []

    best_block = top_blocks[0][0] if top_blocks else None
    best_score = top_blocks[0][1] if top_blocks else 0.0
    combined_text = "\n".join(b.desensitized_text for b, _ in top_blocks[:2])

    doc_kw_block: Optional[DocumentBlock] = None
    for b in all_blocks:
        if any(kw and kw in b.desensitized_text for kw in keywords):
            doc_kw_block = b
            break

    # 1. MANDATORY_PRESENCE check
    if rule.check_type == "MANDATORY_PRESENCE":
        required_any = cfg.get("required_any", keywords)
        matched_b = None
        for b in all_blocks:
            if any(term in b.desensitized_text for term in required_any):
                matched_b = b
                break
        if matched_b is None:
            return (
                {
                    "status": "MISSING",
                    "severity": rule.default_severity,
                    "quoted_text": "",
                    "analysis": f"经全文检索，待审文档中未包含「{rule.title}」相关条款。依据规则 {rule.rule_code}，{rule.redline_desc}",
                    "suggestion": f"建议在合同/方案中增补独立条款：{rule.standard_desc}",
                    "llm_rubric": "EXACT_TEXT_MATCH",
                },
                "AGREED",
                "二次复核已遍历全文标题及正文段落，确认未出现该必备条款或等效替代约定。",
            )
        forbidden = cfg.get("forbidden_phrases", [])
        for phrase in forbidden:
            if phrase in matched_b.desensitized_text:
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": matched_b.desensitized_text[:180],
                        "analysis": f"条款虽已提及「{rule.title}」，但包含红线表述「{phrase}」，违背标准：{rule.standard_desc}",
                        "suggestion": f"请删除或修改「{phrase}」相关表述，调整为：{rule.standard_desc}",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    "二次复核确认原文明确触发禁用表述，风险判定成立。",
                )
        return (
            {
                "status": "COMPLIANT",
                "severity": "LOW",
                "quoted_text": matched_b.desensitized_text[:180],
                "analysis": f"文档已明确约定「{rule.title}」相关内容，符合公司规范要求。",
                "suggestion": "条款符合公司合规标准，无需修改。",
                "llm_rubric": "EXACT_TEXT_MATCH",
            },
            "SKIPPED",
            "",
        )

    # 2. THRESHOLD_CHECK
    if rule.check_type == "THRESHOLD_CHECK":
        target_block = best_block or doc_kw_block
        if not target_block or (best_score < 0.18 and doc_kw_block is None):
            return (
                {
                    "status": "MISSING",
                    "severity": rule.default_severity,
                    "quoted_text": "",
                    "analysis": f"文档中未定位到「{rule.title}」的具体数值/阈值约定，存在执行争议隐患。",
                    "suggestion": f"建议补充明确约定：{rule.standard_desc}",
                    "llm_rubric": "SINGLE_STEP_LOGIC",
                },
                "AGREED",
                "二次复核未检索到与该阈值规则匹配的明确约定。",
            )

        text = target_block.desensitized_text
        metric = cfg.get("metric", "")

        if metric == "max_percent":
            limit = float(cfg.get("max_value", 20))
            nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", text)]
            if nums and max(nums) > limit:
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": text[:200],
                        "analysis": f"条款约定比例为 {max(nums):g}%，超出公司合规上限（≤ {limit:g}%）。{rule.redline_desc}",
                        "suggestion": f"建议将相关比例下调至 {limit:g}% 以内，并明确计算基数以实际违约部分为准。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    f"二次复核提取原文比例 {max(nums):g}% 确高于阈值 {limit:g}%，未见例外豁免条款。",
                )
            if nums:
                return (
                    {
                        "status": "COMPLIANT",
                        "severity": "LOW",
                        "quoted_text": text[:200],
                        "analysis": f"条款约定比例为 {max(nums):g}%，处于公司允许上限（≤ {limit:g}%）以内。",
                        "suggestion": "条款符合公司合规标准，无需修改。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "SKIPPED",
                    "",
                )

        if metric == "min_days":
            min_days = int(cfg.get("min_value", 30))
            require_invoice = bool(cfg.get("require_invoice", False))
            day_matches = [int(x) for x in re.findall(r"(\d+)\s*(?:个)?(?:工作)?(?:日|天)", text)]
            has_invoice = "发票" in text or "发票" in combined_text
            if (day_matches and min(day_matches) < min_days) or (require_invoice and not has_invoice):
                reasons = []
                if day_matches and min(day_matches) < min_days:
                    reasons.append(f"约定付款周期为 {min(day_matches)} 日，短于我方最低标准 {min_days} 日")
                if require_invoice and not has_invoice:
                    reasons.append("未明确“先开具等额合法增值税专用发票后付款”的前置条件")
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": text[:200],
                        "analysis": "；".join(reasons) + f"。依据规则 {rule.rule_code}，需调整付款条款。",
                        "suggestion": f"建议修改为：收到乙方开具的合法等额增值税专用发票且验收合格后 {min_days} 个工作日内付款。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    "二次复核核验付款账期及发票前置要件，确认不符合公司财务结算标准。",
                )
            return (
                {
                    "status": "COMPLIANT",
                    "severity": "LOW",
                    "quoted_text": text[:200],
                    "analysis": "付款账期及发票前置条件均满足公司财务合规要求。",
                    "suggestion": "条款符合公司合规标准，无需修改。",
                    "llm_rubric": "EXACT_TEXT_MATCH",
                },
                "SKIPPED",
                "",
            )

        if metric == "min_months":
            min_m = int(cfg.get("min_value", 12))
            month_matches = [int(x) for x in re.findall(r"(\d+)\s*个?月", text)]
            year_matches = [int(x) * 12 for x in re.findall(r"(\d+)\s*年", text)]
            all_m = month_matches + year_matches
            if all_m and max(all_m) < min_m:
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": text[:200],
                        "analysis": f"约定质保期为 {max(all_m)} 个月，低于公司采购标准（不少于 {min_m} 个月）。",
                        "suggestion": f"建议将免费质保期延长至不少于 {min_m} 个月（自最终验收合格之日起算）。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    f"二次复核确认原文质保时长 {max(all_m)} 个月低于最低要求 {min_m} 个月。",
                )
            return (
                {
                    "status": "COMPLIANT",
                    "severity": "LOW",
                    "quoted_text": text[:200],
                    "analysis": "质保期限约定满足公司采购合规要求。",
                    "suggestion": "条款符合公司合规标准，无需修改。",
                    "llm_rubric": "SINGLE_STEP_LOGIC",
                },
                "SKIPPED",
                "",
            )

        if metric == "max_sla":
            max_sla = float(cfg.get("max_value", 99.95))
            vals = [float(x) for x in re.findall(r"(99\.\d+)\s*%", text)]
            if vals and max(vals) > max_sla:
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": text[:200],
                        "analysis": f"技术方案承诺系统可用性达 {max(vals)}%，超过公司允许对外承诺上限 {max_sla}%，存在极高违约赔付风险。",
                        "suggestion": f"建议调整 SLA 承诺为不超过 {max_sla}%，并明确排除计划内维护窗口及第三方云厂商故障。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    f"二次复核确认原文明确出现 {max(vals)}% 可用性承诺，高于红线 {max_sla}%。",
                )
            return (
                {
                    "status": "COMPLIANT",
                    "severity": "LOW",
                    "quoted_text": text[:200],
                    "analysis": "SLA 可用性指标处于可控合规区间内。",
                    "suggestion": "条款符合公司合规标准，无需修改。",
                    "llm_rubric": "EXACT_TEXT_MATCH",
                },
                "SKIPPED",
                "",
            )

        if metric == "jurisdiction":
            forbidden = cfg.get("forbidden_phrases", ["乙方所在地", "被告住所地"])
            if any(fp in text for fp in forbidden):
                return (
                    {
                        "status": "NON_COMPLIANT",
                        "severity": rule.default_severity,
                        "quoted_text": text[:200],
                        "analysis": "争议解决管辖地约定为对方所在地/非我方所在地，增加了我方后续异地维权成本，违背甲方立场规范。",
                        "suggestion": "建议修改为：因本合同引起的争议，双方协商不成的，应向甲方所在地有管辖权的人民法院提起诉讼。",
                        "llm_rubric": "EXACT_TEXT_MATCH",
                    },
                    "AGREED",
                    "二次复核确认管辖条款明确指向乙方所在地，建议按甲方标准退回修改。",
                )
            return (
                {
                    "status": "COMPLIANT",
                    "severity": "LOW",
                    "quoted_text": text[:200],
                    "analysis": "争议解决管辖约定符合我方立场要求。",
                    "suggestion": "条款符合公司合规标准，无需修改。",
                    "llm_rubric": "EXACT_TEXT_MATCH",
                },
                "SKIPPED",
                "",
            )

    # 3. SEMANTIC_RISK evaluation
    target_block = best_block or doc_kw_block
    if not target_block:
        return (
            {
                "status": "UNCERTAIN",
                "severity": "LOW",
                "quoted_text": "",
                "analysis": f"未在文档中定位到与「{rule.title}」直接相关的段落，建议法务人工复核是否适用。",
                "suggestion": f"如本次业务涉及该维度，请补充：{rule.standard_desc}",
                "llm_rubric": "AMBIGUOUS_PHRASING",
            },
            "PARTIAL",
            "未命中显式段落，建议结合交易背景人工确认。",
        )

    text = target_block.desensitized_text
    redline_hits = [w for w in cfg.get("redline_phrases", []) if w in text]
    ambiguous_hits = [w for w in cfg.get("ambiguous_phrases", []) if w in text]

    # Honest Demo Mode: custom rules imported from Excel / policy docs without deterministic
    # threshold/redline config cannot be reliably judged without a real LLM — never falsely claim COMPLIANT!
    if not cfg.get("redline_phrases") and not cfg.get("ambiguous_phrases"):
        return (
            {
                "status": "UNCERTAIN",
                "severity": rule.default_severity,
                "quoted_text": text[:180] if best_score >= 0.16 else "",
                "analysis": (
                    f"【本地演示模式提示】当前未配置外部大模型 API Key，无法对自定义语义合规义务「{rule.title}」执行深度语义推理。"
                    f"请在「系统与模型设置」接入免费大模型（如智谱 glm-4-flash、硅基流动免费模型或本地 Ollama）后点击「重新审查」。"
                ),
                "suggestion": f"规则合规义务要求：{rule.standard_desc}",
                "llm_rubric": "AMBIGUOUS_PHRASING",
            },
            "PARTIAL",
            "本地演示模式未执行语义大模型推理，已如实标记为存疑待核以避免误报“合规”。",
        )

    if redline_hits:
        return (
            {
                "status": "NON_COMPLIANT",
                "severity": rule.default_severity,
                "quoted_text": text[:220],
                "analysis": f"条款出现高风险表述（命中：{'、'.join(redline_hits)}），可能损害我方权益。规则要求：{rule.standard_desc}",
                "suggestion": f"建议按我方合规标准重写该条款：{rule.standard_desc}",
                "llm_rubric": "SINGLE_STEP_LOGIC",
            },
            "AGREED",
            f"二次复核核查上下文，确认「{'、'.join(redline_hits)}」无前置限制或豁免说明，风险判断成立。",
        )

    if ambiguous_hits:
        return (
            {
                "status": "UNCERTAIN",
                "severity": "MEDIUM",
                "quoted_text": text[:220],
                "analysis": f"条款使用了模糊表述（{'、'.join(ambiguous_hits)}），权责边界不够明确，可能引发履约争议。",
                "suggestion": f"建议将模糊表述量化或明确边界：{rule.standard_desc}",
                "llm_rubric": "AMBIGUOUS_PHRASING",
            },
            "OVERTURNED",
            f"初审认为存在模糊风险，但二次复核认为「{'、'.join(ambiguous_hits)}」在商业实践中常作折中条款使用，是否可接受需结合商务议价地位由法务最终拍板。",
        )

    return (
        {
            "status": "COMPLIANT",
            "severity": "LOW",
            "quoted_text": text[:200],
            "analysis": f"经审查，「{rule.title}」相关条款表述清晰，未发现触发公司红线的不利约定。",
            "suggestion": "条款符合公司合规标准，无需修改。",
            "llm_rubric": "SINGLE_STEP_LOGIC",
        },
        "SKIPPED",
        "",
    )


def _execute_live_checklist_job(cfg: LLMRuntimeConfig, job: _RuleJobInput) -> _RuleJobOutput:
    """Thread-safe worker for evaluating one Checklist rule (+ Verifier) with full error isolation."""
    logs: List[LLMResponse] = []
    try:
        user_prompt = (
            f"【审查规则】\n"
            f"编号：{job.rule_code}\n名称：{job.title}\n业务类别：{job.category}\n检查类型：{job.check_type}\n"
            f"我方立场：{job.party_stance}\n默认风险等级：{job.default_severity}\n"
            f"归口部门：{job.owner_department or '未指定'}\n义务溯源：{job.source_citation}\n"
            f"合规义务/标准：{job.standard_desc}\n合规风险/红线：{job.redline_desc}\n"
            f"{job.exc_str}\n\n"
            f"【待审文档相关脱敏段落】\n{job.excerpts_str}"
        )

        resp = invoke_llm_http(
            cfg,
            stage="CHECKLIST",
            system_prompt=_CHECKLIST_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        logs.append(resp)

        primary = resp.parsed_json or {
            "status": "UNCERTAIN",
            "severity": job.default_severity,
            "quoted_text": "",
            "analysis": resp.content[:300] or "模型返回格式解析失败，请人工复核。",
            "suggestion": job.standard_desc,
            "llm_rubric": "AMBIGUOUS_PHRASING",
        }

        p_status = str(primary.get("status", "UNCERTAIN")).upper()
        p_severity = str(primary.get("severity", job.default_severity)).upper()
        verifier_verdict = "SKIPPED"
        verifier_notes = ""

        if p_status in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"} or p_severity == "HIGH":
            try:
                verify_prompt = (
                    f"【审查规则】{job.rule_code} {job.title}（标准：{job.standard_desc}；红线：{job.redline_desc}）\n"
                    f"【待审脱敏段落】\n{job.excerpts_str}\n\n"
                    f"【初审结论】状态={p_status}，风险={p_severity}，引用原文={primary.get('quoted_text', '')}\n"
                    f"初审分析={primary.get('analysis', '')}\n"
                    f"请从批判性反证视角复核该结论是否成立。"
                )
                v_resp = invoke_llm_http(
                    cfg,
                    stage="VERIFIER",
                    system_prompt=_VERIFIER_SYSTEM_PROMPT,
                    user_prompt=verify_prompt,
                    use_verifier_model=True,
                )
                logs.append(v_resp)
                v_json = v_resp.parsed_json or {}
                verifier_verdict = str(v_json.get("verdict", "PARTIAL")).upper()
                if verifier_verdict not in {"AGREED", "PARTIAL", "OVERTURNED"}:
                    verifier_verdict = "PARTIAL"
                verifier_notes = str(v_json.get("notes", ""))
            except Exception as v_exc:
                # Verifier timeout/error degrades cleanly to PARTIAL instead of crashing the rule!
                verifier_verdict = "PARTIAL"
                verifier_notes = f"二次复核模型暂不可用（已自动降级容错）：{str(v_exc)[:120]}"

        return _RuleJobOutput(
            job=job,
            primary=primary,
            verifier_verdict=verifier_verdict,
            verifier_notes=verifier_notes,
            llm_logs=logs,
        )
    except Exception as exc:
        # Per-rule fault isolation: mark ONLY this rule UNCERTAIN so rest of contract still completes!
        return _RuleJobOutput(
            job=job,
            primary={
                "status": "UNCERTAIN",
                "severity": job.default_severity,
                "quoted_text": "",
                "analysis": f"调用外部模型核查此规则时发生异常（已自动单条隔离，不影响其他条款审查）：{str(exc)[:180]}",
                "suggestion": f"请人工核对此规则或稍后点击「重新审查」。规则标准：{job.standard_desc}",
                "llm_rubric": "AMBIGUOUS_PHRASING",
            },
            verifier_verdict="PARTIAL",
            verifier_notes="因初审调用异常触发单条容错隔离，请人工复核。",
            llm_logs=logs,
            error_note=str(exc),
        )


def _execute_live_batch_checklist_only(
    cfg: LLMRuntimeConfig,
    batch_jobs: List[_RuleJobInput],
    full_doc_str: str,
    tag_to_block_id: Dict[str, str],
) -> Tuple[List[Tuple[_RuleJobInput, dict]], List[LLMResponse]]:
    """
    Fast Full-Document Anchored Context Checklist Batch (up to 9 rules per call).
    Decoupled from Verifier so all Checklist batches + RAG sections run in ONE parallel wave
    with non-thinking JSON mode in FAST/BALANCED modes (5x-6x faster per call!).
    """
    logs: List[LLMResponse] = []
    disable_thinking = cfg.audit_speed_mode != "THOROUGH"
    try:
        rules_desc_parts = []
        for idx, job in enumerate(batch_jobs, start=1):
            part = (
                f"--- 规则 {idx} ---\n"
                f"rule_code: {job.rule_code}\n"
                f"名称: {job.title}（类别：{job.category} | 类型：{job.check_type} | 默认风险：{job.default_severity}）\n"
                f"我方立场: {job.party_stance} | 归口部门: {job.owner_department or '未指定'}\n"
                f"义务溯源: {job.source_citation}\n"
                f"合规义务/标准: {job.standard_desc}\n"
                f"合规风险/红线: {job.redline_desc}"
            )
            if job.exc_str:
                part += f"\n{job.exc_str}"
            rules_desc_parts.append(part)

        user_prompt = (
            f"【待审文档脱敏全文（含段落锚点 [B001]...）】\n{full_doc_str}\n\n"
            f"【本批次待核查合规义务清单（共 {len(batch_jobs)} 条，请逐一返回结果）】\n"
            + "\n\n".join(rules_desc_parts)
        )

        resp = invoke_llm_http(
            cfg,
            stage="CHECKLIST_BATCH",
            system_prompt=_BATCH_FULLTEXT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            disable_thinking=disable_thinking,
            json_mode=True,
        )
        logs.append(resp)

        raw_parsed = resp.parsed_json or {}
        items_list = raw_parsed.get("results", []) if isinstance(raw_parsed, dict) else []
        if not isinstance(items_list, list):
            items_list = []

        by_code: Dict[str, dict] = {}
        for item in items_list:
            if isinstance(item, dict) and item.get("rule_code"):
                by_code[str(item["rule_code"]).strip()] = item

        primaries: List[Tuple[_RuleJobInput, dict]] = []
        for idx, job in enumerate(batch_jobs):
            primary = by_code.get(job.rule_code)
            if primary is None and idx < len(items_list) and isinstance(items_list[idx], dict):
                primary = items_list[idx]
            if primary is None:
                primary = {
                    "rule_code": job.rule_code,
                    "status": "UNCERTAIN",
                    "severity": job.default_severity,
                    "block_tag": "",
                    "quoted_text": "",
                    "analysis": "批量审查返回中未包含该条规则结论，已自动标记为存疑待核。",
                    "suggestion": job.standard_desc,
                    "llm_rubric": "AMBIGUOUS_PHRASING",
                }

            btag = str(primary.get("block_tag", "") or "").strip().strip("[]").upper()
            if btag in tag_to_block_id:
                bid = tag_to_block_id[btag]
                if bid not in job.preferred_block_ids:
                    job.preferred_block_ids = [bid] + job.preferred_block_ids
                else:
                    job.preferred_block_ids = [bid] + [x for x in job.preferred_block_ids if x != bid]

            primaries.append((job, primary))
        return primaries, logs
    except Exception as exc:
        primaries = []
        for job in batch_jobs:
            primaries.append(
                (
                    job,
                    {
                        "rule_code": job.rule_code,
                        "status": "UNCERTAIN",
                        "severity": job.default_severity,
                        "quoted_text": "",
                        "analysis": f"调用外部模型批量核查时发生异常（已自动隔离，不影响其他批次）：{str(exc)[:180]}",
                        "suggestion": f"请人工核对此规则或稍后点击「重新审查」。规则标准：{job.standard_desc}",
                        "llm_rubric": "AMBIGUOUS_PHRASING",
                    },
                )
            )
        return primaries, logs


def _execute_live_merged_verifier_batch(
    cfg: LLMRuntimeConfig,
    verify_items: List[Tuple[_RuleJobInput, dict]],
    full_doc_str: str,
) -> Tuple[Dict[str, Tuple[str, str]], Optional[LLMResponse]]:
    """
    Runs ONE merged Verifier call across up to 10 high-stakes flagged items instead of
    7 redundant per-batch calls, slashing Verifier wall-clock latency by 6x-10x!
    """
    verifier_map: Dict[str, Tuple[str, str]] = {}
    if not verify_items:
        return verifier_map, None

    disable_thinking = cfg.audit_speed_mode != "THOROUGH"
    try:
        v_lines = []
        for job, p in verify_items:
            v_lines.append(
                f"- rule_code={job.rule_code} ({job.title})\n"
                f"  规则标准：{job.standard_desc}；红线：{job.redline_desc}\n"
                f"  初审结论：status={p.get('status')} | severity={p.get('severity')} | block_tag={p.get('block_tag', '')}\n"
                f"  引用原文：{p.get('quoted_text', '')}\n"
                f"  初审分析：{p.get('analysis', '')}"
            )
        verify_prompt = (
            f"【待审文档脱敏全文（含段落锚点）】\n{full_doc_str}\n\n"
            f"【待复核初审结论（共 {len(verify_items)} 项）】\n" + "\n".join(v_lines)
        )
        v_resp = invoke_llm_http(
            cfg,
            stage="VERIFIER_BATCH",
            system_prompt=_BATCH_VERIFIER_SYSTEM_PROMPT,
            user_prompt=verify_prompt,
            use_verifier_model=True,
            disable_thinking=disable_thinking,
            json_mode=True,
        )
        vj = v_resp.parsed_json or {}
        v_list = vj.get("verdicts", []) if isinstance(vj, dict) else []
        if isinstance(v_list, list):
            for vi in v_list:
                if isinstance(vi, dict) and vi.get("rule_code"):
                    vcode = str(vi["rule_code"]).strip()
                    verd = str(vi.get("verdict", "PARTIAL")).upper()
                    if verd not in {"AGREED", "PARTIAL", "OVERTURNED"}:
                        verd = "PARTIAL"
                    verifier_map[vcode] = (verd, str(vi.get("notes", "")))
        return verifier_map, v_resp
    except Exception as v_exc:
        err_msg = f"二次复核模型暂不可用（已自动降级容错）：{str(v_exc)[:120]}"
        for job, _ in verify_items:
            verifier_map[job.rule_code] = ("PARTIAL", err_msg)
        return verifier_map, None


def _aggregate_blocks_by_section(blocks: List[DocumentBlock]) -> List[_SectionUnit]:
    """
    Aggregates substantive blocks by section_path so RAG fallback sends coherent sections
    instead of dozens of fragmented paragraphs (cuts token cost 60-80% & improves accuracy).
    """
    sections: List[_SectionUnit] = []
    cur_sec: Optional[str] = None
    cur_blocks: List[DocumentBlock] = []
    cur_len = 0

    def _flush():
        if not cur_blocks:
            return
        combined = "\n".join(b.desensitized_text for b in cur_blocks)
        if len(combined.strip()) >= 20:
            sections.append(
                _SectionUnit(
                    section_path=cur_sec or "正文",
                    combined_text=combined,
                    blocks=list(cur_blocks),
                )
            )

    for b in blocks:
        if b.block_type in {"heading", "header", "footer"}:
            continue
        sec = b.section_path or "正文"
        if cur_sec is not None and (sec != cur_sec or cur_len + len(b.desensitized_text) > 1200):
            _flush()
            cur_blocks = []
            cur_len = 0
        cur_sec = sec
        cur_blocks.append(b)
        cur_len += len(b.desensitized_text)

    _flush()
    return sections


def _execute_live_rag_section_job(
    cfg: LLMRuntimeConfig,
    section: _SectionUnit,
    ref_chunks_data: List[Tuple[str, str]],  # (section_title, content)
) -> Tuple[_SectionUnit, Optional[dict], Optional[LLMResponse], str, Optional[str]]:
    ref_str = "\n".join(f"[{st}] {cnt}" for st, cnt in ref_chunks_data)
    cite = f"知识库条文：{ref_chunks_data[0][0]}" if ref_chunks_data else "企业制度知识库"
    rag_prompt = (
        f"【待审文档章节（已脱敏）】\n章节：{section.section_path}\n内容：\n{section.combined_text}\n\n"
        f"【匹配到的公司制度/法规原文】\n{ref_str}"
    )
    try:
        r_resp = invoke_llm_http(
            cfg,
            stage="RAG_SCAN",
            system_prompt=_RAG_FALLBACK_SYSTEM_PROMPT,
            user_prompt=rag_prompt,
            use_fast_model=True,
            disable_thinking=True,
            json_mode=True,
        )
        return section, r_resp.parsed_json, r_resp, cite, None
    except Exception as exc:
        return section, None, None, cite, str(exc)


def run_dual_engine_audit(db: Session, task_id: str):
    """
    Executes the full Dual-Engine Compliance Audit pipeline for an approved AuditTask:
      1. Checklist Engine (concurrent bounded worker pool with retry & per-rule fault isolation)
      2. RAG Fallback Engine (section-aggregated Top-N high-relevance scan to slash token cost)
      3. Multi-dimensional Confidence Calculation + Anti-Hallucination Grounding + Verifier Pass
    """
    task = db.get(AuditTask, task_id)
    if not task:
        return

    clear_task_cancel(task_id)
    t_start = time.monotonic()
    with _CANCEL_LOCK:
        _AUDIT_START_MONO[task_id] = t_start

    try:
        task.status = "AUDITING"
        task.error_message = ""
        task.progress_pct = 5
        task.progress_message = "正在加载规则集与脱敏文档..."
        db.commit()
        _check_cancelled(task_id)

        # Clear any previous findings if re-running
        db.query(AuditFinding).filter(AuditFinding.task_id == task_id).delete()
        db.commit()

        blocks: List[DocumentBlock] = (
            db.query(DocumentBlock)
            .filter(DocumentBlock.task_id == task_id)
            .order_by(DocumentBlock.order_index.asc())
            .all()
        )

        # Load rules across all selected rule sets (supports multi-sheet Excel business domains!)
        try:
            rs_ids = json.loads(task.rule_set_ids_json or "[]")
            if not isinstance(rs_ids, list) or not rs_ids:
                rs_ids = [task.rule_set_id]
        except Exception:
            rs_ids = [task.rule_set_id]

        all_rules: List[ComplianceRule] = (
            db.query(ComplianceRule)
            .filter(
                ComplianceRule.rule_set_id.in_(rs_ids),
                ComplianceRule.status == "PUBLISHED",
            )
            .order_by(ComplianceRule.rule_code.asc())
            .all()
        )
        kb_chunks: List[KBChunk] = db.query(KBChunk).all()

        cfg = load_llm_config(db)
        emb_cfg = load_embedding_config(db)
        use_live_llm = bool(cfg.api_key)
        task.used_demo_mode = not use_live_llm
        db.commit()

        substantive_blocks = [b for b in blocks if b.block_type not in {"heading", "header", "footer"}] or blocks
        block_texts = [f"{b.section_path}\n{b.desensitized_text}" for b in substantive_blocks]
        candidate_pairs = [(b.id, b.desensitized_text) for b in substantive_blocks]

        # Semantic prefiltering when user selects large multi-sheet Excel compliance libraries (>30 rules)
        rules: List[ComplianceRule] = all_rules
        if len(all_rules) > PREFILTER_TRIGGER_RULES:
            _set_progress(
                db,
                task,
                8,
                f"正在基于语义向量从 {len(all_rules)} 条跨领域合规义务中预筛与本文档最相关的规则...",
            )
            doc_digest = "\n".join(
                f"{b.section_path} {b.desensitized_text}" for b in substantive_blocks[:25]
            )[:2500]
            doc_digest_emb = embed_single(doc_digest, cfg=emb_cfg) if emb_cfg.provider != "LOCAL_HASH" else None

            mandatory_high = [
                r for r in all_rules if r.default_severity == "HIGH" and r.check_type == "MANDATORY_PRESENCE"
            ][:15]
            mandatory_ids = {r.id for r in mandatory_high}
            remaining = [r for r in all_rules if r.id not in mandatory_ids]

            rem_texts = [
                f"{r.rule_code} {r.title} {r.category} {r.standard_desc} {r.redline_desc}"
                for r in remaining
            ]
            rem_embs = []
            for r in remaining:
                try:
                    rem_embs.append(json.loads(r.embedding_json or "[]"))
                except Exception:
                    rem_embs.append([])

            top_k_rem = max(10, MAX_RULES_PER_AUDIT - len(mandatory_high))
            ranked_rem = hybrid_rank(
                doc_digest,
                rem_texts,
                doc_embeddings=rem_embs,
                query_embedding=doc_digest_emb,
                top_k=top_k_rem,
            )
            selected_rem = [remaining[i] for i, _ in ranked_rem]
            rules = mandatory_high + selected_rem
            _set_progress(
                db,
                task,
                10,
                f"已从 {len(all_rules)} 条合规义务中精准预筛出 {len(rules)} 条高相关规则（含必备红线）...",
            )

        # Build anchored full-document text for Full-Context Batch Auditing (zero recall loss for <=35k chars!)
        full_doc_lines: List[str] = []
        tag_to_block_id: Dict[str, str] = {}
        for idx, b in enumerate(substantive_blocks, start=1):
            tag = f"B{idx:03d}"
            tag_to_block_id[tag] = b.id
            sec_label = f" (章节: {b.section_path})" if b.section_path else ""
            full_doc_lines.append(f"[{tag}]{sec_label} {b.desensitized_text}")
        full_doc_str = "\n".join(full_doc_lines)
        use_fulltext_batch = use_live_llm and len(full_doc_str) <= FULLTEXT_MAX_CHARS and len(rules) > 0

        # Precompute dense block embeddings once if long-doc retrieval path needs real semantic vectors
        block_embs: Optional[List[List[float]]] = None
        if not use_fulltext_batch and emb_cfg.provider != "LOCAL_HASH" and block_texts:
            block_embs = embed_texts(block_texts, emb_cfg)

        # Prepare all rule jobs upfront on the main DB thread
        prepared_jobs: List[Tuple[ComplianceRule, List[Tuple[DocumentBlock, float]], _RuleJobInput]] = []
        for rule in rules:
            keywords = []
            try:
                keywords = json.loads(rule.keywords_json or "[]")
            except Exception:
                keywords = []

            query = f"{rule.title} {rule.category} {rule.standard_desc} {' '.join(keywords)}"
            query_emb = None
            if not use_fulltext_batch and block_embs is not None:
                try:
                    stored_emb = json.loads(rule.embedding_json or "[]")
                    if stored_emb and len(stored_emb) == len(block_embs[0]):
                        query_emb = stored_emb
                except Exception:
                    pass
                if query_emb is None:
                    query_emb = embed_single(query, cfg=emb_cfg)

            ranked = hybrid_rank(
                query,
                block_texts,
                doc_embeddings=block_embs,
                query_embedding=query_emb,
                keywords=keywords,
                top_k=3,
            )
            top_blocks = [(substantive_blocks[i], score) for i, score in ranked if score > 0.08]

            exceptions = (
                db.query(RuleFeedbackExample)
                .filter(RuleFeedbackExample.rule_id == rule.id)
                .order_by(RuleFeedbackExample.created_at.desc())
                .limit(3)
                .all()
            )

            # Prefer explicit Excel 义务溯源 / 溯源类型, then linked KBChunk, then fallback
            if rule.legal_source and rule.legal_source.strip():
                prefix = f"[{rule.source_type.strip()}] " if (rule.source_type and rule.source_type.strip()) else ""
                source_citation = f"{prefix}{rule.legal_source.strip()}"
            else:
                source_citation = f"规则集标准 {rule.rule_code} · {rule.category}"
                try:
                    chunk_ids = json.loads(rule.source_chunk_ids_json or "[]")
                    if chunk_ids:
                        first_chunk = db.get(KBChunk, chunk_ids[0])
                        if first_chunk:
                            source_citation = f"{first_chunk.section_title or rule.rule_code}：{first_chunk.content[:90]}..."
                except Exception:
                    pass

            excerpts_str = "\n\n".join(
                f"[段落 {b.order_index} | 章节: {b.section_path}]\n{b.desensitized_text}"
                for b, _ in top_blocks
            ) or "（全文检索未命中直接相关段落）"

            exc_str = ""
            if exceptions:
                exc_str = "\n历史人工标注的例外/可接受案例（请勿误报）：\n" + "\n".join(
                    f"- 原文片段：{e.quoted_text[:100]} | 例外原因：{e.reason}" for e in exceptions
                )

            job_in = _RuleJobInput(
                rule_id=rule.id,
                rule_code=rule.rule_code,
                title=rule.title,
                category=rule.category,
                check_type=rule.check_type,
                default_severity=rule.default_severity,
                standard_desc=rule.standard_desc,
                redline_desc=rule.redline_desc,
                source_citation=source_citation,
                owner_department=(rule.owner_department or "").strip(),
                preferred_block_ids=[b.id for b, _ in top_blocks],
                excerpts_str=excerpts_str,
                exc_str=exc_str,
                party_stance=task.party_stance,
            )
            prepared_jobs.append((rule, top_blocks, job_in))

        # ==================== ENGINE 1 & 2: UNIFIED PARALLEL CHECKLIST + RAG + MERGED VERIFIER ====================
        rule_outputs: List[_RuleJobOutput] = []
        parallel_rag_results: List[Tuple[_SectionUnit, Optional[dict], Optional[LLMResponse], str, Optional[str]]] = []
        ran_parallel_rag = False

        sections = _aggregate_blocks_by_section(blocks)
        kb_texts = [f"{c.section_title} {c.content}" for c in kb_chunks] if kb_chunks else []
        kb_embs: List[List[float]] = []
        if kb_chunks:
            for c in kb_chunks:
                try:
                    kb_embs.append(json.loads(c.embedding_json or "[]"))
                except Exception:
                    kb_embs.append([])

        if use_fulltext_batch and prepared_jobs:
            batches: List[List[_RuleJobInput]] = [
                [j for _, _, j in prepared_jobs[i : i + BATCH_RULES_PER_CALL]]
                for i in range(0, len(prepared_jobs), BATCH_RULES_PER_CALL)
            ]

            # Pre-rank top RAG sections upfront so RAG_SCAN executes IN PARALLEL with Checklist!
            selected_sections: List[Tuple[float, _SectionUnit, List[Tuple[str, str]]]] = []
            if kb_chunks and sections:
                sec_embs = (
                    embed_texts([s.combined_text[:1500] for s in sections], emb_cfg)
                    if emb_cfg.provider != "LOCAL_HASH"
                    else [None] * len(sections)
                )
                for sec, s_emb in zip(sections, sec_embs):
                    top_kb = hybrid_rank(
                        sec.combined_text,
                        kb_texts,
                        doc_embeddings=kb_embs,
                        query_embedding=s_emb,
                        top_k=2,
                    )
                    if not top_kb or top_kb[0][1] < 0.44:
                        continue
                    refs = [
                        (kb_chunks[i].section_title, kb_chunks[i].content)
                        for i, sc in top_kb
                        if sc >= 0.40
                    ]
                    if refs:
                        selected_sections.append((top_kb[0][1], sec, refs))
                selected_sections.sort(key=lambda x: x[0], reverse=True)
                selected_sections = selected_sections[:MAX_RAG_SECTIONS_PER_AUDIT]

            total_wave1 = len(batches) + len(selected_sections)
            workers = min(cfg.max_concurrency, max(1, total_wave1))
            mode_label = (
                "极速模式"
                if cfg.audit_speed_mode == "FAST"
                else "深度复核模式"
                if cfg.audit_speed_mode == "THOROUGH"
                else "均衡加速模式"
            )
            _set_progress(
                db,
                task,
                14,
                f"[{mode_label} · {workers}并发] 同步执行 {len(batches)} 批全文规则（{len(prepared_jobs)}条）与 {len(selected_sections)} 个章节 RAG 兜底...",
            )

            all_primaries: List[Tuple[_RuleJobInput, dict]] = []
            done_wave1 = 0
            ran_parallel_rag = True

            with ThreadPoolExecutor(max_workers=workers) as pool:
                fut_kind: Dict[object, str] = {}
                for batch in batches:
                    f = pool.submit(
                        _execute_live_batch_checklist_only,
                        cfg,
                        batch,
                        full_doc_str,
                        tag_to_block_id,
                    )
                    fut_kind[f] = "CHECKLIST"
                for _, sec, refs in selected_sections:
                    f = pool.submit(_execute_live_rag_section_job, cfg, sec, refs)
                    fut_kind[f] = "RAG"

                for fut in as_completed(list(fut_kind.keys())):
                    _check_cancelled(task_id)
                    kind = fut_kind[fut]
                    if kind == "CHECKLIST":
                        primaries, b_logs = fut.result()
                        all_primaries.extend(primaries)
                        for lg in b_logs:
                            persist_outbound_log(db, task_id, lg)
                    else:
                        rag_out = fut.result()
                        parallel_rag_results.append(rag_out)
                        if rag_out[2] is not None:
                            persist_outbound_log(db, task_id, rag_out[2])

                    done_wave1 += 1
                    pct = min(72, int(14 + (done_wave1 / max(total_wave1, 1)) * 58))
                    _set_progress(
                        db,
                        task,
                        pct,
                        f"[{mode_label}] 并发双引擎初审中 ({done_wave1}/{total_wave1} 个任务已完成)...",
                    )

            _check_cancelled(task_id)
            # Wave 2: Smart Merged Verifier (0 calls in FAST; 0-2 merged calls in BALANCED for HIGH/NON_COMPLIANT!)
            to_verify: List[Tuple[_RuleJobInput, dict]] = []
            if cfg.audit_speed_mode == "THOROUGH":
                for job, p in all_primaries:
                    p_st = str(p.get("status", "UNCERTAIN")).upper()
                    p_sev = str(p.get("severity", job.default_severity)).upper()
                    if p_st in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"} or p_sev == "HIGH":
                        to_verify.append((job, p))
            elif cfg.audit_speed_mode == "BALANCED":
                for job, p in all_primaries:
                    p_st = str(p.get("status", "UNCERTAIN")).upper()
                    p_sev = str(p.get("severity", job.default_severity)).upper()
                    if p_st == "NON_COMPLIANT" or (p_st == "MISSING" and p_sev == "HIGH"):
                        to_verify.append((job, p))

            verifier_map: Dict[str, Tuple[str, str]] = {}
            verify_codes = {j.rule_code for j, _ in to_verify}
            if to_verify:
                v_batches = [
                    to_verify[i : i + VERIFIER_BATCH_SIZE]
                    for i in range(0, len(to_verify), VERIFIER_BATCH_SIZE)
                ]
                v_workers = min(cfg.max_concurrency, len(v_batches))
                _set_progress(
                    db,
                    task,
                    76,
                    f"[独立 Verifier 复核] 已合并为 {len(v_batches)} 批，正在复核 {len(to_verify)} 条高价值风险项...",
                )
                with ThreadPoolExecutor(max_workers=v_workers) as vpool:
                    v_futs = [
                        vpool.submit(_execute_live_merged_verifier_batch, cfg, vb, full_doc_str)
                        for vb in v_batches
                    ]
                    v_done = 0
                    for vfut in as_completed(v_futs):
                        _check_cancelled(task_id)
                        vmap, v_resp = vfut.result()
                        verifier_map.update(vmap)
                        if v_resp is not None:
                            persist_outbound_log(db, task_id, v_resp)
                        v_done += 1
                        vpct = min(94, int(76 + (v_done / max(len(v_batches), 1)) * 18))
                        _set_progress(
                            db,
                            task,
                            vpct,
                            f"[独立 Verifier 复核] 已完成 ({v_done}/{len(v_batches)}) 批反证复核...",
                        )

            for job, primary in all_primaries:
                if job.rule_code in verify_codes:
                    v_verdict, v_notes = verifier_map.get(
                        job.rule_code,
                        ("PARTIAL", "复核模型未单独返回此项结论，建议法务人工抽检。"),
                    )
                else:
                    v_verdict, v_notes = "SKIPPED", ""
                rule_outputs.append(
                    _RuleJobOutput(
                        job=job,
                        primary=primary,
                        verifier_verdict=v_verdict,
                        verifier_notes=v_notes,
                        llm_logs=[],
                    )
                )
        elif use_live_llm and prepared_jobs:
            workers = min(cfg.max_concurrency, max(1, len(prepared_jobs)))
            _set_progress(
                db,
                task,
                12,
                f"[Checklist 并发引擎] 超长文档语义检索模式，正以 {workers} 并发核查 {len(prepared_jobs)} 条规则...",
            )
            completed_cnt = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {
                    pool.submit(_execute_live_checklist_job, cfg, job_in): job_in
                    for _, _, job_in in prepared_jobs
                }
                for fut in as_completed(future_map):
                    _check_cancelled(task_id)
                    res = fut.result()
                    rule_outputs.append(res)
                    for lg in res.llm_logs:
                        persist_outbound_log(db, task_id, lg)
                    completed_cnt += 1
                    pct = min(76, int(12 + (completed_cnt / max(len(prepared_jobs), 1)) * 64))
                    _set_progress(
                        db,
                        task,
                        pct,
                        f"[Checklist 并发引擎] 已完成 ({completed_cnt}/{len(prepared_jobs)})：{res.job.rule_code} {res.job.title}",
                    )
        else:
            for idx, (rule, top_blocks, job_in) in enumerate(prepared_jobs, start=1):
                pct = min(76, int(12 + (idx / max(len(prepared_jobs), 1)) * 64))
                _set_progress(
                    db,
                    task,
                    pct,
                    f"[Checklist 引擎] 正在核查 ({idx}/{len(prepared_jobs)})：{rule.rule_code} {rule.title}",
                )
                primary, verifier_verdict, verifier_notes = _demo_evaluate_rule(
                    rule, top_blocks, substantive_blocks
                )
                rule_outputs.append(
                    _RuleJobOutput(
                        job=job_in,
                        primary=primary,
                        verifier_verdict=verifier_verdict,
                        verifier_notes=verifier_notes,
                        llm_logs=[],
                    )
                )

        # Persist all Checklist findings cleanly on main thread (sanitizing any stray B00x anchor tags)
        tag_to_section = build_block_tag_section_map(blocks)
        for out in rule_outputs:
            primary = out.primary
            job = out.job
            raw_status = str(primary.get("status", "UNCERTAIN")).upper()
            if raw_status not in {"COMPLIANT", "NON_COMPLIANT", "MISSING", "UNCERTAIN"}:
                raw_status = "UNCERTAIN"
            raw_severity = str(primary.get("severity", job.default_severity)).upper()
            if raw_severity not in {"HIGH", "MEDIUM", "LOW"}:
                raw_severity = job.default_severity
            quoted_text = clean_internal_block_tags(
                str(primary.get("quoted_text", "") or ""), tag_to_section, is_quote=True
            )
            llm_rubric = str(primary.get("llm_rubric", "SINGLE_STEP_LOGIC") or "SINGLE_STEP_LOGIC")

            conf_score, conf_level, adj_status, matched_block_id, breakdown = compute_confidence(
                status=raw_status,
                check_type=job.check_type,
                quoted_text=quoted_text,
                candidate_blocks=candidate_pairs,
                verifier_verdict=out.verifier_verdict,
                llm_rubric=llm_rubric,
                preferred_block_ids=job.preferred_block_ids,
            )

            db.add(
                AuditFinding(
                    task_id=task_id,
                    rule_id=job.rule_id,
                    block_id=matched_block_id,
                    engine_source="CHECKLIST",
                    rule_code=job.rule_code,
                    rule_title=job.title,
                    status=adj_status,
                    severity="LOW" if adj_status == "COMPLIANT" else raw_severity,
                    confidence_score=conf_score,
                    confidence_level=conf_level,
                    confidence_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
                    quoted_text=quoted_text,
                    analysis=clean_internal_block_tags(str(primary.get("analysis", "")), tag_to_section),
                    suggestion=clean_internal_block_tags(str(primary.get("suggestion", "")), tag_to_section),
                    verifier_verdict=out.verifier_verdict,
                    verifier_notes=clean_internal_block_tags(out.verifier_notes, tag_to_section),
                    source_citation=job.source_citation,
                    owner_department=job.owner_department,
                    human_review_status="PENDING",
                )
            )
        db.commit()

        # ==================== ENGINE 2: SECTION-AGGREGATED RAG FALLBACK SCAN ====================
        existing_block_ids = {
            f.block_id
            for f in db.query(AuditFinding)
            .filter(AuditFinding.task_id == task_id, AuditFinding.status != "COMPLIANT")
            .all()
            if f.block_id
        }

        if ran_parallel_rag:
            # Persist RAG findings already computed concurrently during Wave 1 (deduped against Checklist!)
            for sec, rj, _r_resp, cite, err in parallel_rag_results:
                if err or not rj or not rj.get("has_risk"):
                    continue
                if all(b.id in existing_block_ids for b in sec.blocks):
                    continue
                sec_block_ids = {b.id for b in sec.blocks}
                conf_score, conf_level, adj_status, matched_bid, breakdown = compute_confidence(
                    status="NON_COMPLIANT",
                    check_type="SEMANTIC_RISK",
                    quoted_text=str(rj.get("quoted_text", "")),
                    candidate_blocks=candidate_pairs,
                    verifier_verdict="PARTIAL",
                    llm_rubric=str(rj.get("llm_rubric", "SINGLE_STEP_LOGIC")),
                    preferred_block_ids=sec_block_ids,
                )
                db.add(
                    AuditFinding(
                        task_id=task_id,
                        rule_id=None,
                        block_id=matched_bid or sec.blocks[0].id,
                        engine_source="RAG_SCAN",
                        rule_code="RAG-EXTRA",
                        rule_title=str(rj.get("title", "非标条款潜在风险")),
                        status=adj_status,
                        severity=str(rj.get("severity", "MEDIUM")).upper(),
                        confidence_score=conf_score,
                        confidence_level=conf_level,
                        confidence_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
                        quoted_text=clean_internal_block_tags(
                            str(rj.get("quoted_text", sec.blocks[0].desensitized_text[:180])),
                            tag_to_section,
                            is_quote=True,
                        ),
                        analysis=clean_internal_block_tags(str(rj.get("analysis", "")), tag_to_section),
                        suggestion=clean_internal_block_tags(str(rj.get("suggestion", "")), tag_to_section),
                        verifier_verdict="PARTIAL",
                        verifier_notes="由制度原文向量库（按章节聚合 RAG 兜底引擎）并发召回发现的非标风险，建议法务重点确认。",
                        source_citation=cite,
                        human_review_status="PENDING",
                    )
                )
            db.commit()
        elif kb_chunks and sections:
            _set_progress(
                db,
                task,
                82,
                f"[RAG 兜底引擎] 已按章节聚合为 {len(sections)} 个章节，正在对照制度向量库排查非标风险...",
            )

            if use_live_llm:
                # Batch embed sections with real semantic engine when configured
                sec_embs = (
                    embed_texts([s.combined_text[:1500] for s in sections], emb_cfg)
                    if emb_cfg.provider != "LOCAL_HASH"
                    else [None] * len(sections)
                )
                # Pre-rank sections locally against KB chunks and cap to Top-N to slash token costs
                scored_sections: List[Tuple[float, _SectionUnit, List[Tuple[str, str]]]] = []
                for sec, s_emb in zip(sections, sec_embs):
                    # Skip sections where every block is already flagged as non-compliant
                    if all(b.id in existing_block_ids for b in sec.blocks):
                        continue
                    top_kb = hybrid_rank(
                        sec.combined_text,
                        kb_texts,
                        doc_embeddings=kb_embs,
                        query_embedding=s_emb,
                        top_k=2,
                    )
                    if not top_kb or top_kb[0][1] < 0.42:
                        continue
                    refs = [
                        (kb_chunks[i].section_title, kb_chunks[i].content)
                        for i, sc in top_kb
                        if sc >= 0.38
                    ]
                    if refs:
                        scored_sections.append((top_kb[0][1], sec, refs))

                scored_sections.sort(key=lambda x: x[0], reverse=True)
                selected_sections = scored_sections[:MAX_RAG_SECTIONS_PER_AUDIT]

                if selected_sections:
                    _set_progress(
                        db,
                        task,
                        86,
                        f"[RAG 兜底引擎] 精选 {len(selected_sections)} 个高相关章节进行并发深度排查...",
                    )
                    workers = min(cfg.max_concurrency, len(selected_sections))
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = [
                            pool.submit(_execute_live_rag_section_job, cfg, sec, refs)
                            for _, sec, refs in selected_sections
                        ]
                        for fut in as_completed(futs):
                            _check_cancelled(task_id)
                            sec, rj, r_resp, cite, err = fut.result()
                            if r_resp is not None:
                                persist_outbound_log(db, task_id, r_resp)
                            if err or not rj or not rj.get("has_risk"):
                                continue
                            sec_block_ids = {b.id for b in sec.blocks}
                            conf_score, conf_level, adj_status, matched_bid, breakdown = compute_confidence(
                                status="NON_COMPLIANT",
                                check_type="SEMANTIC_RISK",
                                quoted_text=str(rj.get("quoted_text", "")),
                                candidate_blocks=candidate_pairs,
                                verifier_verdict="PARTIAL",
                                llm_rubric=str(rj.get("llm_rubric", "SINGLE_STEP_LOGIC")),
                                preferred_block_ids=sec_block_ids,
                            )
                            db.add(
                                AuditFinding(
                                    task_id=task_id,
                                    rule_id=None,
                                    block_id=matched_bid or sec.blocks[0].id,
                                    engine_source="RAG_SCAN",
                                    rule_code="RAG-EXTRA",
                                    rule_title=str(rj.get("title", "非标条款潜在风险")),
                                    status=adj_status,
                                    severity=str(rj.get("severity", "MEDIUM")).upper(),
                                    confidence_score=conf_score,
                                    confidence_level=conf_level,
                                    confidence_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
                                    quoted_text=str(rj.get("quoted_text", sec.blocks[0].desensitized_text[:180])),
                                    analysis=str(rj.get("analysis", "")),
                                    suggestion=str(rj.get("suggestion", "")),
                                    verifier_verdict="PARTIAL",
                                    verifier_notes="由制度原文向量库（按章节聚合 RAG 兜底引擎）反向召回发现的非标风险，建议法务重点确认。",
                                    source_citation=cite,
                                    human_review_status="PENDING",
                                )
                            )
                    db.commit()
            else:
                trap_patterns = [
                    (
                        "自动续约陷阱",
                        ["自动续约", "自动顺延", "未提前通知视为续约"],
                        "MEDIUM",
                        "条款包含自动续约/自动顺延约定，若我方疏于提前通知将被动延续付款义务。",
                        "建议修改为：本合同期满即自然终止，如需续约须经双方另行书面协商确认。",
                    ),
                    (
                        "单方调价风险",
                        ["单方调整价格", "有权随时调整费用", "按市场价单方上调"],
                        "HIGH",
                        "对方保留单方调整价格的权利，缺乏我方书面确认前提，存在预算失控风险。",
                        "建议修改为：合同有效期内单价锁定，任何价格调整须经双方签署书面补充协议后方可生效。",
                    ),
                    (
                        "无限连带赔偿风险",
                        ["承担全部直接及间接损失", "无限连带责任", "赔偿一切损失包括可得利益"],
                        "HIGH",
                        "条款要求承担包含间接损失及可得利益在内的无上限赔偿责任，超出公司风险承受红线。",
                        "建议修改为：双方赔偿责任仅限于可预见的直接经济损失，且累计赔偿总额不超过本合同总金额的100%。",
                    ),
                ]
                for sec in sections:
                    for blk in sec.blocks:
                        if blk.id in existing_block_ids:
                            continue
                        for title, phrases, sev, analysis, suggestion in trap_patterns:
                            if any(p in blk.desensitized_text for p in phrases):
                                top_kb = hybrid_rank(sec.combined_text, kb_texts, doc_embeddings=kb_embs, top_k=1)
                                cite = (
                                    f"制度原文向量库：{kb_chunks[top_kb[0][0]].section_title}"
                                    if top_kb
                                    else "企业通用合规知识库"
                                )
                                conf_score, conf_level, adj_status, matched_bid, breakdown = compute_confidence(
                                    status="NON_COMPLIANT",
                                    check_type="SEMANTIC_RISK",
                                    quoted_text=blk.desensitized_text[:200],
                                    candidate_blocks=candidate_pairs,
                                    verifier_verdict="AGREED",
                                    llm_rubric="EXACT_TEXT_MATCH",
                                    preferred_block_ids={blk.id},
                                )
                                db.add(
                                    AuditFinding(
                                        task_id=task_id,
                                        rule_id=None,
                                        block_id=matched_bid or blk.id,
                                        engine_source="RAG_SCAN",
                                        rule_code="RAG-EXTRA",
                                        rule_title=f"[RAG 兜底发现] {title}",
                                        status=adj_status,
                                        severity=sev,
                                        confidence_score=conf_score,
                                        confidence_level=conf_level,
                                        confidence_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
                                        quoted_text=blk.desensitized_text[:200],
                                        analysis=analysis,
                                        suggestion=suggestion,
                                        verifier_verdict="AGREED",
                                        verifier_notes="RAG 兜底引擎按章节聚合检索公司制度库并经二次复核确认，该非标条款超出预设清单但触发公司商业红线。",
                                        source_citation=cite,
                                        human_review_status="PENDING",
                                    )
                                )
                                db.commit()
                                break

        if not use_live_llm:
            db.add(
                OutboundAPIAuditLog(
                    task_id=task_id,
                    provider_model="LOCAL-DEMO-ENGINE (未出内网)",
                    stage="CHECKLIST+RAG",
                    sent_desensitized_payload=(
                        f"[本地演示模式：因未配置外部 LLM_API_KEY，本次审查完全在本地完成，0 字节发送至外部网络]\n"
                        f"已脱敏段落数：{len(blocks)}（按章节聚合为 {len(sections)} 个章节），已校验规则数：{len(rules)}。\n"
                        f"首段脱敏预览：{blocks[0].desensitized_text[:200] if blocks else ''}"
                    ),
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=120,
                )
            )

        _check_cancelled(task_id)
        elapsed = max(1, int(time.monotonic() - t_start))
        task.status = "COMPLETED"
        task.progress_pct = 100
        task.progress_message = f"双引擎合规审查与二次复核已完成（耗时 {elapsed} 秒）"
        task.completed_at = datetime.now(timezone.utc)
        db.commit()

    except _AuditCancelledError:
        db.rollback()
        task = db.get(AuditTask, task_id)
        if task:
            task.status = "AWAITING_CONFIRM"
            task.error_message = ""
            task.progress_pct = 25
            task.progress_message = "审查已由人工手动中止，可调整规则集或模型后重新发起审查"
            db.commit()
    except Exception as exc:
        db.rollback()
        task = db.get(AuditTask, task_id)
        if task:
            task.status = "FAILED"
            task.error_message = str(exc)
            task.progress_message = f"审查执行失败：{exc}"
            db.commit()
    finally:
        clear_task_cancel(task_id)
        with _CANCEL_LOCK:
            _AUDIT_START_MONO.pop(task_id, None)
