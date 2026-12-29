"""
Pure-Python OpenXML (.pptx) reader and writer using stdlib zipfile + ElementTree.
Extracts slide titles, body paragraphs, native PPTX tables (as Markdown), and speaker notes
with zero python-pptx / lxml C-extension dependencies (works cleanly on Python 3.11–3.15).
"""
from pathlib import Path
import re
from typing import List, Tuple
import xml.etree.ElementTree as ET
import zipfile

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _a(tag: str) -> str:
    return f"{{{A_NS}}}{tag}"


def _p(tag: str) -> str:
    return f"{{{P_NS}}}{tag}"


def _extract_txbody_paragraphs(txbody: ET.Element) -> List[str]:
    paras: List[str] = []
    for p_el in txbody.findall(_a("p")):
        parts: List[str] = []
        for elem in p_el.iter():
            if elem.tag == _a("t") and elem.text:
                parts.append(elem.text)
            elif elem.tag == _a("br"):
                parts.append("\n")
        txt = "".join(parts).strip()
        if txt:
            paras.append(txt)
    return paras


def _extract_pptx_table_markdown(tbl_el: ET.Element) -> str:
    rows_data: List[List[str]] = []
    for tr in tbl_el.findall(_a("tr")):
        cells: List[str] = []
        for tc in tr.findall(_a("tc")):
            txbody = tc.find(_a("txBody"))
            if txbody is not None:
                c_txt = " ".join(
                    re.sub(r"\s+", " ", line) for line in _extract_txbody_paragraphs(txbody)
                )
            else:
                c_txt = ""
            cells.append(c_txt.strip())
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


def _get_ordered_slide_paths(zin: zipfile.ZipFile) -> List[str]:
    names = set(zin.namelist())
    # Read slide order from ppt/presentation.xml + ppt/_rels/presentation.xml.rels
    if "ppt/presentation.xml" in names and "ppt/_rels/presentation.xml.rels" in names:
        try:
            pres_root = ET.fromstring(zin.read("ppt/presentation.xml"))
            rels_root = ET.fromstring(zin.read("ppt/_rels/presentation.xml.rels"))
            rid_to_target = {
                rel.get("Id", ""): rel.get("Target", "")
                for rel in rels_root.findall(f"{{{REL_NS}}}Relationship")
            }
            ordered: List[str] = []
            sld_id_lst = pres_root.find(_p("sldIdLst"))
            if sld_id_lst is not None:
                for sld_id in sld_id_lst.findall(_p("sldId")):
                    rid = sld_id.get(f"{{{R_NS}}}id", "")
                    target = rid_to_target.get(rid, "")
                    if target:
                        norm = target.lstrip("/")
                        if not norm.startswith("ppt/"):
                            norm = f"ppt/{norm}"
                        if norm in names:
                            ordered.append(norm)
            if ordered:
                return ordered
        except Exception:
            pass

    # Fallback: sort ppt/slides/slideN.xml numerically
    slide_files = [
        n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)
    ]
    slide_files.sort(key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)))  # type: ignore
    return slide_files


