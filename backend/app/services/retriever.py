import hashlib
import logging
import math
import re
from collections import Counter
from typing import Dict, List, Sequence, Tuple

try:
    import jieba  # type: ignore
    import jieba.posseg as pseg  # type: ignore

    jieba.setLogLevel(logging.WARNING)
    _HAS_JIEBA = True
except Exception:
    jieba = None
    pseg = None
    _HAS_JIEBA = False

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")
_CLEAN_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]+$")
_ARTICLE_MARKER_RE = re.compile(r"^第[一二三四五六七八九十百零\d]+[条章节款项]$")

# Legal, procurement, property, corporate governance, IT & enterprise compliance domain terms
# so jieba keeps multi-character legal concepts intact (never '公序良', '职调', '股股', '营活')
_LEGAL_CUSTOM_TERMS = [
    "中华人民共和国",
    "公序良俗",
    "商业道德",
    "交易安全",
    "社会责任",
    "经营活动",
    "控股股东",
    "实际控制人",
    "高级管理人员",
    "董监高",
    "关联方",
    "关联交易",
    "关联担保",
    "对外担保",
    "违规担保",
    "资金占用",
    "国有独资企业",
    "国有独资公司",
    "国有资本",
    "国有资产",
    "国家出资企业",
    "出资人",
    "尽职调查",
    "重大决策",
    "三重一大",
    "风险管理",
    "内部控制",
    "合规管理",
    "信息披露",
    "商业伙伴",
    "反洗钱",
    "出口管制",
    "反垄断",
    "垄断协议",
    "不正当竞争",
    "虚假宣传",
    "商业诋毁",
    "知识产权保护",
    "侵犯商业秘密",
    "商标侵权",
    "专利侵权",
    "著作权",
    "招标投标",
    "招标投标法",
    "招投标",
    "公开招标",
    "邀请招标",
    "单一来源",
    "竞争性谈判",
    "物业管理",
    "物业服务",
    "物业服务合同",
    "前期物业管理",
    "业主委员会",
    "业主大会",
    "公共收益",
    "维修资金",
    "建设单位",
    "投标人",
    "招标人",
    "中标人",
    "评标委员会",
    "履约保证金",
    "投标保证金",
    "围标串标",
    "合规义务",
    "合规风险",
    "归口部门",
    "义务溯源",
    "溯源类型",
    "风险等级",
    "违约金",
    "滞纳金",
    "质保期",
    "质保金",
    "付款账期",
    "增值税专用发票",
    "虚开发票",
    "偷税漏税",
    "税务合规",
    "财务税收",
    "产权交易",
    "资产评估",
    "对外投资",
    "投资并购",
    "知识产权",
    "商业秘密",
    "保密协议",
    "竞业限制",
    "竞业禁止",
    "反商业贿赂",
    "商业贿赂",
    "阳光合作",
    "数据安全法",
    "网络安全法",
    "个人信息保护法",
    "反不正当竞争法",
    "民法典",
    "公司法",
    "劳动法",
    "劳动合同法",
    "安全生产法",
    "环境保护法",
    "等保二级",
    "等保三级",
    "等级保护",
    "数据跨境",
    "数据出境",
    "境内存储",
    "分类分级",
    "最小权限",
    "个人信息",
    "敏感个人信息",
    "知情同意",
    "安全评估",
    "开源协议",
    "开源组件",
    "开源软件",
    "闭源交付",
    "不可抗力",
    "连带责任",
    "无限连带",
    "间接损失",
    "可得利益",
    "自动续约",
    "自动顺延",
    "转包分包",
    "争议解决",
    "人民法院",
    "仲裁委员会",
    "服务等级协议",
    "安全生产",
    "安全生产责任制",
    "隐患排查",
    "应急预案",
    "消防安全",
    "特种设备",
    "危化品运输",
    "道路运输",
    "物流安全",
    "仓储安全",
    "环境保护",
    "排污许可",
    "危险废物",
    "产品质量",
    "食品安全",
    "质量管理",
    "劳动合同",
    "劳动用工",
    "社会保险",
    "工伤保险",
    "用人单位",
    "质量保证期",
    "验收合格",
    "最终验收",
    "单方解约",
    "单方调价",
    "排他性",
    "刑事责任",
    "民事责任",
    "行政处罚",
    "违约责任",
    "党纪处分",
    "政务处分",
    "责任追究",
]

