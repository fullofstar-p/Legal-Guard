from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple
import re


@dataclass
class DetectedEntity:
    id: str
    original: str
    placeholder: str
    entity_type: str  # ORG | PERSON | ACCOUNT | CONTACT | ID_CARD | ADDRESS | AMOUNT | CUSTOM
    category_label: str
    count: int
    enabled: bool = True
    source: str = "AUTO"  # CUSTOM_DICT | REGEX | NER | MANUAL


CATEGORY_LABELS = {
    "ORG": "公司主体",
    "PERSON": "自然人姓名",
    "ACCOUNT": "银行与账号",
    "ID_CARD": "证件与税号",
    "CONTACT": "联系方式",
    "ADDRESS": "具体地址",
    "AMOUNT": "合同金额",
    "CUSTOM": "自定义敏感词",
}

# Built-in whitelist to avoid masking legal terms or generic contract nouns
DEFAULT_WHITELIST = {
    "中华人民共和国",
    "人民法院",
    "仲裁委员会",
    "有限公司",
    "股份有限公司",
    "科技有限公司",
    "信息技术有限公司",
    "合同总金额",
    "法定代表人",
    "委托代理人",
    "联系人",
    "开户银行",
    "银行账号",
    "违约金",
    "不可抗力",
}

# Layer 1: High-precision Regex patterns
_REGEX_RULES: List[Tuple[str, re.Pattern]] = [
    ("ID_CARD", re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b")),
    ("ID_CARD", re.compile(r"\b[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}\b")),  # 统一社会信用代码
    ("CONTACT", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),  # 手机号
    ("CONTACT", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),  # 邮箱
    ("ACCOUNT", re.compile(r"(?<!\d)\d{15,21}(?!\d)")),  # 银行卡/对公账号
]

# Layer 2: Chinese Entity Recognizer patterns (ORG, labeled PERSON, ADDRESS)
_ORG_PATTERN = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9（）()]{2,26}?(?:有限责任公司|股份有限公司|科技有限公司|信息技术有限公司|集团有限公司|工程有限公司|咨询有限公司|软件有限公司|研究院|设计院|事务所|有限公司))"
)
_PERSON_LABEL_PATTERN = re.compile(
    r"(?:法定代表人|授权代表|委托代理人|项目经理|联系人|签字人|经办人)[：:\s]+([\u4e00-\u9fa5]{2,4})(?=[\s，,。；;（(\n]|$)"
)
_ADDRESS_LABEL_PATTERN = re.compile(
    r"(?:注册地址|联系地址|办公地址|住所地|交付地址|地址)[：:\s]+([\u4e00-\u9fa5A-Za-z0-9\-号楼室层区市省]{6,45})(?=[。；;\n]|$)"
)
_AMOUNT_PATTERN = re.compile(
    r"(?:人民币\s*|RMB\s*|¥\s*|￥\s*)?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(万元|万|元)(?!\s*/)"
)


def _format_amount_range(num_str: str, unit: str) -> str:
    try:
        val = float(num_str.replace(",", ""))
    except ValueError:
        return "[金额_区间]"
    yuan = val * 10000.0 if "万" in unit else val
    if yuan < 10_000:
        return "[金额_1万元以下]"
    if yuan < 100_000:
        return "[金额_1万-10万区间]"
    if yuan < 500_000:
        return "[金额_10万-50万区间]"
    if yuan < 1_000_000:
        return "[金额_50万-100万区间]"
    if yuan < 5_000_000:
        return "[金额_约100万-500万区间]"
    if yuan < 20_000_000:
        return "[金额_约500万-2000万区间]"
    return "[金额_2000万元以上]"


def _detect_party_prefix(full_text: str, org_name: str) -> str:
    """Check if an organization is explicitly bound to 甲方 or 乙方 so stance semantics stay intact."""
    escaped = re.escape(org_name)
    if re.search(rf"甲方[^。\n]{{0,12}}{escaped}", full_text):
        return "甲方_"
    if re.search(rf"乙方[^。\n]{{0,12}}{escaped}", full_text):
        return "乙方_"
    if re.search(rf"丙方[^。\n]{{0,12}}{escaped}", full_text):
        return "丙方_"
    return ""


def _next_placeholder(entity_type: str, counters: Dict[str, int], party_prefix: str = "") -> str:
    idx = counters.get(entity_type, 0) + 1
    counters[entity_type] = idx
    if entity_type == "ORG":
        letter = chr(ord("A") + ((idx - 1) % 26))
        return f"[{party_prefix}主体{letter}]"
    label_map = {
        "PERSON": "人员",
        "ACCOUNT": "银行账号",
        "ID_CARD": "证件号",
        "CONTACT": "联系方式",
        "ADDRESS": "地址",
        "AMOUNT": "金额",
        "CUSTOM": "敏感词",
    }
    prefix = label_map.get(entity_type, "实体")
    return f"[{prefix}_{idx}]"