def read_pptx_structure(file_path: Path) -> List[Tuple[int, str, str, str]]:
    """
    Reads a .pptx presentation in exact slide order.
    Returns list of (slide_num_1based, block_type: 'heading'|'paragraph'|'table', xml_xpath, text).
    """
    items: List[Tuple[int, str, str, str]] = []
    with zipfile.ZipFile(file_path, "r") as zin:
        names = set(zin.namelist())
        slide_paths = _get_ordered_slide_paths(zin)

        for slide_idx, slide_path in enumerate(slide_paths, start=1):
            slide_root = ET.fromstring(zin.read(slide_path))
            item_idx = 0
            found_title = False

            # Shapes (titles and body text boxes)
            for sp in slide_root.findall(f".//{_p('sp')}"):
                txbody = sp.find(_p("txBody"))
                if txbody is None:
                    continue
                paras = _extract_txbody_paragraphs(txbody)
                if not paras:
                    continue

                # Detect title placeholder via <p:ph type="title"|"ctrTitle"/>
                nvpr = sp.find(f"{_p('nvSpPr')}/{_p('nvPr')}")
                ph = nvpr.find(_p("ph")) if nvpr is not None else None
                ph_type = (ph.get("type", "") if ph is not None else "").lower()
                is_title = ph_type in {"title", "ctrtitle", "subtitle"} or (
                    not found_title and len(paras) == 1 and len(paras[0]) <= 55
                )

                if is_title and not found_title:
                    found_title = True
                    items.append(
                        (
                            slide_idx,
                            "heading",
                            f"slide:{slide_idx}:{item_idx}",
                            f"第 {slide_idx} 页 · {' '.join(paras)}",
                        )
                    )
                    item_idx += 1
                else:
                    merged = "\n".join(paras)
                    items.append(
                        (slide_idx, "paragraph", f"slide:{slide_idx}:{item_idx}", merged)
                    )
                    item_idx += 1

            # Native PPTX tables inside <p:graphicFrame>
            for tbl in slide_root.findall(f".//{_a('tbl')}"):
                md = _extract_pptx_table_markdown(tbl)
                if md:
                    items.append((slide_idx, "table", f"slide:{slide_idx}:tbl:{item_idx}", md))
                    item_idx += 1

            # Speaker notes if present
            slide_num_match = re.search(r"slide(\d+)\.xml$", slide_path)
            if slide_num_match:
                notes_path = f"ppt/notesSlides/notesSlide{slide_num_match.group(1)}.xml"
                if notes_path in names:
                    try:
                        notes_root = ET.fromstring(zin.read(notes_path))
                        note_lines: List[str] = []
                        for sp in notes_root.findall(f".//{_p('sp')}"):
                            nvpr = sp.find(f"{_p('nvSpPr')}/{_p('nvPr')}")
                            ph = nvpr.find(_p("ph")) if nvpr is not None else None
                            if ph is not None and ph.get("type") == "sldNum":
                                continue
                            txbody = sp.find(_p("txBody"))
                            if txbody is not None:
                                note_lines.extend(_extract_txbody_paragraphs(txbody))
                        if note_lines:
                            items.append(
                                (
                                    slide_idx,
                                    "paragraph",
                                    f"slide:{slide_idx}:notes",
                                    "[演讲者备注] " + "\n".join(note_lines),
                                )
                            )
                    except Exception:
                        pass

    return items


