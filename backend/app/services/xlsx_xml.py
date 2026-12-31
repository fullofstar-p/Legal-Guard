"""
Pure-Python OpenXML (.xlsx) multi-sheet parser & writer using stdlib zipfile + ElementTree.
- Zero openpyxl / lxml C-extension dependencies (works cleanly on Python 3.11–3.15).
- Properly resolves cell column indices (A, B, ..., AA) so blank cells never shift columns.
- Forward-fills merged cells (critical for Chinese enterprise compliance sheets where
  '业务领域' or '业务类别' cells are vertically merged across rows!).
- Auto-detects header rows and maps standard GB/T 35770 / ISO 37301 compliance columns:
  序号 | 风险编号 | 业务领域 | 业务类别 | 合规义务 | 合规风险 | 风险等级 | 义务溯源 | 溯源类型 | 归口部门
"""
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _m(tag: str) -> str:
    return f"{{{MAIN_NS}}}{tag}"


def col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def index_to_col_letters(idx: int) -> str:
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(ord("A") + rem) + res
    return res


def _parse_cell_ref(ref: str) -> Optional[Tuple[int, int]]:
    m = _CELL_REF_RE.match(ref or "")
    if not m:
        return None
    col_idx = col_letters_to_index(m.group(1))
    row_idx = int(m.group(2)) - 1  # 0-based
    return row_idx, col_idx


@dataclass
class ParsedSheet:
    name: str
    headers: List[str]
    header_row_index: int  # 0-based row index of detected headers
    rows: List[List[str]]  # Data rows below header_row_index (merged cells forward-filled)
    suggested_mapping: Dict[str, Optional[int]]


def _clean_excel_cell_text(raw: str) -> str:
    """Normalize Excel XML line breaks & escape artifacts (_x000D_) cleanly."""
    if not raw:
        return ""
    s = raw.replace("_x000D_", "\n").replace("\r\n", "\n").replace("\r", "\n")
    return s.strip()


def normalize_multi_value_cell(raw: str, sep: str = "、") -> str:
    """
    Normalize multi-line / multi-space Excel cells (e.g. `归口部门`:
    '经营管理部\\n资产管理部\\n运输管理部' or '资产管理部         运输管理部')
    into clean delimiter-separated values ('经营管理部、资产管理部、运输管理部').
    """
    cleaned = _clean_excel_cell_text(raw)
    if not cleaned:
        return ""
    parts = re.split(r"[\n\t]+|[ \u3000]{2,}|[、，,;/；]+", cleaned)
    seen: List[str] = []
    for p in parts:
        item = p.strip()
        if item and item not in seen:
            seen.append(item)
    return sep.join(seen)


def _read_shared_strings(zin: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in zin.namelist():
        return []
    root = ET.fromstring(zin.read("xl/sharedStrings.xml"))
    out: List[str] = []
    for si in root.findall(_m("si")):
        # Handles both plain <t> and rich-text <r><t>...</t></r>
        parts = [t.text or "" for t in si.iter(_m("t"))]
        out.append(_clean_excel_cell_text("".join(parts)))
    return out


def _get_ordered_sheets(zin: zipfile.ZipFile) -> List[Tuple[str, str]]:
    """Returns list of (sheet_name, zip_path) in exact workbook tab order."""
    names = set(zin.namelist())
    if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
        sheets = sorted(n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n))
        return [(f"Sheet{i+1}", p) for i, p in enumerate(sheets)]

    wb_root = ET.fromstring(zin.read("xl/workbook.xml"))
    rels_root = ET.fromstring(zin.read("xl/_rels/workbook.xml.rels"))
    rid_to_target = {
        rel.get("Id", ""): rel.get("Target", "")
        for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship")
    }

    result: List[Tuple[str, str]] = []
    sheets_el = wb_root.find(_m("sheets"))
    if sheets_el is not None:
        for sh in sheets_el.findall(_m("sheet")):
            sname = sh.get("name", "Sheet")
            rid = sh.get(f"{{{REL_NS}}}id", "")
            target = rid_to_target.get(rid, "")
            if not target:
                continue
            norm = target.lstrip("/")
            if not norm.startswith("xl/"):
                norm = f"xl/{norm}"
            if norm in names:
                result.append((sname, norm))
    return result


