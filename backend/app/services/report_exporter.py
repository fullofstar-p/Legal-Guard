import csv
from datetime import datetime
import html
import io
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
            if f.owner_department:
                elements.append(("kv", ("归口部门：", f.owner_department)))
            if f.source_citation:
                elements.append(("kv", ("义务溯源：", f.source_citation)))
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
        rows = [["规则编号", "审查项", "归口部门", "置信度", "核查说明"]]
        for f in compliant_items:
            rows.append(
                [
                    f.rule_code,
                    f.rule_title,
                    f.owner_department or "-",
                    f"{int(round(f.confidence_score * 100))}%",
                    restore_text(f.analysis, mapping),
                ]
            )
        elements.append(("table", rows))

    return write_simple_docx(output_path, elements)


def export_findings_csv(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
) -> bytes:
    """Exports findings as UTF-8 BOM CSV (opens cleanly in Microsoft Excel without garbled Chinese)."""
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
        findings,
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
                restore_text(f.quoted_text, mapping),
                restore_text(f.analysis, mapping),
                restore_text(f.suggestion, mapping),
                f.verifier_verdict,
                restore_text(f.verifier_notes, mapping),
                f.human_review_status,
                f.human_notes or "",
            ]
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_printable_html_report(
    task: AuditTask,
    findings: List[AuditFinding],
    mapping: Dict[str, str],
) -> str:
    """
    Generates an executive A4-formatted HTML Compliance Report with @media print CSS
    and one-click Save-as-PDF button (crisp native CJK typography, zero server font issues).
    """
    esc = html.escape
    counts = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MISSING": 0, "UNCERTAIN": 0}
    high_risk = 0
    low_conf = 0
    active_findings = [f for f in findings if f.human_review_status != "FALSE_POSITIVE"]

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
            quote_html = f'<div class="field"><span class="label">原文摘录：</span><span class="quote">{esc(restore_text(f.quoted_text, mapping))}</span></div>'
        verifier_html = ""
        if f.verifier_notes:
            verifier_html = f'<div class="field verifier"><span class="label">二次复核（{esc(f.verifier_verdict)}）：</span>{esc(restore_text(f.verifier_notes, mapping))}</div>'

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
              <div class="field"><span class="label">风险分析：</span>{esc(restore_text(f.analysis, mapping))}</div>
              <div class="field suggestion"><span class="label">修改建议：</span>{esc(restore_text(f.suggestion, mapping))}</div>
              {verifier_html}
            </div>
            """
        )

    compliant_rows = "".join(
        f"<tr><td>{esc(f.rule_code)}</td><td>{esc(f.rule_title)}</td>"
        f"<td>{int(round(f.confidence_score * 100))}%</td>"
        f"<td>{esc(restore_text(f.analysis, mapping))}</td></tr>"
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
      <h1>{esc(task.file_name)}</h1>
      <div class="meta">
        文档类型：{esc(task.doc_type)} &nbsp;|&nbsp; 我方立场：{esc(task.party_stance)} &nbsp;|&nbsp;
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
