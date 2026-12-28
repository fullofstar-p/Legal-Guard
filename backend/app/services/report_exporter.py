from datetime import datetime
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.models import AuditFinding, AuditTask, DocumentBlock
from app.services.desensitizer import restore_text
from app.services.docx_xml import inject_native_comments, write_simple_docx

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


def export_annotated_docx(
    task: AuditTask,
    blocks: List[DocumentBlock],
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    output_path: Path,
) -> Path:
    """
    Injects native Word OpenXML Comments directly into a copy of the original .docx file,
    preserving 100% of original typography, tables, and layout.
    """
    src = Path(task.file_path)
    if not src.exists() or src.suffix.lower() != ".docx":
        raise ValueError("仅支持对原始上传的 .docx Word 文档回写原生批注")

    block_by_id = {b.id: b for b in blocks}
    actionable = [
        f
        for f in findings
        if f.human_review_status != "FALSE_POSITIVE"
        and (f.human_override_status or f.status) in {"NON_COMPLIANT", "MISSING", "UNCERTAIN"}
    ]

    comments_payload: List[Tuple[Optional[str], List[str]]] = []
    for finding in actionable:
        eff_status = finding.human_override_status or finding.status
        conf_pct = int(round(finding.confidence_score * 100))
        restored_analysis = restore_text(finding.analysis, mapping)
        restored_suggestion = restore_text(finding.suggestion, mapping)
        restored_verifier = restore_text(finding.verifier_notes, mapping)

        lines = [
            f"【{_STATUS_LABEL.get(eff_status, eff_status)} | {_SEV_LABEL.get(finding.severity, finding.severity)} | 置信度 {conf_pct}%】",
            f"规则：{finding.rule_code} {finding.rule_title}",
            f"风险分析：{restored_analysis}",
            f"修改建议：{restored_suggestion}",
        ]
        if restored_verifier:
            lines.append(f"二次复核：{restored_verifier}")

        blk = block_by_id.get(finding.block_id) if finding.block_id else None
        xpath = blk.xml_xpath if blk else None
        comments_payload.append((xpath, lines))

    return inject_native_comments(src, output_path, comments_payload, author="法智合规 AI")


def export_summary_report_docx(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
    output_path: Path,
) -> Path:
    """Generates a structured, executive-ready Word Compliance Audit Report with restored real entities."""
    elements: List[Tuple[str, object]] = []
    elements.append(("title", f"合规审查报告：{task.file_name}"))
    elements.append(
        (
            "p",
            f"文档类型：{task.doc_type}  |  我方立场：{task.party_stance}  |  "
            f"审查模式：{'本地演示推理模式' if task.used_demo_mode else '外部商业大模型双引擎 + Verifier复核'}  |  "
            f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        )
    )

    counts = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MISSING": 0, "UNCERTAIN": 0}
    high_risk = 0
    low_conf = 0
    for f in findings:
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
        for f in findings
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
            if f.quoted_text:
                elements.append(("kv", ("合同原文摘录：", restore_text(f.quoted_text, mapping))))
            elements.append(("kv", ("合规风险分析：", restore_text(f.analysis, mapping))))
            elements.append(("kv", ("建议修改方案：", restore_text(f.suggestion, mapping))))
            if f.verifier_notes:
                elements.append(("kv", (f"二次复核意见（{f.verifier_verdict}）：", restore_text(f.verifier_notes, mapping))))

    elements.append(("h1", "三、已核查合规项清单"))
    compliant_items = [
        f
        for f in findings
        if f.human_review_status != "FALSE_POSITIVE"
        and (f.human_override_status or f.status) == "COMPLIANT"
    ]
    if not compliant_items:
        elements.append(("p", "无。"))
    else:
        rows = [["规则编号", "审查项", "置信度", "核查说明"]]
        for f in compliant_items:
            rows.append(
                [
                    f.rule_code,
                    f.rule_title,
                    f"{int(round(f.confidence_score * 100))}%",
                    restore_text(f.analysis, mapping),
                ]
            )
        elements.append(("table", rows))

    return write_simple_docx(output_path, elements)