def _parse_sheet_grid(sheet_xml: bytes, shared_strings: List[str]) -> List[List[str]]:
    root = ET.fromstring(sheet_xml)
    sheet_data = root.find(_m("sheetData"))
    if sheet_data is None:
        return []

    cells: Dict[Tuple[int, int], str] = {}
    max_row = -1
    max_col = -1

    for row_el in sheet_data.findall(_m("row")):
        row_num_attr = row_el.get("r")
        fallback_row = int(row_num_attr) - 1 if (row_num_attr and row_num_attr.isdigit()) else max_row + 1
        col_cursor = 0
        for c_el in row_el.findall(_m("c")):
            ref = c_el.get("r")
            parsed_ref = _parse_cell_ref(ref) if ref else None
            if parsed_ref is not None:
                r_idx, c_idx = parsed_ref
                col_cursor = c_idx + 1
            else:
                r_idx, c_idx = fallback_row, col_cursor
                col_cursor += 1

            ctype = c_el.get("t", "")
            val = ""
            if ctype == "inlineStr":
                val = "".join(t.text or "" for t in c_el.iter(_m("t")))
            else:
                v_el = c_el.find(_m("v"))
                raw_v = (v_el.text or "").strip() if v_el is not None else ""
                if ctype == "s" and raw_v.isdigit():
                    s_idx = int(raw_v)
                    val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                elif ctype == "b":
                    val = "TRUE" if raw_v == "1" else "FALSE"
                else:
                    val = raw_v

            cleaned = _clean_excel_cell_text(val)
            if cleaned:
                cells[(r_idx, c_idx)] = cleaned
                if r_idx > max_row:
                    max_row = r_idx
                if c_idx > max_col:
                    max_col = c_idx

    if max_row < 0 or max_col < 0:
        return []

    # Forward-fill merged cell ranges so grouped fields like 业务领域 / 业务类别 stay populated on every row
    merge_cells = root.find(_m("mergeCells"))
    if merge_cells is not None:
        for mc in merge_cells.findall(_m("mergeCell")):
            mref = mc.get("ref", "")
            if ":" not in mref:
                continue
            start_s, end_s = mref.split(":", 1)
            p1, p2 = _parse_cell_ref(start_s), _parse_cell_ref(end_s)
            if not p1 or not p2:
                continue
            r1, c1 = p1
            r2, c2 = p2
            anchor_val = cells.get((r1, c1), "")
            if not anchor_val:
                continue
            for rr in range(r1, min(r2, max_row) + 1):
                for cc in range(c1, min(c2, max_col) + 1):
                    if (rr, cc) not in cells:
                        cells[(rr, cc)] = anchor_val

    grid: List[List[str]] = []
    for r in range(max_row + 1):
        row_vals = [cells.get((r, c), "") for c in range(max_col + 1)]
        if any(row_vals):
            grid.append(row_vals)
    return grid


_HEADER_HINTS = {
    "rule_code": ["风险编号", "规则编号", "编号", "条款编号", "编码", "code", "id"],
    "domain": ["业务领域", "所属领域", "领域", "模块", "主题"],
    "category": ["业务类别", "规则分类", "风险类别", "分类", "类别", "审查维度", "子领域"],
    "title": ["审查要点", "规则标题", "审查项", "风险名称", "事项", "条款名称", "标题"],
    "standard_desc": ["合规义务", "合规标准", "合规要求", "审查标准", "制度要求", "义务内容", "标准"],
    "redline_desc": ["合规风险", "不合规红线", "风险描述", "红线", "违规情形", "风险点", "不合规情形"],
    "default_severity": ["风险等级", "严重程度", "等级", "级别", "优先级", "severity"],
    "legal_source": ["义务溯源", "法规依据", "制度依据", "法律依据", "出处", "来源", "依据"],
    "source_type": ["溯源类型", "依据类型", "法规类型", "来源类型"],
    "owner_department": ["归口部门", "责任部门", "牵头部门", "主责部门", "主管部门", "部门"],
}


def detect_column_mapping(headers: List[str]) -> Dict[str, Optional[int]]:
    """Auto-maps Chinese enterprise compliance Excel headers to internal ComplianceRule fields."""
    mapping: Dict[str, Optional[int]] = {k: None for k in _HEADER_HINTS}
    used: set[int] = set()

    # Pass 1: exact normalized match
    for field, hints in _HEADER_HINTS.items():
        for idx, h in enumerate(headers):
            if idx in used:
                continue
            h_norm = re.sub(r"\s+", "", h).lower()
            if any(h_norm == hint.lower() for hint in hints):
                mapping[field] = idx
                used.add(idx)
                break

    # Pass 2: substring match
    for field, hints in _HEADER_HINTS.items():
        if mapping[field] is not None:
            continue
        for idx, h in enumerate(headers):
            if idx in used:
                continue
            h_norm = re.sub(r"\s+", "", h).lower()
            if any(hint.lower() in h_norm for hint in hints):
                mapping[field] = idx
                used.add(idx)
                break

    return mapping