_LEGAL_TERMS_LOWER = {t.lower() for t in _LEGAL_CUSTOM_TERMS}

if _HAS_JIEBA:
    for _term in _LEGAL_CUSTOM_TERMS:
        jieba.add_word(_term, freq=50000, tag="nz")

# Single-character & ultra-common function words stripped from BM25/indexing
_LIGHT_STOPWORDS = {
    "的", "了", "和", "与", "在", "是", "为", "对", "及", "等", "中", "由", "或",
    "以", "至", "于", "被", "将", "把", "从", "向", "按", "之", "其", "该", "本",
    "各", "每", "所", "并", "且", "但", "而", "若", "如", "则", "即", "已", "未",
    "可", "应", "须", "不", "无", "非", "有", "一", "二", "三", "四", "五", "六",
    "七", "八", "九", "十",
}

# Broader stopword set for clean, human-readable keyword/index term display
_KEYWORD_STOPWORDS = _LIGHT_STOPWORDS | {
    "应当", "应该", "必须", "可以", "不得", "严禁", "禁止", "规定", "按规定", "违反规定",
    "违反", "违背", "遵守", "从事", "承担", "接受", "维护", "做好", "加强", "建立", "完善",
    "健全", "采取", "提供", "制定", "需要", "作为", "用于", "进行", "按照", "根据", "依据",
    "要求", "情况", "其他", "其中", "包括", "包含", "以下", "以上", "如下", "之一", "关于",
    "对于", "通过", "实施", "执行", "落实", "履行", "开展", "推进", "确保", "明确", "原则",
    "同时", "具有", "相应", "有关", "相关", "以及", "或者", "工作", "行为", "内容", "条件",
    "方式", "方法", "方面", "问题", "活动", "事项", "范围", "情形", "过程", "全过程", "环节",
    "国家", "政府", "社会", "依法", "依规", "合规", "合法", "合理", "重大", "重要", "主要",
    "基本", "一般", "正常", "有效", "及时", "严格", "认真", "切实", "实际", "高级", "市属",
    "甲方", "乙方", "双方", "各方", "单位", "部门", "企业", "公司", "人员", "本条", "本法",
    "本办法", "本规范", "本合同", "条款", "责任", "义务", "风险", "法律", "法规", "制度",
    "导致", "造成", "引发", "产生", "出现", "发生", "存在", "属于", "面临", "受到", "给予",
}


def tokenize_zh(text: str) -> List[str]:
    """
    Accurate Chinese + English word segmentation powered by jieba (search mode)
    with enterprise legal/compliance custom dictionary, eliminating broken bigrams
    like '民共' / '和国' / '标投'.
    """
    raw = (text or "").strip()
    if not raw:
        return []

    if _HAS_JIEBA:
        out: List[str] = []
        for tok in jieba.cut_for_search(raw):
            t = tok.strip().lower()
            if not t or not _CLEAN_TOKEN_RE.match(t):
                continue
            if t in _LIGHT_STOPWORDS:
                continue
            out.append(t)
        return out

    # Pure-Python fallback if jieba is unavailable
    out = []
    for seg in _TOKEN_RE.findall(raw.lower()):
        if seg.isascii():
            out.append(seg)
        elif len(seg) <= 4:
            if seg not in _LIGHT_STOPWORDS:
                out.append(seg)
        else:
            for i in range(0, len(seg), 2):
                piece = seg[i : i + 2]
                if piece and piece not in _LIGHT_STOPWORDS:
                    out.append(piece)
    return out