def write_simple_pptx(
    output_path: Path,
    slides: List[Tuple[str, List[str], List[List[str]] | None]],
) -> Path:
    """
    Generates a clean, PowerPoint / WPS compatible .pptx file using pure OpenXML.
    slides: list of (slide_title, body_paragraphs, optional_table_rows).
    """
    ET.register_namespace("a", A_NS)
    ET.register_namespace("p", P_NS)
    ET.register_namespace("r", R_NS)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    slide_xmls: List[bytes] = []

    for idx, (title, paras, table_rows) in enumerate(slides, start=1):
        sld = ET.Element(_p("sld"))
        cSld = ET.SubElement(sld, _p("cSld"))
        spTree = ET.SubElement(cSld, _p("spTree"))

        nvGrpSpPr = ET.SubElement(spTree, _p("nvGrpSpPr"))
        ET.SubElement(nvGrpSpPr, _p("cNvPr"), {"id": "1", "name": ""})
        ET.SubElement(nvGrpSpPr, _p("cNvGrpSpPr"))
        ET.SubElement(nvGrpSpPr, _p("nvPr"))
        ET.SubElement(spTree, _p("grpSpPr"))

        # Title shape
        sp_t = ET.SubElement(spTree, _p("sp"))
        nv_t = ET.SubElement(sp_t, _p("nvSpPr"))
        ET.SubElement(nv_t, _p("cNvPr"), {"id": "2", "name": f"Title {idx}"})
        ET.SubElement(nv_t, _p("cNvSpPr"))
        nvpr_t = ET.SubElement(nv_t, _p("nvPr"))
        ET.SubElement(nvpr_t, _p("ph"), {"type": "title"})
        spPr_t = ET.SubElement(sp_t, _p("spPr"))
        xfrm_t = ET.SubElement(spPr_t, _a("xfrm"))
        ET.SubElement(xfrm_t, _a("off"), {"x": "457200", "y": "274638"})
        ET.SubElement(xfrm_t, _a("ext"), {"cx": "8229600", "cy": "900000"})
        tx_t = ET.SubElement(sp_t, _p("txBody"))
        ET.SubElement(tx_t, _a("bodyPr"))
        ET.SubElement(tx_t, _a("lstStyle"))
        p_t = ET.SubElement(tx_t, _a("p"))
        r_t = ET.SubElement(p_t, _a("r"))
        ET.SubElement(r_t, _a("rPr"), {"lang": "zh-CN", "sz": "2800", "b": "1"})
        t_t = ET.SubElement(r_t, _a("t"))
        t_t.text = title

        # Body paragraphs shape
        if paras:
            sp_b = ET.SubElement(spTree, _p("sp"))
            nv_b = ET.SubElement(sp_b, _p("nvSpPr"))
            ET.SubElement(nv_b, _p("cNvPr"), {"id": "3", "name": f"Body {idx}"})
            ET.SubElement(nv_b, _p("cNvSpPr"))
            ET.SubElement(nv_b, _p("nvPr"))
            spPr_b = ET.SubElement(sp_b, _p("spPr"))
            xfrm_b = ET.SubElement(spPr_b, _a("xfrm"))
            ET.SubElement(xfrm_b, _a("off"), {"x": "457200", "y": "1350000"})
            ET.SubElement(xfrm_b, _a("ext"), {"cx": "8229600", "cy": "3200000"})
            tx_b = ET.SubElement(sp_b, _p("txBody"))
            ET.SubElement(tx_b, _a("bodyPr"))
            ET.SubElement(tx_b, _a("lstStyle"))
            for line in paras:
                p_b = ET.SubElement(tx_b, _a("p"))
                r_b = ET.SubElement(p_b, _a("r"))
                ET.SubElement(r_b, _a("rPr"), {"lang": "zh-CN", "sz": "1600"})
                t_b = ET.SubElement(r_b, _a("t"))
                t_b.text = line

        # Optional native table
        if table_rows:
            gf = ET.SubElement(spTree, _p("graphicFrame"))
            nv_g = ET.SubElement(gf, _p("nvGraphicFramePr"))
            ET.SubElement(nv_g, _p("cNvPr"), {"id": "4", "name": f"Table {idx}"})
            ET.SubElement(nv_g, _p("cNvGraphicFramePr"))
            ET.SubElement(nv_g, _p("nvPr"))
            xfrm_g = ET.SubElement(gf, _p("xfrm"))
            ET.SubElement(xfrm_g, _a("off"), {"x": "457200", "y": "4200000"})
            ET.SubElement(xfrm_g, _a("ext"), {"cx": "8229600", "cy": "1800000"})
            graphic = ET.SubElement(gf, _a("graphic"))
            gdata = ET.SubElement(
                graphic,
                _a("graphicData"),
                {"uri": "http://schemas.openxmlformats.org/drawingml/2006/table"},
            )
            tbl = ET.SubElement(gdata, _a("tbl"))
            ET.SubElement(tbl, _a("tblPr"))
            grid = ET.SubElement(tbl, _a("tblGrid"))
            cols = max(len(r) for r in table_rows)
            for _ in range(cols):
                ET.SubElement(grid, _a("gridCol"), {"w": str(8229600 // max(cols, 1))})
            for row in table_rows:
                tr = ET.SubElement(tbl, _a("tr"), {"h": "370840"})
                for val in row:
                    tc = ET.SubElement(tr, _a("tc"))
                    tx = ET.SubElement(tc, _a("txBody"))
                    ET.SubElement(tx, _a("bodyPr"))
                    ET.SubElement(tx, _a("lstStyle"))
                    p_c = ET.SubElement(tx, _a("p"))
                    r_c = ET.SubElement(p_c, _a("r"))
                    t_c = ET.SubElement(r_c, _a("t"))
                    t_c.text = str(val)
                    ET.SubElement(tc, _a("tcPr"))

        slide_xmls.append(
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            + ET.tostring(sld, encoding="utf-8")
        )

    slide_overrides = "".join(
        f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for i in range(1, len(slide_xmls) + 1)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        f"{slide_overrides}"
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    pres_rels_entries = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        for i in range(1, len(slide_xmls) + 1)
    )
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{pres_rels_entries}"
        "</Relationships>"
    )
    sld_ids = "".join(
        f'<p:sldId id="{255 + i}" r:id="rId{i}"/>' for i in range(1, len(slide_xmls) + 1)
    )
    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:presentation xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
        f"<p:sldIdLst>{sld_ids}</p:sldIdLst>"
        '<p:sldSz cx="9144000" cy="6858000" type="screen4x3"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zout.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zout.writestr("ppt/presentation.xml", presentation_xml.encode("utf-8"))
        zout.writestr("ppt/_rels/presentation.xml.rels", pres_rels.encode("utf-8"))
        for i, xml_bytes in enumerate(slide_xmls, start=1):
            zout.writestr(f"ppt/slides/slide{i}.xml", xml_bytes)

    return output_path
