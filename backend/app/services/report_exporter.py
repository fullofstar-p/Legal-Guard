import csv
from datetime import datetime
import html
import io
import json
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

from app.models import AuditFinding, AuditTask, DocumentBlock
from app.services.desensitizer import restore_text
from app.services.docx_xml import (
    create_desensitized_docx,
    create_desensitized_pptx,
    create_desensitized_xlsx,
    desensitize_xml_bytes,
    inject_native_comments,
    write_simple_docx,
)
from app.services.office_converter import convert_doc_to_docx_lossless

_STATUS_LABEL = {
    "COMPLIANT": "合规",
    "NON_COMPLIANT": "不合规",
    "MISSING": "条款缺失",
    "UNCERTAIN": "存疑待核",
}
_SEV_LABEL = {
    "HIGH": "高风险·红线",
    "MEDIUM": "中风险",
    "LOW": "低风险",
}

_GENERIC_SECTION_NAMES = {"", "文档开头", "正文", "幻灯片首页", "文档页眉", "文档页脚"}
_SINGLE_TAG_RE = re.compile(r"\[?B(\d{3,4})\]?", re.IGNORECASE)
# Fix LLM range typos where the second tag omits 'B', e.g. "[B059]-[062]" or "B059-062"
_RANGE_TYPO_RE = re.compile(r"(\[?B\d{3,4}\]?\s*[-–—~至]\s*\[?)(\d{3,4})(\]?)", re.IGNORECASE)
# Stray structural markup placeholders occasionally emitted by LLMs (e.g. "[List]", "[Table]")
_STRAY_LLM_MARKER_RE = re.compile(
    r"\[(?:List|Table|Section|Clause|Para|Paragraph|Block|Item|Header|Footer|Chart|Figure|Appendix)\]",
    re.IGNORECASE,
)
_QUOTE_PREFIX_TAG_RE = re.compile(
    r"^\s*\[?B\d{3,4}\]?\s*(?:[（(]\s*章节[：:]\s*[^）)]+[）)]\s*)?[:：]?\s*",
    re.IGNORECASE,
)
_TAG_UNIT = r"(?:(?:第|段落|附?表|表格)\s*)?\[?B\d{3,4}\]?(?:\s*(?:段落|段))?"
_TAG_SEP = r"(?:\s*(?:[、,，/和及与至\-–—~]|(?:以及|及|和|与)?(?:附?表|表格))\s*|\s*)"
_PAREN_TAGS_RE = re.compile(
    rf"[（(]\s*(?:(?:详?见|参见|见|如|位于|在)\s*)?{_TAG_UNIT}(?:{_TAG_SEP}{_TAG_UNIT})*\s*[）)]",
    re.IGNORECASE,
)
_INLINE_TAGS_RE = re.compile(
    rf"{_TAG_UNIT}(?:{_TAG_SEP}{_TAG_UNIT})*",
    re.IGNORECASE,
)


def build_block_tag_section_map(blocks: Optional[List[DocumentBlock]]) -> Dict[str, str]:
    """
    Reconstructs the exact `B001 -> 真实章节名` mapping matching `audit_engine.py`'s
    full-document batch prompt numbering.
    """
    if not blocks:
        return {}
    ordered = sorted(blocks, key=lambda b: b.order_index)
    substantive = [b for b in ordered if b.block_type not in {"heading", "header", "footer"}] or ordered
    tag_map: Dict[str, str] = {}
    for idx, b in enumerate(substantive, start=1):
        sec = (b.section_path or "").strip()
        if sec in _GENERIC_SECTION_NAMES:
            sec = ""
        elif len(sec) > 28:
            sec = sec[:28].rstrip() + "…"
        tag_map[f"B{idx:03d}"] = sec
    return tag_map


