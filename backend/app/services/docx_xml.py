"""
Pure-Python OpenXML (.docx) reader, writer, and native comment injector using stdlib zipfile + ElementTree.
Works cleanly across Python 3.11–3.15 with zero lxml/C-extension build dependencies.
"""
from datetime import datetime, timezone
import html as _html
from pathlib import Path
import re
import shutil
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape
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


_PAGE_NUM_ONLY_RE = re.compile(
    r"^(?:第\s*\d*\s*页(?:\s*[/／共]\s*第?\s*\d*\s*页)?|共\s*\d*\s*页|"
    r"Page\s*\d*(?:\s*(?:of|/)\s*\d*)?|[-—·•\s]*\d*(?:\s*/\s*\d*)?[-—·•\s]*)$",
    re.IGNORECASE,
)


def _extract_hf_lines(xml_bytes: bytes) -> List[str]:
    """Extract clean non-empty text lines from a Word header/footer XML part (paragraphs, tables & textboxes)."""
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []
    lines: List[str] = []
    for child in list(root):
        if child.tag == qn("p"):
            txt = _extract_paragraph_text(child).strip()
            if txt and not _PAGE_NUM_ONLY_RE.match(txt):
                lines.append(txt)
        elif child.tag == qn("tbl"):
            for tr in child.findall(qn("tr")):
                row_parts: List[str] = []
                for tc in tr.findall(qn("tc")):
                    for p in tc.findall(qn("p")):
                        t = _extract_paragraph_text(p).strip()
                        if t and not _PAGE_NUM_ONLY_RE.match(t):
                            row_parts.append(t)
                if row_parts:
                    lines.append("\t".join(row_parts))
    return lines


def read_docx_structure(file_path: Path) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    """
    Returns (items, has_tracked_changes) where each item is:
      (kind: 'hdr'|'p'|'tbl'|'ftr', xml_xpath: str, style_name: str, text: str)
    Extracts headers (`word/header*.xml`), main body (`word/document.xml`), and
    footers (`word/footer*.xml`) so sensitive entities in headers/footers are always detected.
    """
    header_items: List[Tuple[str, str, str, str]] = []
    footer_items: List[Tuple[str, str, str, str]] = []
    seen_hdr: set = set()
    seen_ftr: set = set()

    with zipfile.ZipFile(file_path, "r") as zin:
        names = zin.namelist()
        doc_xml = zin.read("word/document.xml")

        for part in sorted(n for n in names if n.startswith("word/header") and n.endswith(".xml")):
            for idx, txt in enumerate(_extract_hf_lines(zin.read(part))):
                if txt not in seen_hdr:
                    seen_hdr.add(txt)
                    header_items.append(("hdr", f"hdr:{part}:{idx}", "", txt))

        for part in sorted(n for n in names if n.startswith("word/footer") and n.endswith(".xml")):
            for idx, txt in enumerate(_extract_hf_lines(zin.read(part))):
                if txt not in seen_ftr:
                    seen_ftr.add(txt)
                    footer_items.append(("ftr", f"ftr:{part}:{idx}", "", txt))

    root = ET.fromstring(doc_xml)
    body = root.find(qn("body"))
    if body is None:
        return header_items + footer_items, False

    has_tracked = bool(body.findall(f".//{qn('ins')}") or body.findall(f".//{qn('del')}"))

    body_items: List[Tuple[str, str, str, str]] = []
    p_idx = 0
    t_idx = 0
    for child in list(body):
        if child.tag == qn("p"):
            txt = _extract_paragraph_text(child).strip()
            style = _extract_paragraph_style(child)
            if txt:
                body_items.append(("p", f"p:{p_idx}", style, txt))
            p_idx += 1
        elif child.tag == qn("tbl"):
            md = _extract_table_markdown(child)
            if md:
                body_items.append(("tbl", f"tbl:{t_idx}", "", md))
            t_idx += 1

    return header_items + body_items + footer_items, has_tracked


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


def _norm_match_text(s: str) -> str:
    return re.sub(r"[\s\u3000，,。；;：:、“”\"‘’'（）()【】\[\]]+", "", s or "")


