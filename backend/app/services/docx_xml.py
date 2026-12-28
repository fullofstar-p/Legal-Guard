"""
Pure-Python OpenXML (.docx) reader, writer, and native comment injector using stdlib zipfile + ElementTree.
Works cleanly across Python 3.11–3.15 with zero lxml/C-extension build dependencies.
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
COMMENTS_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
COMMENTS_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"

ET.register_namespace("w", W_NS)
ET.register_namespace("r", R_NS)


def qn(tag: str, ns: str = W_NS) -> str:
    return f"{{{ns}}}{tag}"


def _extract_paragraph_text(p_el: ET.Element) -> str:
    parts: List[str] = []
    for elem in p_el.iter():
        if elem.tag == qn("t") and elem.text:
            parts.append(elem.text)
        elif elem.tag == qn("tab"):
            parts.append("\t")
        elif elem.tag in (qn("br"), qn("cr")):
            parts.append("\n")
    return "".join(parts)


def _extract_paragraph_style(p_el: ET.Element) -> str:
    ppr = p_el.find(qn("pPr"))
    if ppr is None:
        return ""
    pstyle = ppr.find(qn("pStyle"))
    if pstyle is None:
        return ""
    return pstyle.get(qn("val"), "")


def _extract_table_markdown(tbl_el: ET.Element) -> str:
    rows_data: List[List[str]] = []
    for tr in tbl_el.findall(qn("tr")):
        cells: List[str] = []
        for tc in tr.findall(qn("tc")):
            cell_texts = [
                re.sub(r"\s+", " ", _extract_paragraph_text(p).strip())
                for p in tc.findall(qn("p"))
            ]
            cells.append(" ".join(t for t in cell_texts if t))
        if any(cells):
            rows_data.append(cells)
    if not rows_data:
        return ""
    col_count = max(len(r) for r in rows_data)
    normalized = [r + [""] * (col_count - len(r)) for r in rows_data]
    lines = [
        "| " + " | ".join(normalized[0]) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for r in normalized[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def read_docx_structure(file_path: Path) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    """
    Returns (items, has_tracked_changes) where each item is:
      (kind: 'p'|'tbl', xml_xpath: 'p:0'|'tbl:0', style_name: str, text: str)
    """
    with zipfile.ZipFile(file_path, "r") as zin:
        doc_xml = zin.read("word/document.xml")

    root = ET.fromstring(doc_xml)
    body = root.find(qn("body"))
    if body is None:
        return [], False

    has_tracked = bool(body.findall(f".//{qn('ins')}") or body.findall(f".//{qn('del')}"))

    items: List[Tuple[str, str, str, str]] = []
    p_idx = 0
    t_idx = 0
    for child in list(body):
        if child.tag == qn("p"):
            txt = _extract_paragraph_text(child).strip()
            style = _extract_paragraph_style(child)
            if txt:
                items.append(("p", f"p:{p_idx}", style, txt))
            p_idx += 1
        elif child.tag == qn("tbl"):
            md = _extract_table_markdown(child)
            if md:
                items.append(("tbl", f"tbl:{t_idx}", "", md))
            t_idx += 1

    return items, has_tracked


def write_simple_docx(
    output_path: Path,
    elements: List[Tuple[str, object]],
) -> Path:
    """
    Generates a clean, Microsoft Word & WPS compatible .docx file using pure OpenXML.
    elements: list of tuples:
      ("title", str)
      ("h1", str)
      ("h2", str)
      ("p", str)
      ("kv", (bold_prefix: str, body: str))
      ("table", List[List[str]])
    """
    doc = ET.Element(qn("document"))
    body = ET.SubElement(doc, qn("body"))

    def _add_p(text: str, bold: bool = False, size_half_pt: int = 21, color_hex: Optional[str] = None, space_before: int = 80, space_after: int = 120):
        p = ET.SubElement(body, qn("p"))
        ppr = ET.SubElement(p, qn("pPr"))
        ET.SubElement(ppr, qn("spacing"), {qn("before"): str(space_before), qn("after"): str(space_after), qn("line"): "300", qn("lineRule"): "auto"})
        for idx, line in enumerate(text.split("\n")):
            r = ET.SubElement(p, qn("r"))
            rpr = ET.SubElement(r, qn("rPr"))
            ET.SubElement(rpr, qn("rFonts"), {qn("ascii"): "Microsoft YaHei", qn("eastAsia"): "Microsoft YaHei", qn("hAnsi"): "Microsoft YaHei"})
            if bold:
                ET.SubElement(rpr, qn("b"))
            ET.SubElement(rpr, qn("sz"), {qn("val"): str(size_half_pt)})
            if color_hex:
                ET.SubElement(rpr, qn("color"), {qn("val"): color_hex})
            if idx > 0:
                ET.SubElement(r, qn("br"))
            t = ET.SubElement(r, qn("t"))
            t.set(f"{{{XML_NS}}}space", "preserve")
            t.text = line

    def _add_kv(prefix: str, content: str):
        p = ET.SubElement(body, qn("p"))
        ppr = ET.SubElement(p, qn("pPr"))
        ET.SubElement(ppr, qn("spacing"), {qn("before"): "40", qn("after"): "80", qn("line"): "280", qn("lineRule"): "auto"})

        r1 = ET.SubElement(p, qn("r"))
        rpr1 = ET.SubElement(r1, qn("rPr"))
        ET.SubElement(rpr1, qn("b"))
        ET.SubElement(rpr1, qn("sz"), {qn("val"): "20"})
        t1 = ET.SubElement(r1, qn("t"))
        t1.set(f"{{{XML_NS}}}space", "preserve")
        t1.text = prefix

        r2 = ET.SubElement(p, qn("r"))
        rpr2 = ET.SubElement(r2, qn("rPr"))
        ET.SubElement(rpr2, qn("sz"), {qn("val"): "20"})
        t2 = ET.SubElement(r2, qn("t"))
        t2.set(f"{{{XML_NS}}}space", "preserve")
        t2.text = content

    def _add_table(rows: List[List[str]]):
        if not rows:
            return
        tbl = ET.SubElement(body, qn("tbl"))
        tblpr = ET.SubElement(tbl, qn("tblPr"))
        borders = ET.SubElement(tblpr, qn("tblBorders"))
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            ET.SubElement(borders, qn(side), {qn("val"): "single", qn("sz"): "4", qn("space"): "0", qn("color"): "CBD5E1"})
        ET.SubElement(tblpr, qn("tblW"), {qn("w"): "9000", qn("type"): "dxa"})

        for r_idx, row in enumerate(rows):
            tr = ET.SubElement(tbl, qn("tr"))
            for cell_val in row:
                tc = ET.SubElement(tr, qn("tc"))
                tcpr = ET.SubElement(tc, qn("tcPr"))
                if r_idx == 0:
                    ET.SubElement(tcpr, qn("shd"), {qn("val"): "clear", qn("color"): "auto", qn("fill"): "F1F5F9"})
                p = ET.SubElement(tc, qn("p"))
                r = ET.SubElement(p, qn("r"))
                rpr = ET.SubElement(r, qn("rPr"))
                if r_idx == 0:
                    ET.SubElement(rpr, qn("b"))
                ET.SubElement(rpr, qn("sz"), {qn("val"): "19"})
                t = ET.SubElement(r, qn("t"))
                t.set(f"{{{XML_NS}}}space", "preserve")
                t.text = str(cell_val)

    for kind, val in elements:
        if kind == "title":
            _add_p(str(val), bold=True, size_half_pt=32, color_hex="0F172A", space_before=0, space_after=180)
        elif kind == "h1":
            _add_p(str(val), bold=True, size_half_pt=26, color_hex="1E3A8A", space_before=220, space_after=100)
        elif kind == "h2":
            _add_p(str(val), bold=True, size_half_pt=22, color_hex="0F172A", space_before=160, space_after=80)
        elif kind == "kv":
            prefix, content = val  # type: ignore
            _add_kv(str(prefix), str(content))
        elif kind == "table":
            _add_table(val)  # type: ignore
        else:
            _add_p(str(val), bold=False, size_half_pt=21)

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        "</Relationships>"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc_bytes = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(doc, encoding="utf-8")

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zout.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zout.writestr("word/_rels/document.xml.rels", doc_rels.encode("utf-8"))
        zout.writestr("word/document.xml", doc_bytes)

    return output_path


def inject_native_comments(
    src_docx: Path,
    output_docx: Path,
    comments_to_add: List[Tuple[Optional[str], List[str]]],
    author: str = "法智合规 AI",
) -> Path:
    """
    Injects native Word OpenXML comments into a copy of src_docx while keeping 100% of original formatting.
    comments_to_add: list of (xml_xpath_or_none, lines_of_comment_text).
    """
    output_docx.parent.mkdir(parents=True, exist_ok=True)
    if not comments_to_add:
        shutil.copy2(src_docx, output_docx)
        return output_docx

    with zipfile.ZipFile(src_docx, "r") as zin:
        files_map: Dict[str, bytes] = {name: zin.read(name) for name in zin.namelist()}

    doc_root = ET.fromstring(files_map["word/document.xml"])
    body = doc_root.find(qn("body"))
    if body is None:
        shutil.copy2(src_docx, output_docx)
        return output_docx

    top_paragraphs = [el for el in list(body) if el.tag == qn("p")]
    top_tables = [el for el in list(body) if el.tag == qn("tbl")]

    if "word/comments.xml" in files_map:
        comments_root = ET.fromstring(files_map["word/comments.xml"])
        existing_ids = [
            int(c.get(qn("id"), "0"))
            for c in comments_root.findall(qn("comment"))
            if c.get(qn("id"), "0").isdigit()
        ]
        next_cid = (max(existing_ids) + 1) if existing_ids else 1
    else:
        comments_root = ET.Element(qn("comments"))
        next_cid = 1

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for xml_xpath, lines in comments_to_add:
        cid = str(next_cid)
        next_cid += 1

        c_el = ET.SubElement(
            comments_root,
            qn("comment"),
            {
                qn("id"): cid,
                qn("author"): author,
                qn("date"): now_iso,
                qn("initials"): "LG",
            },
        )
        for line in lines:
            p_el = ET.SubElement(c_el, qn("p"))
            r_el = ET.SubElement(p_el, qn("r"))
            t_el = ET.SubElement(r_el, qn("t"))
            t_el.set(f"{{{XML_NS}}}space", "preserve")
            t_el.text = line

        target_p = None
        if xml_xpath:
            if xml_xpath.startswith("p:"):
                p_idx = int(xml_xpath.split(":", 1)[1])
                if 0 <= p_idx < len(top_paragraphs):
                    target_p = top_paragraphs[p_idx]
            elif xml_xpath.startswith("tbl:"):
                t_idx = int(xml_xpath.split(":", 1)[1])
                if 0 <= t_idx < len(top_tables):
                    tbl_ps = top_tables[t_idx].findall(f".//{qn('p')}")
                    if tbl_ps:
                        target_p = tbl_ps[0]

        if target_p is None:
            for p in top_paragraphs:
                if _extract_paragraph_text(p).strip():
                    target_p = p
                    break
        if target_p is None and top_paragraphs:
            target_p = top_paragraphs[0]
        if target_p is None:
            continue

        insert_pos = 1 if (len(target_p) > 0 and target_p[0].tag == qn("pPr")) else 0
        start_el = ET.Element(qn("commentRangeStart"), {qn("id"): cid})
        target_p.insert(insert_pos, start_el)

        ET.SubElement(target_p, qn("commentRangeEnd"), {qn("id"): cid})
        ref_r = ET.SubElement(target_p, qn("r"))
        ET.SubElement(ref_r, qn("commentReference"), {qn("id"): cid})

    files_map["word/document.xml"] = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        + ET.tostring(doc_root, encoding="utf-8")
    )
    files_map["word/comments.xml"] = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        + ET.tostring(comments_root, encoding="utf-8")
    )

    # Register comments.xml in [Content_Types].xml
    ET.register_namespace("", CT_NS)
    ct_root = ET.fromstring(files_map["[Content_Types].xml"])
    has_ct = any(
        el.get("PartName") == "/word/comments.xml"
        for el in ct_root.findall(f"{{{CT_NS}}}Override")
    )
    if not has_ct:
        ET.SubElement(
            ct_root,
            f"{{{CT_NS}}}Override",
            {"PartName": "/word/comments.xml", "ContentType": COMMENTS_CONTENT_TYPE},
        )
        files_map["[Content_Types].xml"] = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            + ET.tostring(ct_root, encoding="utf-8")
        )

    # Link comments.xml in word/_rels/document.xml.rels
    rels_path = "word/_rels/document.xml.rels"
    ET.register_namespace("", REL_NS)
    rels_root = ET.fromstring(files_map[rels_path])
    has_rel = any(
        el.get("Type") == COMMENTS_REL_TYPE
        for el in rels_root.findall(f"{{{REL_NS}}}Relationship")
    )
    if not has_rel:
        existing_rids = {
            el.get("Id", "") for el in rels_root.findall(f"{{{REL_NS}}}Relationship")
        }
        n = 1
        while f"rId{n}" in existing_rids:
            n += 1
        ET.SubElement(
            rels_root,
            f"{{{REL_NS}}}Relationship",
            {"Id": f"rId{n}", "Type": COMMENTS_REL_TYPE, "Target": "comments.xml"},
        )
        files_map[rels_path] = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            + ET.tostring(rels_root, encoding="utf-8")
        )

    with zipfile.ZipFile(output_docx, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in files_map.items():
            zout.writestr(name, data)

    return output_docx