def clean_internal_block_tags(
    text: str,
    tag_to_section: Optional[Dict[str, str]] = None,
    *,
    is_quote: bool = False,
) -> str:
    """
    Replaces internal LLM anchor IDs (`B001`, `[B003]`, `[B059]-[062]`, `[B007][B054]`,
    `（见[B007][B054]及表[B009]）`) with human-readable document section names (or cleanly
    removes them when no section title exists) and strips stray LLM structural markers
    like `[List]` / `[Table]`.
    """
    if not text:
        return text

    out = _STRAY_LLM_MARKER_RE.sub("", text)
    if not _SINGLE_TAG_RE.search(out):
        return out.strip()

    if is_quote:
        return _QUOTE_PREFIX_TAG_RE.sub("", out).strip()

    # Normalize range typos like "[B059]-[062]" -> "[B059]-[B062]"
    out = _RANGE_TYPO_RE.sub(r"\1B\2\3", out)
    tmap = tag_to_section or {}

    def _resolve_sections(span: str) -> List[str]:
        seen: List[str] = []
        for m in _SINGLE_TAG_RE.finditer(span):
            tag = f"B{int(m.group(1)):03d}"
            sec = tmap.get(tag, "")
            if sec and sec not in seen:
                seen.append(sec)
        return seen

    def _format_secs(secs: List[str]) -> str:
        if len(secs) > 3:
            return "、".join(f"「{s}」" for s in secs[:3]) + "等"
        return "、".join(f"「{s}」" for s in secs)

    def _replace_paren(m: re.Match) -> str:
        raw = m.group(0)
        secs = _resolve_sections(raw)
        if not secs:
            return ""
        joined = _format_secs(secs)
        has_see = any(k in raw for k in ("详见", "参见", "见", "如"))
        return f"（见{joined}）" if has_see else f"（{joined}）"

    def _replace_inline(m: re.Match) -> str:
        raw = m.group(0)
        secs = _resolve_sections(raw)
        if secs:
            return _format_secs(secs)
        if "表" in raw:
            return "相关表格"
        if "段" in raw or raw.startswith("第"):
            return "相关段落"
        return "相关条款"

    out = _PAREN_TAGS_RE.sub(_replace_paren, out)
    out = _INLINE_TAGS_RE.sub(_replace_inline, out)
    # Clean minor phrasing artifacts after tag removal/replacement
    out = re.sub(r"(?:详?见|参见)\s*(?=[，,。；;：:\s]|$)", "", out)
    out = re.sub(r"「([^」]+)」\s*(?:段落|段)(?!落)", r"「\1」", out)
    out = re.sub(r"(?:相关条款|相关段落)(?:\s*[、,，及和与]?\s*(?:相关条款|相关段落))+", "相关条款", out)
    out = re.sub(r"[（(]\s*[）)]", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def _format_finding_text(
    text: str,
    mapping: Dict[str, str],
    tag_to_section: Optional[Dict[str, str]] = None,
    *,
    is_quote: bool = False,
) -> str:
    return clean_internal_block_tags(
        restore_text(text, mapping),
        tag_to_section,
        is_quote=is_quote,
    )


def export_annotated_docx(
    task: AuditTask,
    blocks: List[DocumentBlock],
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    output_path: Path,
    only_accepted: bool = False,
) -> Path:
    """
    Injects native Word OpenXML Comments directly into a copy of the original `.docx` file
    (or losslessly converted `.doc` -> `.docx`), preserving 100% of original typography,
    tables, headers, footers, and layout.
    """
    src = Path(task.file_path)
    ext = src.suffix.lower()
    if not src.exists() or ext not in {".docx", ".doc"}:
        raise ValueError("仅支持对原始上传的 .doc / .docx Word 文档回写原生批注")

    target_docx = src
    if ext == ".doc":
        cache_docx = output_path.parent / f"{task.id}_source_converted.docx"
        if not convert_doc_to_docx_lossless(src, cache_docx, cache_path=cache_docx):
            raise ValueError("当前服务器未检测到 WPS/Word/LibreOffice，无法将老版 .doc 无损转换为带批注 .docx")
        target_docx = cache_docx

    block_by_id = {b.id: b for b in blocks}
    tag_to_section = build_block_tag_section_map(blocks)
    if only_accepted:
        actionable = [
            f
            for f in findings
            if f.human_review_status == "ACCEPTED"
            and (f.human_override_status or f.status) in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"}
        ]
        if not actionable:
            raise ValueError("当前尚未采纳任何修改建议，请先点击「采纳建议」或导出全部风险批注")
    else:
        actionable = [
            f
            for f in findings
            if f.human_review_status != "FALSE_POSITIVE"
            and (f.human_override_status or f.status) in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"}
        ]

    comments_payload: List[Tuple[Optional[str], str, List[str]]] = []
    for finding in actionable:
        eff_status = finding.human_override_status or finding.status
        conf_pct = int(round(finding.confidence_score * 100))
        restored_quote = _format_finding_text(finding.quoted_text, mapping, tag_to_section, is_quote=True)
        restored_analysis = _format_finding_text(finding.analysis, mapping, tag_to_section)
        restored_suggestion = _format_finding_text(finding.suggestion, mapping, tag_to_section)
        restored_verifier = _format_finding_text(finding.verifier_notes, mapping, tag_to_section)

        accepted_tag = " · 已采纳" if finding.human_review_status == "ACCEPTED" else ""
        lines = [
            f"【{_STATUS_LABEL.get(eff_status, eff_status)} | {_SEV_LABEL.get(finding.severity, finding.severity)} | 置信度 {conf_pct}%{accepted_tag}】",
            f"规则：{finding.rule_code} {finding.rule_title}",
        ]
        if finding.owner_department:
            lines.append(f"归口部门：{finding.owner_department}")
        if finding.source_citation:
            lines.append(f"义务溯源：{finding.source_citation}")
        lines.extend(
            [
                f"风险分析：{restored_analysis}",
                f"修改建议：{restored_suggestion}",
            ]
        )
        if restored_verifier:
            lines.append(f"二次复核：{restored_verifier}")

        blk = block_by_id.get(finding.block_id) if finding.block_id else None
        xpath = blk.xml_xpath if blk else None
        comments_payload.append((xpath, restored_quote, lines))

    return inject_native_comments(target_docx, output_path, comments_payload, author="法智合规 AI")


def _parse_table_lines(table_text: str) -> List[List[str]]:
    rows: List[List[str]] = []
    for raw_line in (table_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Skip Markdown header separator lines like "| --- | --- |"
        if all(ch in "|-: \t" for ch in line):
            continue
        if line.startswith("|") and line.endswith("|"):
            line = line[1:-1]
        cells = [c.strip() for c in line.split("|")]
        if any(cells):
            rows.append(cells)
    if not rows:
        return []
    col_count = max(len(r) for r in rows)
    return [r + [""] * (col_count - len(r)) for r in rows]


def _extract_active_replacements(entities: List[dict]) -> List[Tuple[str, str]]:
    return [
        (str(e.get("original", "")), str(e.get("placeholder", "")))
        for e in entities
        if e.get("enabled", True) and e.get("original") and e.get("placeholder")
    ]


def _replace_plain_text(raw: str, replacements: List[Tuple[str, str]]) -> str:
    ordered = sorted(
        [(o, p) for o, p in replacements if o and p and o != p],
        key=lambda x: len(x[0]),
        reverse=True,
    )
    if not ordered or not raw:
        return raw
    rep_map = {o: p for o, p in ordered}
    pat = re.compile("|".join(re.escape(o) for o, _ in ordered))
    return pat.sub(lambda m: rep_map[m.group(0)], raw)


def _build_structured_desensitized_docx(
    task: AuditTask,
    blocks: List[DocumentBlock],
    output_path: Path,
) -> Path:
    elements: List[Tuple[str, object]] = []
    elements.append(("title", f"{Path(task.file_name).stem}（脱敏版）"))
    for blk in sorted(blocks, key=lambda b: b.order_index):
        txt = (blk.desensitized_text or "").strip()
        if not txt:
            continue
        if blk.block_type == "heading":
            elements.append(("h1", txt))
        elif blk.block_type == "table":
            rows = _parse_table_lines(txt)
            if rows:
                elements.append(("table", rows))
            else:
                elements.append(("p", txt))
        else:
            elements.append(("p", txt))
    return write_simple_docx(output_path, elements)


def export_desensitized_docx(
    task: AuditTask,
    blocks: List[DocumentBlock],
    entities: List[dict],
    output_path: Path,
) -> Tuple[Path, bool]:
    """
    Exports the desensitized document as a `.docx` file while preserving 100% of original
    fonts, styles, tables, headers, footers, images, and layout whenever possible:
      - `.docx`: surgical byte-preserving OpenXML replacement directly on the original file.
      - `.doc`: lossless conversion via local WPS/LibreOffice/Word (or direct copy for
        disguised `.docx`), cached per task, followed by surgical byte-preserving replacement.
      - Fallback (`.pdf` or `.doc` on headless machines without Office/LibreOffice): clean
        structured `.docx` from desensitized blocks.

    Returns `(output_path, format_preserved)`.
    """
    src = Path(task.file_path)
    active_replacements = _extract_active_replacements(entities)

    if src.exists() and src.suffix.lower() == ".docx":
        return create_desensitized_docx(src, output_path, active_replacements), True

    if src.exists() and src.suffix.lower() == ".doc":
        cache_docx = output_path.parent / f"{task.id}_source_converted.docx"
        if convert_doc_to_docx_lossless(src, cache_docx, cache_path=cache_docx):
            return create_desensitized_docx(cache_docx, output_path, active_replacements), True

    return _build_structured_desensitized_docx(task, blocks, output_path), False


def export_desensitized_native(
    task: AuditTask,
    blocks: List[DocumentBlock],
    entities: List[dict],
    exports_dir: Path,
) -> Tuple[Path, str, str, bool]:
    """
    Exports the desensitized document in its ORIGINAL format whenever supported,
    preserving 100% of fonts, layout, styles, tables, headers, footers, slides, or sheets:
      - `.docx` -> `{stem}_脱敏版.docx` (surgical byte-preserving OpenXML)
      - `.doc`  -> `{stem}_脱敏版.docx` (lossless WPS/LibreOffice/Word -> surgical OpenXML)
                   or `{stem}_脱敏版.doc` (Word 2003 XML surgical replacement)
      - `.pptx` -> `{stem}_脱敏版.pptx` (surgical byte-preserving OpenXML slides/notes/charts)
      - `.xlsx` -> `{stem}_脱敏版.xlsx` (surgical byte-preserving OpenXML sheets/styles/formulas)
      - `.txt` / `.md` -> `{stem}_脱敏版{ext}` (verbatim whitespace & Markdown preservation)
      - `.pdf`  -> `{stem}_脱敏版.docx` (structured fallback)

    Returns `(output_path, download_filename, media_type, format_preserved)`.
    """
    exports_dir.mkdir(parents=True, exist_ok=True)
    src = Path(task.file_path)
    ext = (task.file_ext or src.suffix or ".docx").lower()
    stem = Path(task.file_name).stem
    active_replacements = _extract_active_replacements(entities)

    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    pptx_mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    if src.exists() and ext == ".docx":
        out = exports_dir / f"{task.id}_desensitized.docx"
        create_desensitized_docx(src, out, active_replacements)
        return out, f"{stem}_脱敏版.docx", docx_mime, True

    if src.exists() and ext == ".doc":
        cache_docx = exports_dir / f"{task.id}_source_converted.docx"
        if convert_doc_to_docx_lossless(src, cache_docx, cache_path=cache_docx):
            out = exports_dir / f"{task.id}_desensitized.docx"
            create_desensitized_docx(cache_docx, out, active_replacements)
            return out, f"{stem}_脱敏版.docx", docx_mime, True

        # Pure-Python lossless fallback for Word 2003 XML saved as `.doc`
        raw_head = src.read_bytes()[:2048]
        if b"<w:wordDocument" in raw_head or b"word/2003/wordml" in raw_head:
            out = exports_dir / f"{task.id}_desensitized.doc"
            new_bytes, _ = desensitize_xml_bytes(
                src.read_bytes(), active_replacements, [("w:p", "w:t", True)]
            )
            out.write_bytes(new_bytes)
            return out, f"{stem}_脱敏版.doc", "application/msword", True

        out = exports_dir / f"{task.id}_desensitized.docx"
        _build_structured_desensitized_docx(task, blocks, out)
        return out, f"{stem}_脱敏版.docx", docx_mime, False

    if src.exists() and ext == ".pptx":
        out = exports_dir / f"{task.id}_desensitized.pptx"
        create_desensitized_pptx(src, out, active_replacements)
        return out, f"{stem}_脱敏版.pptx", pptx_mime, True

    if src.exists() and ext == ".xlsx":
        out = exports_dir / f"{task.id}_desensitized.xlsx"
        create_desensitized_xlsx(src, out, active_replacements)
        return out, f"{stem}_脱敏版.xlsx", xlsx_mime, True

    if src.exists() and ext in {".txt", ".md"}:
        out = exports_dir / f"{task.id}_desensitized{ext}"
        raw_text = src.read_text(encoding="utf-8", errors="ignore")
        out.write_text(_replace_plain_text(raw_text, active_replacements), encoding="utf-8")
        mime = "text/markdown; charset=utf-8" if ext == ".md" else "text/plain; charset=utf-8"
        return out, f"{stem}_脱敏版{ext}", mime, True

    out = exports_dir / f"{task.id}_desensitized.docx"
    _build_structured_desensitized_docx(task, blocks, out)
    return out, f"{stem}_脱敏版.docx", docx_mime, False


def export_desensitized_text(
    task: AuditTask,
    blocks: List[DocumentBlock],
) -> bytes:
    """Exports the desensitized document as a clean UTF-8 plain text file."""
    lines: List[str] = []
    for blk in sorted(blocks, key=lambda b: b.order_index):
        txt = (blk.desensitized_text or "").strip()
        if not txt:
            continue
        lines.append(txt)
    content = "\n\n".join(lines) + "\n"
    return content.encode("utf-8")


def _filter_findings_by_scope(
    findings: List[AuditFinding], only_accepted: bool
) -> List[AuditFinding]:
    if not only_accepted:
        return findings
    accepted = [
        f
        for f in findings
        if f.human_review_status == "ACCEPTED"
        and (f.human_override_status or f.status) in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"}
    ]
    if not accepted:
        raise ValueError("当前尚未采纳任何修改建议，请先在审阅台点击「采纳建议」后再按仅已采纳范围导出")
    return accepted


def export_summary_report_docx(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    output_path: Path,
    blocks: Optional[List[DocumentBlock]] = None,
    only_accepted: bool = False,
) -> Path:
    """Generates a structured, executive-ready Word Compliance Audit Report with restored real entities."""
    scoped_findings = _filter_findings_by_scope(findings, only_accepted)
    tag_to_section = build_block_tag_section_map(blocks)
    title_suffix = "（仅已采纳意见）" if only_accepted else ""
    elements: List[Tuple[str, object]] = []
    elements.append(("title", f"合规审查报告{title_suffix}：{task.file_name}"))
    elements.append(
        (
            "p",
            f"文档类型：{task.doc_type}  |  我方立场：{task.party_stance}  |  "
            f"导出范围：{'仅已采纳修改意见（共 ' + str(len(scoped_findings)) + ' 项）' if only_accepted else '全部有效审查结论'}  |  "
            f"审查模式：{'本地演示推理模式' if task.used_demo_mode else '外部商业大模型双引擎 + Verifier复核'}  |  "
            f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        )
    )

    counts = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MISSING": 0, "UNCERTAIN": 0}
    high_risk = 0
    low_conf = 0
    for f in scoped_findings:
        if f.human_review_status == "FALSE_POSITIVE":
            continue
        st = f.human_override_status or f.status
        counts[st] = counts.get(st, 0) + 1
        if st != "COMPLIANT" and f.severity == "HIGH":
            high_risk += 1
        if f.confidence_score < 0.65:
            low_conf += 1

    elements.append(("h1", "一、审查结论概览"))
    elements.append(
        (
            "table",
            [
                ["审查总项数", "合规项", "不合规项", "必备条款缺失", "存疑待核", "高风险 / 低置信"],
                [
                    str(sum(counts.values())),
                    str(counts["COMPLIANT"]),
                    str(counts["NON_COMPLIANT"]),
                    str(counts["MISSING"]),
                    str(counts["UNCERTAIN"]),
                    f"{high_risk} 高风险 / {low_conf} 低置信",
                ],
            ],
        )
    )

    elements.append(("h1", "二、重点风险与待整改项明细（已本地还原真实主体）"))
    risk_items = [
        f
        for f in scoped_findings
        if f.human_review_status != "FALSE_POSITIVE"
        and (f.human_override_status or f.status) != "COMPLIANT"
    ]
    sev_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    risk_items.sort(key=lambda x: (sev_order.get(x.severity, 3), x.confidence_score))

    if not risk_items:
        elements.append(("p", "未发现不合规、缺失或存疑条款。"))
    else:
        for idx, f in enumerate(risk_items, start=1):
            st = f.human_override_status or f.status
            conf_pct = int(round(f.confidence_score * 100))
            bd = {}
            try:
                bd = json.loads(f.confidence_breakdown_json or "{}")
            except Exception:
                bd = {}
            tags = " · ".join(bd.get("summary_tags", []))

            elements.append(
                (
                    "h2",
                    f"{idx}. [{_STATUS_LABEL.get(st, st)} / {_SEV_LABEL.get(f.severity, f.severity)}] "
                    f"{f.rule_code} {f.rule_title}（置信度 {conf_pct}%）",
                )
            )
            elements.append(("kv", ("置信度依据：", tags or "多维综合评定")))
            if f.owner_department:
                elements.append(("kv", ("归口部门：", f.owner_department)))
            if f.source_citation:
                elements.append(("kv", ("义务溯源：", f.source_citation)))
            if f.quoted_text:
                elements.append(("kv", ("合同原文摘录：", _format_finding_text(f.quoted_text, mapping, tag_to_section, is_quote=True))))
            elements.append(("kv", ("合规风险分析：", _format_finding_text(f.analysis, mapping, tag_to_section))))
            elements.append(("kv", ("建议修改方案：", _format_finding_text(f.suggestion, mapping, tag_to_section))))
            if f.verifier_notes:
                elements.append(("kv", (f"二次复核意见（{f.verifier_verdict}）：", _format_finding_text(f.verifier_notes, mapping, tag_to_section))))

    elements.append(("h1", "三、已核查合规项清单"))
    compliant_items = [
        f
        for f in scoped_findings
        if f.human_review_status != "FALSE_POSITIVE"
        and (f.human_override_status or f.status) == "COMPLIANT"
    ]
    if not compliant_items:
        elements.append(("p", "无。"))
    else:
        rows = [["规则编号", "审查项", "归口部门", "置信度", "核查说明"]]
        for f in compliant_items:
            rows.append(
                [
                    f.rule_code,
                    f.rule_title,
                    f.owner_department or "-",
                    f"{int(round(f.confidence_score * 100))}%",
                    _format_finding_text(f.analysis, mapping, tag_to_section),
                ]
            )
        elements.append(("table", rows))

    return write_simple_docx(output_path, elements)


def export_findings_csv(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    blocks: Optional[List[DocumentBlock]] = None,
    only_accepted: bool = False,
) -> bytes:
    """Exports findings as UTF-8 BOM CSV (opens cleanly in Microsoft Excel without garbled Chinese)."""
    scoped_findings = _filter_findings_by_scope(findings, only_accepted)
    tag_to_section = build_block_tag_section_map(blocks)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "规则编号",
            "审查项",
            "归口部门",
            "义务溯源",
            "引擎来源",
            "最终结论",
            "风险等级",
            "置信度(%)",
            "置信度依据",
            "合同原文摘录（已还原）",
            "合规风险分析",
            "修改建议",
            "二次复核结论",
            "二次复核说明",
            "人工复核状态",
            "人工备注",
        ]
    )
    sev_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    st_order = {"NON_COMPLIANT": 0, "MISSING": 1, "UNCERTAIN": 2, "COMPLIANT": 3}
    sorted_findings = sorted(
        scoped_findings,
        key=lambda f: (
            st_order.get(f.human_override_status or f.status, 4),
            sev_order.get(f.severity, 3),
            f.confidence_score,
        ),
    )

    for f in sorted_findings:
        eff_st = f.human_override_status or f.status
        try:
            bd = json.loads(f.confidence_breakdown_json or "{}")
            tags = " / ".join(bd.get("summary_tags", []))
        except Exception:
            tags = ""
        writer.writerow(
            [
                f.rule_code,
                f.rule_title,
                f.owner_department or "",
                f.source_citation or "",
                "Checklist" if f.engine_source == "CHECKLIST" else "RAG兜底",
                _STATUS_LABEL.get(eff_st, eff_st),
                _SEV_LABEL.get(f.severity, f.severity),
                int(round(f.confidence_score * 100)),
                tags,
                _format_finding_text(f.quoted_text, mapping, tag_to_section, is_quote=True),
                _format_finding_text(f.analysis, mapping, tag_to_section),
                _format_finding_text(f.suggestion, mapping, tag_to_section),
                f.verifier_verdict,
                _format_finding_text(f.verifier_notes, mapping, tag_to_section),
                f.human_review_status,
                f.human_notes or "",
            ]
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_printable_html_report(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    blocks: Optional[List[DocumentBlock]] = None,
    only_accepted: bool = False,
) -> str:
    """
    Generates an executive A4-formatted HTML Compliance Report with @media print CSS
    and one-click Save-as-PDF button (crisp native CJK typography, zero server font issues).
    """
    scoped_findings = _filter_findings_by_scope(findings, only_accepted)
    tag_to_section = build_block_tag_section_map(blocks)
    esc = html.escape
    counts = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MISSING": 0, "UNCERTAIN": 0}
    high_risk = 0
    low_conf = 0
    active_findings = [f for f in scoped_findings if f.human_review_status != "FALSE_POSITIVE"]

    for f in active_findings:
        st = f.human_override_status or f.status
        counts[st] = counts.get(st, 0) + 1
        if st != "COMPLIANT" and f.severity == "HIGH":
            high_risk += 1
        if f.confidence_score < 0.65:
            low_conf += 1

    sev_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    risk_items = sorted(
        [f for f in active_findings if (f.human_override_status or f.status) != "COMPLIANT"],
        key=lambda x: (sev_order.get(x.severity, 3), x.confidence_score),
    )
    compliant_items = [
        f for f in active_findings if (f.human_override_status or f.status) == "COMPLIANT"
    ]

    risk_cards_html = []
    for idx, f in enumerate(risk_items, start=1):
        st = f.human_override_status or f.status
        conf_pct = int(round(f.confidence_score * 100))
        try:
            bd = json.loads(f.confidence_breakdown_json or "{}")
            tags = " · ".join(bd.get("summary_tags", []))
        except Exception:
            tags = ""

        badge_cls = (
            "badge-rose"
            if st == "NON_COMPLIANT"
            else "badge-orange"
            if st == "MISSING"
            else "badge-amber"
        )
        quote_html = ""
        if f.quoted_text:
            quote_html = f'<div class="field"><span class="label">原文摘录：</span><span class="quote">{esc(_format_finding_text(f.quoted_text, mapping, tag_to_section, is_quote=True))}</span></div>'
        verifier_html = ""
        if f.verifier_notes:
            verifier_html = f'<div class="field verifier"><span class="label">二次复核（{esc(f.verifier_verdict)}）：</span>{esc(_format_finding_text(f.verifier_notes, mapping, tag_to_section))}</div>'

        dept_badge = (
            f'<span class="badge" style="background:#e0e7ff;color:#3730a3;">归口：{esc(f.owner_department)}</span>'
            if f.owner_department
            else ""
        )
        source_html = (
            f'<div class="field"><span class="label">义务溯源：</span>{esc(f.source_citation)}</div>'
            if f.source_citation
            else ""
        )

        risk_cards_html.append(
            f"""
            <div class="finding-card">
              <div class="finding-head">
                <div>
                  <span class="badge {badge_cls}">{esc(_STATUS_LABEL.get(st, st))}</span>
                  <span class="badge badge-dark">{esc(_SEV_LABEL.get(f.severity, f.severity))}</span>
                  {dept_badge}
                  <strong>{idx}. {esc(f.rule_code)} {esc(f.rule_title)}</strong>
                </div>
                <span class="conf">置信度 {conf_pct}%</span>
              </div>
              <div class="tags">置信度依据：{esc(tags or '多维综合评定')}</div>
              {source_html}
              {quote_html}
              <div class="field"><span class="label">风险分析：</span>{esc(_format_finding_text(f.analysis, mapping, tag_to_section))}</div>
              <div class="field suggestion"><span class="label">修改建议：</span>{esc(_format_finding_text(f.suggestion, mapping, tag_to_section))}</div>
              {verifier_html}
            </div>
            """
        )

    compliant_rows = "".join(
        f"<tr><td>{esc(f.rule_code)}</td><td>{esc(f.rule_title)}</td>"
        f"<td>{int(round(f.confidence_score * 100))}%</td>"
        f"<td>{esc(_format_finding_text(f.analysis, mapping, tag_to_section))}</td></tr>"
        for f in compliant_items
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>合规审查报告 - {esc(task.file_name)}</title>
  <style>
    @page {{ size: A4; margin: 16mm 14mm; }}
    * {{ box-sizing: border-box; }}
    body {{
      font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
      color: #0f172a; background: #f1f5f9; margin: 0; padding: 24px; line-height: 1.6;
    }}
    .sheet {{
      max-width: 840px; margin: 0 auto; background: #fff; padding: 36px 42px;
      border-radius: 12px; box-shadow: 0 8px 30px rgba(15,23,42,0.08);
    }}
    .toolbar {{
      max-width: 840px; margin: 0 auto 14px; display: flex; justify-content: space-between; align-items: center;
    }}
    .btn-print {{
      background: #2563eb; color: #fff; border: none; padding: 9px 18px; border-radius: 8px;
      font-size: 13px; font-weight: 600; cursor: pointer;
    }}
    .btn-print:hover {{ background: #1d4ed8; }}
    .header {{ border-bottom: 2px solid #0f172a; padding-bottom: 14px; margin-bottom: 20px; }}
    .brand {{ font-size: 12px; color: #2563eb; font-weight: 700; letter-spacing: 0.5px; }}
    h1 {{ font-size: 22px; margin: 6px 0 8px; }}
    .meta {{ font-size: 12px; color: #475569; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin: 18px 0 24px; }}
    .kpi {{ border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; text-align: center; background: #f8fafc; }}
    .kpi-num {{ font-size: 20px; font-weight: 800; }}
    .kpi-lbl {{ font-size: 11px; color: #64748b; margin-top: 2px; }}
    h2 {{ font-size: 15px; border-left: 4px solid #2563eb; padding-left: 10px; margin: 24px 0 12px; }}
    .finding-card {{
      border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px 14px; margin-bottom: 12px;
      page-break-inside: avoid;
    }}
    .finding-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 13px; }}
    .badge {{ display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 600; margin-right: 4px; }}
    .badge-rose {{ background: #ffe4e6; color: #be123c; }}
    .badge-orange {{ background: #ffedd5; color: #c2410c; }}
    .badge-amber {{ background: #fef3c7; color: #b45309; }}
    .badge-dark {{ background: #1e293b; color: #fff; }}
    .conf {{ font-size: 12px; font-weight: 700; color: #0f172a; white-space: nowrap; }}
    .tags {{ font-size: 11px; color: #64748b; margin: 5px 0 8px; }}
    .field {{ font-size: 12.5px; margin: 4px 0; }}
    .label {{ font-weight: 700; color: #334155; }}
    .quote {{ background: #fff1f2; padding: 1px 4px; border-radius: 3px; }}
    .suggestion {{ background: #eff6ff; padding: 6px 8px; border-radius: 6px; margin-top: 6px; }}
    .verifier {{ background: #f8fafc; padding: 5px 8px; border-radius: 6px; color: #475569; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 7px 9px; text-align: left; vertical-align: top; }}
    th {{ background: #f1f5f9; font-weight: 700; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .toolbar {{ display: none !important; }}
      .sheet {{ box-shadow: none; padding: 0; max-width: none; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <span style="font-size:12px;color:#475569;">法智合规 LegalGuard · A4 排版级 PDF 报告预览（真实实体已在本地还原）</span>
    <button class="btn-print" onclick="window.print()">打印 / 另存为 PDF</button>
  </div>
  <div class="sheet">
    <div class="header">
      <div class="brand">法智合规 LEGALGUARD · 企业合同与方案 AI 合规审查报告</div>
      <h1>{esc(task.file_name)}{'（仅已采纳意见）' if only_accepted else ''}</h1>
      <div class="meta">
        文档类型：{esc(task.doc_type)} &nbsp;|&nbsp; 我方立场：{esc(task.party_stance)} &nbsp;|&nbsp;
        导出范围：{'仅已采纳修改建议' if only_accepted else '全部有效审查结论'} &nbsp;|&nbsp;
        审查模式：{'本地演示引擎' if task.used_demo_mode else '外部商业大模型双引擎 + Verifier 复核'} &nbsp;|&nbsp;
        生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi"><div class="kpi-num" style="color:#059669">{counts['COMPLIANT']}</div><div class="kpi-lbl">合规项</div></div>
      <div class="kpi"><div class="kpi-num" style="color:#e11d48">{counts['NON_COMPLIANT']}</div><div class="kpi-lbl">不合规项</div></div>
      <div class="kpi"><div class="kpi-num" style="color:#ea580c">{counts['MISSING']}</div><div class="kpi-lbl">必备条款缺失</div></div>
      <div class="kpi"><div class="kpi-num" style="color:#d97706">{counts['UNCERTAIN']}</div><div class="kpi-lbl">存疑待核</div></div>
      <div class="kpi"><div class="kpi-num" style="color:#0f172a">{high_risk} / {low_conf}</div><div class="kpi-lbl">高风险 / 低置信</div></div>
    </div>

    <h2>一、重点风险与待整改项明细（共 {len(risk_items)} 项）</h2>
    {''.join(risk_cards_html) or '<p style="font-size:13px;color:#64748b;">未发现不合规、缺失或存疑项。</p>'}

    <h2>二、已核查合规项清单（共 {len(compliant_items)} 项）</h2>
    {'<table><thead><tr><th style="width:90px">规则编号</th><th style="width:170px">审查项</th><th style="width:65px">置信度</th><th>核查说明</th></tr></thead><tbody>' + compliant_rows + '</tbody></table>' if compliant_items else '<p style="font-size:13px;color:#64748b;">无。</p>'}
  </div>
</body>
</html>"""