def inject_native_comments(
    src_docx: Path,
    output_docx: Path,
    comments_to_add: List[tuple],
    author: str = "法智合规 AI",
) -> Path:
    """
    Injects native Word OpenXML comments into a copy of src_docx while keeping 100% of original formatting.
    comments_to_add: list of `(xml_xpath_or_none, lines_of_comment_text)`
                     or `(xml_xpath_or_none, quote_text_or_none, lines_of_comment_text)`.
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
    all_body_paragraphs = list(body.iter(qn("p")))
    all_p_norms = [(_norm_match_text(_extract_paragraph_text(p)), p) for p in all_body_paragraphs]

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

    def _find_paragraph_by_quote(quote_text: str) -> Optional[ET.Element]:
        qnorm = _norm_match_text(quote_text)
        if len(qnorm) < 4:
            return None
        # Exact normalized substring first
        for pnorm, p_el in all_p_norms:
            if pnorm and qnorm in pnorm:
                return p_el
        # Probe with a 16-char slice for long quotes spanning slight formatting differences
        probe = qnorm[:16] if len(qnorm) >= 16 else qnorm
        for pnorm, p_el in all_p_norms:
            if pnorm and probe in pnorm:
                return p_el
        return None

    for item in comments_to_add:
        if len(item) == 3:
            xml_xpath, quote_text, lines = item
        else:
            xml_xpath, lines = item
            quote_text = ""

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
                    cand_p = top_paragraphs[p_idx]
                    # Verify quote aligns if quote_text is given (important for converted .doc files)
                    if not quote_text or _norm_match_text(quote_text)[:12] in _norm_match_text(_extract_paragraph_text(cand_p)):
                        target_p = cand_p
            elif xml_xpath.startswith("tbl:"):
                t_idx = int(xml_xpath.split(":", 1)[1])
                if 0 <= t_idx < len(top_tables):
                    tbl_ps = top_tables[t_idx].findall(f".//{qn('p')}")
                    if tbl_ps:
                        target_p = tbl_ps[0]

        if target_p is None and quote_text:
            target_p = _find_paragraph_by_quote(quote_text)

        if target_p is None:
            for p in top_paragraphs:
                if _extract_paragraph_text(p).strip():
                    target_p = p
                    break
        if target_p is None and all_body_paragraphs:
            for p in all_body_paragraphs:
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

    # Preserve all original XML namespace prefixes from word/document.xml (e.g. w14, wps, wpsCustomData, mc)
    # so ElementTree never renames prefixes into ns0/ns1 and breaks mc:Ignorable or Word/WPS typography.
    doc_xml_str = files_map["word/document.xml"].decode("utf-8", errors="ignore")
    for ns_prefix, ns_uri in re.findall(r'xmlns:([A-Za-z0-9_.-]+)=["\']([^"\']+)["\']', doc_xml_str[:8192]):
        try:
            ET.register_namespace(ns_prefix, ns_uri)
        except Exception:
            pass

    files_map["word/document.xml"] = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        + ET.tostring(doc_root, encoding="utf-8")
    )
    files_map["word/comments.xml"] = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        + ET.tostring(comments_root, encoding="utf-8")
    )

    # Register comments.xml in [Content_Types].xml without polluting global default namespace
    ct_root = ET.fromstring(files_map["[Content_Types].xml"])
    has_ct = any(
        el.get("PartName") == "/word/comments.xml"
        for el in ct_root.findall(f"{{{CT_NS}}}Override")
    )
    if not has_ct:
        ET.register_namespace("", CT_NS)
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
    rels_root = ET.fromstring(files_map[rels_path])
    has_rel = any(
        el.get("Type") == COMMENTS_REL_TYPE
        for el in rels_root.findall(f"{{{REL_NS}}}Relationship")
    )
    if not has_rel:
        ET.register_namespace("", REL_NS)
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

    # Restore standard Word namespace defaults
    ET.register_namespace("w", W_NS)
    ET.register_namespace("r", R_NS)

    with zipfile.ZipFile(output_docx, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in files_map.items():
            zout.writestr(name, data)

    return output_docx


_XML_TOKEN_RE = re.compile(
    r"<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<[^>]+>|[^<]+"
)
_XML_TAG_HEAD_RE = re.compile(r"^<(/?)([A-Za-z0-9_.:-]+)(?=[\s/>])")


def _tag_matches(tag_name: str, target: str) -> bool:
    if ":" in target:
        return tag_name == target
    return tag_name == target or tag_name.endswith(":" + target)


def desensitize_xml_bytes(
    xml_bytes: bytes,
    replacements: List[Tuple[str, str]],
    scope_pairs: List[Tuple[str, str, bool]],
) -> Tuple[bytes, bool]:
    """
    Surgical, byte-preserving raw-XML text-node desensitizer.

    Replaces sensitive spans ONLY inside matched text nodes (e.g. `<w:t>` within `<w:p>`,
    `<a:t>` within `<a:p>`, `<t>` within `<si>`/`<is>`), even when Word/Office splits a
    single entity across multiple `<w:r><w:t>` runs.

    Every byte outside the replaced sensitive characters — including ALL `xmlns:*`
    declarations, `mc:Ignorable`, `wpsCustomData`, `<w:rPr>` fonts/sizes/colors, `<w:pPr>`
    indents/spacing/styles, `<w:tblPr>` borders/widths, `<w:sectPr>` page setup, images,
    headers, footers, and field codes — remains 100% BYTE-FOR-BYTE IDENTICAL.

    Uses a single-pass longest-first regex per paragraph scope so overlapping placeholders
    (e.g. replacing "公司" with "[自定义公司_1]") never infinite-loop or double-replace.
    """
    ordered = sorted(
        [(orig, ph) for orig, ph in replacements if orig and ph and orig != ph],
        key=lambda x: len(x[0]),
        reverse=True,
    )
    if not ordered:
        return xml_bytes, False

    try:
        xml_str = xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return xml_bytes, False

    rep_map = {orig: ph for orig, ph in ordered}
    pattern = re.compile("|".join(re.escape(orig) for orig, _ in ordered))

    any_modified = False

    for scope_tag, text_tag, add_xml_space in scope_pairs:
        # Each frame on scope_stack collects text-node records:
        # (open_start, open_end, text_start, text_end, open_tag, unescaped_text)
        scope_stack: List[List[Tuple[int, int, int, int, str, str]]] = []
        active_text_open: Optional[Tuple[int, int, str, List[str]]] = None
        edits: List[Tuple[int, int, str]] = []

        for m in _XML_TOKEN_RE.finditer(xml_str):
            tok = m.group(0)
            t_start, t_end = m.start(), m.end()

            if tok.startswith("<"):
                if tok.startswith("<!--") or tok.startswith("<![CDATA[") or tok.startswith("<?") or tok.startswith("<!"):
                    continue
                head = _XML_TAG_HEAD_RE.match(tok)
                if not head:
                    continue
                is_close = head.group(1) == "/"
                tag_name = head.group(2)
                is_self_close = (not is_close) and tok.endswith("/>")

                if _tag_matches(tag_name, scope_tag):
                    if not is_close and not is_self_close:
                        scope_stack.append([])
                    elif is_close and scope_stack:
                        runs = scope_stack.pop()
                        if not runs:
                            continue
                        texts = [r[5] for r in runs]
                        full = "".join(texts)
                        if not full:
                            continue
                        matches = list(pattern.finditer(full))
                        if not matches:
                            continue

                        # Precompute run character boundaries in `full`
                        starts: List[int] = []
                        ends: List[int] = []
                        cursor = 0
                        for seg in texts:
                            starts.append(cursor)
                            cursor += len(seg)
                            ends.append(cursor)

                        orig_texts = list(texts)
                        # Apply non-overlapping matches right-to-left so earlier offsets stay exact
                        for mm in reversed(matches):
                            pos, end = mm.start(), mm.end()
                            placeholder = rep_map[mm.group(0)]
                            overlapping = [
                                idx for idx in range(len(texts)) if ends[idx] > pos and starts[idx] < end
                            ]
                            if not overlapping:
                                continue
                            first_idx = overlapping[0]
                            for idx in overlapping:
                                local_start = max(0, pos - starts[idx])
                                local_end = min(len(orig_texts[idx]), end - starts[idx])
                                cur_seg = texts[idx]
                                if idx == first_idx:
                                    texts[idx] = cur_seg[:local_start] + placeholder + cur_seg[local_end:]
                                else:
                                    texts[idx] = cur_seg[:local_start] + cur_seg[local_end:]

                        for run_rec, old_txt, new_txt in zip(runs, orig_texts, texts):
                            if new_txt == old_txt:
                                continue
                            open_start, _open_end, _text_start, text_end, open_tag, _ = run_rec
                            new_open = open_tag
                            if add_xml_space and new_txt and (new_txt[0].isspace() or new_txt[-1].isspace()):
                                if "xml:space=" not in new_open:
                                    new_open = new_open[:-1] + ' xml:space="preserve">'
                            escaped = _xml_escape(new_txt)
                            edits.append((open_start, text_end, new_open + escaped))
                elif scope_stack and _tag_matches(tag_name, text_tag):
                    if not is_close and not is_self_close:
                        active_text_open = (t_start, t_end, tok, [])
                    elif is_close and active_text_open is not None:
                        o_start, o_end, o_tag, chunks = active_text_open
                        raw_inner = "".join(chunks)
                        scope_stack[-1].append(
                            (o_start, o_end, o_end, t_start, o_tag, _html.unescape(raw_inner))
                        )
                        active_text_open = None
            else:
                if active_text_open is not None:
                    active_text_open[3].append(tok)

        if edits:
            # Apply raw string edits right-to-left so earlier offsets stay valid
            edits.sort(key=lambda e: e[0], reverse=True)
            pieces = xml_str
            for e_start, e_end, rep_str in edits:
                pieces = pieces[:e_start] + rep_str + pieces[e_end:]
            xml_str = pieces
            any_modified = True

    if not any_modified:
        return xml_bytes, False
    return xml_str.encode("utf-8"), True


def _repack_desensitized_openxml_zip(
    src_zip: Path,
    output_zip: Path,
    replacements: List[Tuple[str, str]],
    target_predicate,
    scope_pairs: List[Tuple[str, str, bool]],
) -> Path:
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(
        [(orig, ph) for orig, ph in replacements if orig and ph and orig != ph],
        key=lambda x: len(x[0]),
        reverse=True,
    )
    if not ordered:
        shutil.copy2(src_zip, output_zip)
        return output_zip

    with zipfile.ZipFile(src_zip, "r") as zin:
        infos = zin.infolist()
        with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in infos:
                raw_data = zin.read(info.filename)
                if target_predicate(info.filename):
                    new_data, modified = desensitize_xml_bytes(raw_data, ordered, scope_pairs)
                    if modified:
                        raw_data = new_data
                # Preserve exact original ZipInfo compression type & path
                out_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
                out_info.compress_type = info.compress_type
                out_info.external_attr = info.external_attr
                zout.writestr(out_info, raw_data)

    return output_zip


def create_desensitized_docx(
    src_docx: Path,
    output_docx: Path,
    replacements: List[Tuple[str, str]],
) -> Path:
    """
    Produces a desensitized copy of `src_docx` by surgically replacing active sensitive
    entities in-place across body, tables, headers, footers, footnotes, endnotes, textboxes,
    SmartArt, and embedded charts while preserving 100% of original fonts, styles, XML
    namespaces, images, and layout byte-for-byte.
    """
    def _is_word_text_part(name: str) -> bool:
        return (
            name == "word/document.xml"
            or (name.startswith("word/header") and name.endswith(".xml"))
            or (name.startswith("word/footer") and name.endswith(".xml"))
            or name in ("word/footnotes.xml", "word/endnotes.xml")
            or (name.startswith("word/diagrams/data") and name.endswith(".xml"))
            or (name.startswith("word/charts/chart") and name.endswith(".xml"))
        )

    return _repack_desensitized_openxml_zip(
        src_docx,
        output_docx,
        replacements,
        _is_word_text_part,
        [("w:p", "w:t", True), ("a:p", "a:t", False)],
    )


def create_desensitized_pptx(
    src_pptx: Path,
    output_pptx: Path,
    replacements: List[Tuple[str, str]],
) -> Path:
    """
    Surgically desensitizes a `.pptx` deck in-place across all slides, notes, diagrams,
    and charts while preserving 100% of original themes, fonts, layouts, and images.
    """
    def _is_ppt_text_part(name: str) -> bool:
        return (
            (name.startswith("ppt/slides/slide") and name.endswith(".xml"))
            or (name.startswith("ppt/notesSlides/notesSlide") and name.endswith(".xml"))
            or (name.startswith("ppt/diagrams/data") and name.endswith(".xml"))
            or (name.startswith("ppt/charts/chart") and name.endswith(".xml"))
        )

    return _repack_desensitized_openxml_zip(
        src_pptx,
        output_pptx,
        replacements,
        _is_ppt_text_part,
        [("a:p", "a:t", False)],
    )


def create_desensitized_xlsx(
    src_xlsx: Path,
    output_xlsx: Path,
    replacements: List[Tuple[str, str]],
) -> Path:
    """
    Surgically desensitizes an `.xlsx` workbook in-place across `sharedStrings.xml` and
    inline worksheet strings while preserving 100% of original sheets, fonts, borders,
    colors, column widths, merged cells, and formulas.
    """
    def _is_xlsx_text_part(name: str) -> bool:
        return (
            name == "xl/sharedStrings.xml"
            or (name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))
            or (name.startswith("xl/charts/chart") and name.endswith(".xml"))
        )

    return _repack_desensitized_openxml_zip(
        src_xlsx,
        output_xlsx,
        replacements,
        _is_xlsx_text_part,
        [("si", "t", True), ("is", "t", True), ("a:p", "a:t", False)],
    )