def _find_header_row(grid: List[List[str]]) -> int:
    """Finds the most likely header row among the top 6 rows (skips decorative title banners)."""
    best_idx = 0
    best_score = -1
    for r_idx, row in enumerate(grid[:6]):
        non_empty = [c for c in row if c.strip()]
        if len(non_empty) < 2:
            continue
        mapping = detect_column_mapping(row)
        matched_fields = sum(1 for v in mapping.values() if v is not None)
        score = matched_fields * 10 + min(len(non_empty), 10)
        if score > best_score:
            best_score = score
            best_idx = r_idx
    return best_idx


def parse_xlsx_workbook(file_path: Path) -> List[ParsedSheet]:
    """Parses all non-empty sheets of an .xlsx workbook with auto header & column detection."""
    with zipfile.ZipFile(file_path, "r") as zin:
        shared_strings = _read_shared_strings(zin)
        ordered_sheets = _get_ordered_sheets(zin)

        parsed_sheets: List[ParsedSheet] = []
        for sname, spath in ordered_sheets:
            grid = _parse_sheet_grid(zin.read(spath), shared_strings)
            if len(grid) < 2:
                continue
            h_idx = _find_header_row(grid)
            raw_headers = grid[h_idx]
            # Trim trailing blank columns
            last_non_empty = max(
                (i for i, h in enumerate(raw_headers) if h.strip()),
                default=len(raw_headers) - 1,
            )
            col_len = last_non_empty + 1
            headers = [
                raw_headers[i].strip() or f"列{index_to_col_letters(i)}"
                for i in range(col_len)
            ]
            data_rows: List[List[str]] = []
            for row in grid[h_idx + 1 :]:
                padded = [row[i].strip() if i < len(row) else "" for i in range(col_len)]
                if any(padded):
                    data_rows.append(padded)

            if not data_rows:
                continue
            parsed_sheets.append(
                ParsedSheet(
                    name=sname,
                    headers=headers,
                    header_row_index=h_idx,
                    rows=data_rows,
                    suggested_mapping=detect_column_mapping(headers),
                )
            )
        return parsed_sheets


def normalize_severity(raw: str) -> str:
    s = (raw or "").strip().upper()
    if any(k in s for k in ("高", "重大", "极高", "红线", "严重", "HIGH", "CRITICAL", "A级", "Ⅰ")):
        return "HIGH"
    if any(k in s for k in ("低", "轻微", "一般", "LOW", "C级", "Ⅲ")):
        return "LOW"
    return "MEDIUM"


def write_simple_xlsx(output_path: Path, sheets: List[Tuple[str, List[List[str]]]]) -> Path:
    """Writes a clean multi-sheet .xlsx file using pure OpenXML (used for testing & sample export)."""
    ET.register_namespace("", MAIN_NS)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    sheet_xmls: List[Tuple[str, bytes]] = []
    for sname, rows in sheets:
        ws = ET.Element(_m("worksheet"))
        sd = ET.SubElement(ws, _m("sheetData"))
        for r_idx, row in enumerate(rows, start=1):
            r_el = ET.SubElement(sd, _m("row"), {"r": str(r_idx)})
            for c_idx, val in enumerate(row):
                ref = f"{index_to_col_letters(c_idx)}{r_idx}"
                c_el = ET.SubElement(r_el, _m("c"), {"r": ref, "t": "inlineStr"})
                is_el = ET.SubElement(c_el, _m("is"))
                t_el = ET.SubElement(is_el, _m("t"))
                t_el.text = str(val)
        xml_bytes = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(ws, encoding="utf-8")
        sheet_xmls.append((sname, xml_bytes))

    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheet_xmls) + 1)
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{overrides}</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_sheets = "".join(
        f'<sheet name="{sname}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (sname, _) in enumerate(sheet_xmls, start=1)
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}"><sheets>{wb_sheets}</sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheet_xmls) + 1)
        )
        + "</Relationships>"
    )

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", ct_xml.encode("utf-8"))
        zout.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zout.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))
        zout.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        for i, (_, xml_b) in enumerate(sheet_xmls, start=1):
            zout.writestr(f"xl/worksheets/sheet{i}.xml", xml_b)
    return output_path