def detect_and_mask_blocks(
    raw_texts: List[str],
    amount_strategy: str = "RANGE",  # RANGE | STRICT | KEEP
    custom_terms: Optional[List[Tuple[str, str]]] = None,
    whitelist: Optional[List[str]] = None,
) -> Tuple[List[str], List[DetectedEntity], Dict[str, str]]:
    """
    Run 3-layer local entity detection across all document blocks.
    Returns (desensitized_texts, detected_entities, placeholder_to_original_mapping).
    """
    full_text = "\n".join(raw_texts)
    wl = set(DEFAULT_WHITELIST)
    if whitelist:
        wl.update(w.strip() for w in whitelist if w.strip())

    found_order: Dict[str, Tuple[str, str]] = {}  # original -> (entity_type, source)

    # Layer 3 first (highest priority): Enterprise Custom Dictionary
    if custom_terms:
        for term, etype in sorted(custom_terms, key=lambda x: len(x[0]), reverse=True):
            t = term.strip()
            if not t or t in wl:
                continue
            if t in full_text and t not in found_order:
                found_order[t] = (etype or "CUSTOM", "CUSTOM_DICT")

    # Layer 1: High-precision Regex
    for etype, pat in _REGEX_RULES:
        for m in pat.finditer(full_text):
            val = m.group(0).strip()
            if val and val not in wl and val not in found_order:
                found_order[val] = (etype, "REGEX")

    # Layer 2: Chinese ORG / PERSON / ADDRESS
    for m in _ORG_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if len(val) >= 4 and val not in wl and val not in found_order:
            found_order[val] = ("ORG", "NER")

    for m in _PERSON_LABEL_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if len(val) >= 2 and val not in wl and val not in found_order:
            found_order[val] = ("PERSON", "NER")

    for m in _ADDRESS_LABEL_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if len(val) >= 6 and val not in wl and val not in found_order:
            found_order[val] = ("ADDRESS", "NER")

    # Amount strategy (keep ratios like 20% or periods like 60日 completely untouched!)
    amount_placeholders: Dict[str, str] = {}
    if amount_strategy in {"RANGE", "STRICT"}:
        for m in _AMOUNT_PATTERN.finditer(full_text):
            val = m.group(0).strip()
            if not val or val in wl or val in found_order:
                continue
            # Skip tiny numbers like 1元 if likely illustrative unless >= 1000 yuan
            num_str, unit = m.group(1), m.group(2)
            try:
                num_val = float(num_str.replace(",", ""))
                yuan = num_val * 10000.0 if "万" in unit else num_val
            except ValueError:
                yuan = 0
            if yuan < 1000:
                continue
            found_order[val] = ("AMOUNT", "REGEX")
            if amount_strategy == "RANGE":
                amount_placeholders[val] = _format_amount_range(num_str, unit)

    counters: Dict[str, int] = {}
    entities: List[DetectedEntity] = []
    for idx, (orig, (etype, source)) in enumerate(found_order.items(), start=1):
        if etype == "AMOUNT" and orig in amount_placeholders:
            # Make placeholder unique if multiple distinct amounts map to same bucket
            base_ph = amount_placeholders[orig]
            existing_phs = {e.placeholder for e in entities}
            ph = base_ph
            if ph in existing_phs:
                suffix = counters.get("AMOUNT_DUP", 1) + 1
                counters["AMOUNT_DUP"] = suffix
                ph = base_ph[:-1] + f"#{suffix}]"
        else:
            party_prefix = _detect_party_prefix(full_text, orig) if etype == "ORG" else ""
            ph = _next_placeholder(etype, counters, party_prefix=party_prefix)

        count = full_text.count(orig)
        entities.append(
            DetectedEntity(
                id=f"ent_{idx}",
                original=orig,
                placeholder=ph,
                entity_type=etype,
                category_label=CATEGORY_LABELS.get(etype, "其他敏感词"),
                count=count,
                enabled=True,
                source=source,
            )
        )

    masked_texts, mapping = apply_entity_list(raw_texts, entities)
    return masked_texts, entities, mapping


def apply_entity_list(
    raw_texts: List[str], entities: List[DetectedEntity]
) -> Tuple[List[str], Dict[str, str]]:
    """Apply active entities (longest-first to avoid partial substring collisions)."""
    active = [e for e in entities if e.enabled and e.original]
    active_sorted = sorted(active, key=lambda e: len(e.original), reverse=True)
    mapping: Dict[str, str] = {e.placeholder: e.original for e in active_sorted}

    masked_texts: List[str] = []
    for text in raw_texts:
        cur = text
        for ent in active_sorted:
            cur = cur.replace(ent.original, ent.placeholder)
        masked_texts.append(cur)
    return masked_texts, mapping


def restore_text(text: str, mapping: Dict[str, str]) -> str:
    """Restore placeholders back to real entity names locally."""
    if not text or not mapping:
        return text
    out = text
    for placeholder in sorted(mapping.keys(), key=len, reverse=True):
        out = out.replace(placeholder, mapping[placeholder])
    return out


def entities_to_dicts(entities: List[DetectedEntity]) -> List[dict]:
    return [asdict(e) for e in entities]


def dicts_to_entities(items: List[dict]) -> List[DetectedEntity]:
    return [DetectedEntity(**item) for item in items]