def extract_key_terms(text: str, top_k: int = 12) -> List[str]:
    """
    Extracts clean, human-meaningful Chinese & English domain index terms using jieba POS tagging
    (keeping intact legal phrases like '商业道德', '公序良俗', '控股股东', '实际控制人', '尽职调查')
    and filtering stopwords, filler verbs/adverbs, pure numbers, and article markers.
    """
    raw = (text or "").strip()
    if not raw:
        return []

    if _HAS_JIEBA and pseg is not None:
        raw_pairs = [(w.strip(), f) for w, f in pseg.cut(raw)]
    else:
        raw_pairs = [(w, "n") for w in tokenize_zh(raw)]

    allowed_pos_prefixes = ("n", "vn", "l", "i", "eng")
    scores: Dict[str, float] = {}
    display_form: Dict[str, str] = {}

    for w, flag in raw_pairs:
        if not w or not _CLEAN_TOKEN_RE.match(w):
            continue
        low = w.lower()
        if len(low) < 2 or low.isdigit():
            continue
        if low in _KEYWORD_STOPWORDS or _ARTICLE_MARKER_RE.match(w):
            continue
        is_domain = low in _LEGAL_TERMS_LOWER
        # Keep only nominal / verbal-noun / idiom / English terms (plus explicit domain dictionary terms)
        if not is_domain and not flag.startswith(allowed_pos_prefixes):
            continue
        if low not in display_form or (w.isupper() and not display_form[low].isupper()):
            display_form[low] = w
        domain_bonus = 1.65 if is_domain else (1.25 if 3 <= len(w) <= 7 else 1.0)
        scores[low] = scores.get(low, 0.0) + domain_bonus

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return [display_form[k] for k, _ in ranked[:top_k]]


def compute_local_embedding(text: str, dim: int = 128) -> List[float]:
    """
    Deterministic lightweight local feature-hashed dense vector (pure CPU, zero external API).
    Uses real Chinese word tokens from jieba so semantic hashing stays aligned with real words.
    """
    vec = [0.0] * dim
    tokens = tokenize_zh(text)
    if not tokens:
        return vec
    counts = Counter(tokens)
    for tok, cnt in counts.items():
        h = hashlib.md5(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        weight = (1.5 if len(tok) >= 2 else 0.7) * (1.0 + math.log(cnt))
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 5) for v in vec]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, (dot / (na * nb) + 1.0) / 2.0))


def bm25_scores(query: str, documents: List[str], k1: float = 1.5, b: float = 0.75) -> List[float]:
    if not documents:
        return []
    q_tokens = tokenize_zh(query)
    if not q_tokens:
        return [0.0] * len(documents)

    doc_tokens_list = [tokenize_zh(d) for d in documents]
    n_docs = len(doc_tokens_list)
    avgdl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)

    df: Dict[str, int] = {}
    for dt in doc_tokens_list:
        for term in set(dt):
            df[term] = df.get(term, 0) + 1

    scores: List[float] = []
    for dt in doc_tokens_list:
        tf = Counter(dt)
        dl = len(dt) or 1
        s = 0.0
        for qt in set(q_tokens):
            freq = tf.get(qt, 0)
            if freq == 0:
                continue
            n_q = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            denom = freq + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
            s += idf * (freq * (k1 + 1.0) / denom)
        scores.append(s)

    max_s = max(scores) if scores else 0.0
    if max_s > 0:
        scores = [s / max_s for s in scores]
    return scores


def hybrid_rank(
    query: str,
    documents: List[str],
    doc_embeddings: List[List[float]] | None = None,
    query_embedding: List[float] | None = None,
    keywords: List[str] | None = None,
    top_k: int = 4,
) -> List[Tuple[int, float]]:
    """
    Hybrid retrieval combining BM25 lexical matching + dense vector cosine similarity + exact keyword boost.
    Supports both real semantic embeddings (Ollama bge-m3 / external API, e.g. 1024-dim) and local hash fallback.
    """
    if not documents:
        return []
    lex = bm25_scores(query, documents)
    q_emb = query_embedding if query_embedding else compute_local_embedding(query)
    if doc_embeddings is None:
        doc_embeddings = [compute_local_embedding(d) for d in documents]

    # When using real high-dim semantic embeddings (>=256d), weight semantic similarity higher!
    is_real_semantic = len(q_emb) >= 256
    w_vec = 0.58 if is_real_semantic else 0.33
    w_lex = 0.32 if is_real_semantic else 0.52

    results: List[Tuple[int, float]] = []
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]

    for i, doc in enumerate(documents):
        d_emb = doc_embeddings[i] if i < len(doc_embeddings) else []
        vec_sim = cosine_similarity(q_emb, d_emb) if (d_emb and len(d_emb) == len(q_emb)) else 0.0
        doc_lower = doc.lower()
        kw_hits = sum(1 for kw in kw_list if kw in doc_lower)
        kw_boost = min(0.30, kw_hits * 0.12) if kw_list else 0.0
        score = w_lex * lex[i] + w_vec * vec_sim + kw_boost
        results.append((i, round(min(1.0, score), 4)))

    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_k]
