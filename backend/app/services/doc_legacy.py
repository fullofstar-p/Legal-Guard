"""
Pure-Python legacy Microsoft Word (.doc) parser & OLE2 test fixture writer.
Zero C-extension or external Office/LibreOffice dependencies (stdlib only).

Supports all 5 real-world file structures commonly saved with a `.doc` extension:
  1. Disguised OpenXML `.docx` ZIP (`PK\\x03\\x04`) -> delegates to `read_docx_structure`
  2. Authentic OLE2 Compound Binary Word 97-2003 (`[MS-CFB]` + `[MS-DOC]` Fib/Clx Piece Table)
  3. RTF saved as `.doc` (`{\\rtf...`, with GB18030 hex escapes & Unicode `\\uN`)
  4. Word 2003 XML / Flat OPC XML saved as `.doc` (`<?xml` / `<w:wordDocument` / `<pkg:package`)
  5. HTML / MHTML exported from OA/ERP systems as `.doc`
"""
from email import message_from_bytes
from html.parser import HTMLParser
from pathlib import Path
import re
import struct
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

from app.services.docx_xml import read_docx_structure

_CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAXREGSECT = 0xFFFFFFFA
_DIFSECT = 0xFFFFFFFC
_FATSECT = 0xFFFFFFFD
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF

_CTRL_CLEAN_RE = re.compile(r"[\x00-\x06\x08\x0e-\x12\x16-\x1f]")


# ==================== 1. PURE-PYTHON [MS-CFB] OLE2 READER ====================


def _read_cfb_streams(data: bytes) -> Dict[str, bytes]:
    if len(data) < 512 or data[:8] != _CFB_SIGNATURE:
        raise ValueError("不是有效的 OLE2 复合文档格式")

    sector_shift = struct.unpack_from("<H", data, 0x1E)[0]
    if sector_shift not in (9, 12):
        raise ValueError(f"不支持的 OLE2 扇区大小移位: {sector_shift}")
    sector_size = 1 << sector_shift

    mini_shift = struct.unpack_from("<H", data, 0x20)[0]
    mini_size = (1 << mini_shift) if 1 <= mini_shift <= sector_shift else 64

    (
        num_fat_sectors,
        first_dir_sector,
        _tx_sig,
        mini_cutoff,
        first_minifat_sector,
        num_minifat_sectors,
        first_difat_sector,
        num_difat_sectors,
    ) = struct.unpack_from("<8I", data, 0x2C)

    if mini_cutoff == 0:
        mini_cutoff = 4096

    def _sector_bytes(sid: int) -> bytes:
        off = (sid + 1) * sector_size
        if off < 0 or off >= len(data):
            return b""
        return data[off : off + sector_size]

    # Collect DIFAT sector IDs (109 inline + optional chained DIFAT sectors)
    fat_sector_ids: List[int] = [
        sid for sid in struct.unpack_from("<109I", data, 0x4C) if sid <= _MAXREGSECT
    ]
    cur_difat = first_difat_sector
    visited_difat = set()
    entries_per_sector = sector_size // 4
    while (
        num_difat_sectors > 0
        and cur_difat <= _MAXREGSECT
        and cur_difat not in visited_difat
        and len(visited_difat) < num_difat_sectors + 4
    ):
        visited_difat.add(cur_difat)
        sec = _sector_bytes(cur_difat)
        if len(sec) < sector_size:
            break
        vals = struct.unpack_from(f"<{entries_per_sector}I", sec, 0)
        for sid in vals[:-1]:
            if sid <= _MAXREGSECT:
                fat_sector_ids.append(sid)
        cur_difat = vals[-1]

    if num_fat_sectors > 0:
        fat_sector_ids = fat_sector_ids[:num_fat_sectors]

    # Build FAT array
    fat: List[int] = []
    for fsid in fat_sector_ids:
        sec = _sector_bytes(fsid)
        if len(sec) == sector_size:
            fat.extend(struct.unpack_from(f"<{entries_per_sector}I", sec, 0))

    def _read_fat_chain(start_sid: int, max_bytes: Optional[int] = None) -> bytes:
        if start_sid > _MAXREGSECT or not fat:
            return b""
        out = bytearray()
        sid = start_sid
        visited = set()
        while sid <= _MAXREGSECT and sid < len(fat) and sid not in visited:
            visited.add(sid)
            sec = _sector_bytes(sid)
            if not sec:
                break
            out.extend(sec)
            if max_bytes is not None and len(out) >= max_bytes:
                break
            sid = fat[sid]
        return bytes(out[:max_bytes]) if max_bytes is not None else bytes(out)

    dir_bytes = _read_fat_chain(first_dir_sector)
    minifat_bytes = (
        _read_fat_chain(first_minifat_sector)
        if num_minifat_sectors > 0 and first_minifat_sector <= _MAXREGSECT
        else b""
    )
    minifat: List[int] = (
        list(struct.unpack_from(f"<{len(minifat_bytes) // 4}I", minifat_bytes, 0))
        if len(minifat_bytes) >= 4
        else []
    )

    # Parse 128-byte directory entries
    entries: List[Tuple[str, int, int, int]] = []
    for off in range(0, len(dir_bytes) - 127, 128):
        entry = dir_bytes[off : off + 128]
        obj_type = entry[0x42]
        if obj_type == 0:
            continue
        raw_name_len = struct.unpack_from("<H", entry, 0x40)[0]
        name_byte_len = max(0, min(64, raw_name_len) - 2)
        name = entry[:name_byte_len].decode("utf-16le", errors="ignore").rstrip("\x00")
        start_sid = struct.unpack_from("<I", entry, 0x74)[0]
        if sector_shift == 12:
            size = struct.unpack_from("<Q", entry, 0x78)[0]
        else:
            size = struct.unpack_from("<I", entry, 0x78)[0]
        entries.append((name, obj_type, start_sid, size))

    mini_stream = b""
    for _name, obj_type, start_sid, size in entries:
        if obj_type == 5:  # Root Entry holds the mini-stream container
            mini_stream = _read_fat_chain(start_sid, size) if size > 0 else b""
            break

    def _read_minifat_chain(start_sid: int, size: int) -> bytes:
        if start_sid > _MAXREGSECT or not minifat or not mini_stream:
            return b""
        out = bytearray()
        sid = start_sid
        visited = set()
        while sid <= _MAXREGSECT and sid < len(minifat) and sid not in visited:
            visited.add(sid)
            off = sid * mini_size
            if off >= len(mini_stream):
                break
            out.extend(mini_stream[off : off + mini_size])
            if len(out) >= size:
                break
            sid = minifat[sid]
        return bytes(out[:size])

    streams: Dict[str, bytes] = {}
    for name, obj_type, start_sid, size in entries:
        if obj_type != 2 or not name:
            continue
        if size == 0:
            streams[name] = b""
        elif size < mini_cutoff and mini_stream and minifat:
            streams[name] = _read_minifat_chain(start_sid, size)
        else:
            streams[name] = _read_fat_chain(start_sid, size)
    return streams


# ==================== 2. PURE-PYTHON [MS-DOC] PIECE TABLE EXTRACTOR ====================


def _strip_word_fields(text: str) -> str:
    """
    Strips MS-DOC inline field instructions (`\\x13 instr \\x14 visible \\x15`),
    preserving only the visible result text between `\\x14` and `\\x15`.
    """
    out: List[str] = []
    # Stack holds booleans: False = inside instruction part, True = inside visible result part
    stack: List[bool] = []
    for ch in text:
        if ch == "\x13":
            stack.append(False)
        elif ch == "\x14":
            if stack:
                stack[-1] = True
        elif ch == "\x15":
            if stack:
                stack.pop()
        else:
            if not stack or all(stack):
                out.append(ch)
    return "".join(out)


def _split_word_body_into_items(raw_body: str) -> List[Tuple[str, str, str, str]]:
    cleaned = _strip_word_fields(raw_body)
    cleaned = cleaned.replace("\x0b", "\n")
    cleaned = _CTRL_CLEAN_RE.sub("", cleaned)

    items: List[Tuple[str, str, str, str]] = []
    p_idx = 0
    t_idx = 0

    buf: List[str] = []
    cur_row: List[str] = []
    cur_table: List[List[str]] = []

    def _flush_table():
        nonlocal t_idx, cur_table
        if cur_row:
            non_empty = [c for c in cur_row if c]
            if non_empty:
                cur_table.append(list(cur_row))
            cur_row.clear()
        if cur_table:
            lines = [" | ".join(r) for r in cur_table if any(c.strip() for c in r)]
            if lines:
                items.append(("tbl", f"doc:tbl:{t_idx}", "Table", "\n".join(lines)))
                t_idx += 1
            cur_table = []

    def _flush_paragraph(text_str: str):
        nonlocal p_idx
        for line in text_str.split("\n"):
            s = re.sub(r"[ \t]+", " ", line).strip()
            if s:
                items.append(("p", f"doc:p:{p_idx}", "", s))
                p_idx += 1

    for ch in cleaned:
        if ch == "\x07":
            cell_text = re.sub(r"[ \t]+", " ", "".join(buf)).strip()
            buf.clear()
            if cell_text == "" and cur_row:
                # TTP (Table Terminating Paragraph) ends the current table row
                cur_table.append(list(cur_row))
                cur_row.clear()
            else:
                cur_row.append(cell_text)
        elif ch in ("\r", "\x0c"):
            if cur_row:
                # Multi-paragraph cell: keep newline inside cell buffer
                buf.append("\n")
            else:
                para_text = "".join(buf).strip()
                buf.clear()
                if para_text:
                    _flush_table()
                    _flush_paragraph(para_text)
        else:
            buf.append(ch)

    if cur_row or cur_table:
        if buf and cur_row:
            rem = re.sub(r"[ \t]+", " ", "".join(buf)).strip()
            if rem:
                cur_row.append(rem)
            buf.clear()
        _flush_table()

    if buf:
        _flush_paragraph("".join(buf))

    return items


def _extract_word_binary_items(
    streams: Dict[str, bytes],
) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    wdoc = streams.get("WordDocument")
    if not wdoc or len(wdoc) < 64:
        raise ValueError("无效的 Word .doc 文件：缺少 WordDocument 数据流")

    flags = struct.unpack_from("<H", wdoc, 0x0A)[0]
    if flags & 0x0100:
        raise ValueError("该 .doc 文档已设置密码加密，请解除密码保护后重新上传")

    primary_tbl = "1Table" if (flags & 0x0200) else "0Table"
    fallback_tbl = "0Table" if primary_tbl == "1Table" else "1Table"
    tbl_stream = streams.get(primary_tbl) or streams.get(fallback_tbl) or b""

    raw_body = ""
    raw_hdd = ""
    ccp_text = 0
    ccp_ftn = 0
    ccp_hdd = 0

    # Walk dynamic FIB sections per [MS-DOC] spec
    try:
        csw = struct.unpack_from("<H", wdoc, 0x20)[0]
        pos_lw = 0x22 + csw * 2
        if pos_lw + 2 <= len(wdoc):
            cslw = struct.unpack_from("<H", wdoc, pos_lw)[0]
            lw_start = pos_lw + 2
            if cslw >= 4 and lw_start + 16 <= len(wdoc):
                ccp_text = struct.unpack_from("<I", wdoc, lw_start + 12)[0]
            if cslw >= 6 and lw_start + 24 <= len(wdoc):
                ccp_ftn = struct.unpack_from("<I", wdoc, lw_start + 16)[0]
                ccp_hdd = struct.unpack_from("<I", wdoc, lw_start + 20)[0]
            pos_fclcb = lw_start + cslw * 4
            if pos_fclcb + 2 <= len(wdoc):
                cb_fclcb = struct.unpack_from("<H", wdoc, pos_fclcb)[0]
                fclcb_start = pos_fclcb + 2
                if cb_fclcb > 33 and fclcb_start + 34 * 8 <= len(wdoc) and tbl_stream:
                    fc_clx, lcb_clx = struct.unpack_from("<II", wdoc, fclcb_start + 33 * 8)
                    if lcb_clx > 0 and fc_clx + lcb_clx <= len(tbl_stream):
                        clx = tbl_stream[fc_clx : fc_clx + lcb_clx]
                        idx = 0
                        while idx < len(clx) and clx[idx] == 0x01:
                            if idx + 3 > len(clx):
                                break
                            cb_grpprl = struct.unpack_from("<h", clx, idx + 1)[0]
                            idx += 3 + max(0, cb_grpprl)
                        if idx + 5 <= len(clx) and clx[idx] == 0x02:
                            pcdt_len = struct.unpack_from("<I", clx, idx + 1)[0]
                            plc = clx[idx + 5 : idx + 5 + pcdt_len]
                            if len(plc) >= 16:
                                n_pieces = (len(plc) - 4) // 12
                                cps = struct.unpack_from(f"<{n_pieces + 1}I", plc, 0)
                                pcd_base = 4 * (n_pieces + 1)
                                pieces: List[str] = []
                                for k in range(n_pieces):
                                    char_cnt = cps[k + 1] - cps[k]
                                    if char_cnt <= 0:
                                        continue
                                    fc_raw = struct.unpack_from("<I", plc, pcd_base + k * 8 + 2)[0]
                                    is_compressed = bool(fc_raw & 0x40000000)
                                    fc = fc_raw & 0x3FFFFFFF
                                    if is_compressed:
                                        byte_off = fc // 2
                                        chunk = wdoc[byte_off : byte_off + char_cnt].decode(
                                            "cp1252", errors="replace"
                                        )
                                    else:
                                        byte_off = fc
                                        chunk = wdoc[byte_off : byte_off + char_cnt * 2].decode(
                                            "utf-16le", errors="replace"
                                        )
                                    pieces.append(chunk)
                                assembled = "".join(pieces)
                                raw_body = assembled[:ccp_text] if ccp_text > 0 else assembled
                                if ccp_text > 0 and ccp_hdd > 0:
                                    hdd_start = ccp_text + ccp_ftn
                                    raw_hdd = assembled[hdd_start : hdd_start + ccp_hdd]
    except Exception:
        raw_body = ""
        raw_hdd = ""

    # Fallback for Word 6.0 / Word 95 .doc without Clx table
    if not raw_body.strip():
        fc_min, fc_mac = struct.unpack_from("<II", wdoc, 0x18)
        if 0 < fc_min < fc_mac <= len(wdoc):
            slice_bytes = wdoc[fc_min:fc_mac]
            odd_zeros = sum(1 for b in slice_bytes[1::2] if b == 0)
            if len(slice_bytes) >= 4 and odd_zeros > len(slice_bytes) * 0.2:
                raw_body = slice_bytes.decode("utf-16le", errors="ignore")
            else:
                raw_body = slice_bytes.decode("gb18030", errors="ignore")

    header_items: List[Tuple[str, str, str, str]] = []
    if raw_hdd.strip():
        seen_hdd: set = set()
        h_idx = 0
        for _k, _xp, _st, htxt in _split_word_body_into_items(raw_hdd):
            clean_h = htxt.strip()
            if not clean_h or clean_h in seen_hdd:
                continue
            if re.fullmatch(r"(?:第\s*\d*\s*页(?:\s*[/／共]\s*第?\s*\d*\s*页)?|共\s*\d*\s*页|Page\s*\d*|[-—·•\s\d/]+)", clean_h, re.IGNORECASE):
                continue
            seen_hdd.add(clean_h)
            header_items.append(("hdr", f"hdr:doc:{h_idx}", "", clean_h))
            h_idx += 1

    items = header_items + _split_word_body_into_items(raw_body)
    return items, False


# ==================== 3. RTF-AS-.DOC EXTRACTOR ====================

_RTF_SKIP_DESTINATIONS = {
    "fonttbl",
    "colortbl",
    "stylesheet",
    "info",
    "pict",
    "object",
    "header",
    "footer",
    "headerl",
    "headerr",
    "headerf",
    "footerl",
    "footerr",
    "footerf",
    "fldinst",
    "themedata",
    "colorschememapping",
    "datastore",
    "latentstyles",
    "listtable",
    "listoverridetable",
    "rsidtbl",
    "generator",
    "mmathPr",
}


def _extract_rtf_items(raw: bytes) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    text = raw.decode("latin1", errors="ignore")
    n = len(text)
    i = 0

    # Stack entries: (skip_group: bool, uc_count: int)
    stack: List[Tuple[bool, int]] = []
    skip = False
    uc = 1

    hex_buf = bytearray()
    out: List[str] = []

    def _flush_hex():
        if hex_buf:
            out.append(hex_buf.decode("gb18030", errors="replace"))
            hex_buf.clear()

    while i < n:
        ch = text[i]
        if ch == "{":
            _flush_hex()
            stack.append((skip, uc))
            i += 1
        elif ch == "}":
            _flush_hex()
            if stack:
                skip, uc = stack.pop()
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = text[i]
            if nxt in ("\\", "{", "}"):
                _flush_hex()
                if not skip:
                    out.append(nxt)
                i += 1
            elif nxt == "*":
                _flush_hex()
                skip = True
                i += 1
            elif nxt == "'":
                # Hex byte escape \'xx — buffer consecutive bytes so 2-byte GBK decodes cleanly!
                if i + 2 < n:
                    hex_str = text[i + 1 : i + 3]
                    try:
                        bval = int(hex_str, 16)
                        if not skip:
                            hex_buf.append(bval)
                    except ValueError:
                        pass
                    i += 3
                else:
                    i += 1
            elif nxt == "~":
                _flush_hex()
                if not skip:
                    out.append(" ")
                i += 1
            elif nxt in ("\r", "\n"):
                _flush_hex()
                if not skip:
                    out.append("\n")
                i += 1
            elif nxt.isalpha():
                _flush_hex()
                start = i
                while i < n and text[i].isalpha():
                    i += 1
                word = text[start:i]
                num_str = ""
                if i < n and (text[i] == "-" or text[i].isdigit()):
                    num_start = i
                    i += 1
                    while i < n and text[i].isdigit():
                        i += 1
                    num_str = text[num_start:i]
                # Single optional space delimiter after control word
                if i < n and text[i] == " ":
                    i += 1

                if word in _RTF_SKIP_DESTINATIONS:
                    skip = True
                elif word == "uc" and num_str:
                    try:
                        uc = max(0, int(num_str))
                    except ValueError:
                        pass
                elif not skip:
                    if word == "u" and num_str:
                        try:
                            cp = int(num_str)
                            if cp < 0:
                                cp += 65536
                            out.append(chr(cp))
                        except Exception:
                            pass
                        # Skip `uc` fallback characters immediately following \uN
                        skipped = 0
                        while skipped < uc and i < n:
                            if text[i] == "\\" and i + 3 < n and text[i + 1] == "'":
                                i += 4
                            elif text[i] in ("{", "}"):
                                break
                            else:
                                i += 1
                            skipped += 1
                    elif word in ("par", "line", "row"):
                        out.append("\n")
                    elif word in ("cell", "tab"):
                        out.append(" | ")
            else:
                _flush_hex()
                i += 1
        elif ch in ("\r", "\n"):
            i += 1
        else:
            _flush_hex()
            if not skip:
                out.append(ch)
            i += 1

    _flush_hex()
    full_text = "".join(out)

    items: List[Tuple[str, str, str, str]] = []
    p_idx = 0
    for line in full_text.splitlines():
        s = re.sub(r"[ \t]+", " ", line).strip(" |")
        if s:
            items.append(("p", f"doc:p:{p_idx}", "", s))
            p_idx += 1
    return items, False


# ==================== 4. WORD 2003 XML / FLAT OPC XML EXTRACTOR ====================


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_word_xml_items(raw: bytes) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    text = raw.decode("utf-8-sig", errors="ignore")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        text = raw.decode("gb18030", errors="ignore")
        root = ET.fromstring(text)

    has_tracked = False
    for el in root.iter():
        if _local_tag(el.tag) in ("ins", "del"):
            has_tracked = True
            break

    # Find <w:body> node (or fall back to root)
    body = None
    for el in root.iter():
        if _local_tag(el.tag) == "body":
            body = el
            break
    container = body if body is not None else root

    def _p_text(p_el: ET.Element) -> Tuple[str, str]:
        style = ""
        parts: List[str] = []
        for sub in p_el.iter():
            lt = _local_tag(sub.tag)
            if lt == "pStyle":
                for k, v in sub.attrib.items():
                    if k.endswith("val") or k == "val":
                        style = v
            elif lt == "t" and sub.text:
                parts.append(sub.text)
            elif lt == "tab":
                parts.append("\t")
            elif lt == "br":
                parts.append("\n")
        return style, "".join(parts).strip()

    items: List[Tuple[str, str, str, str]] = []
    p_idx = 0
    t_idx = 0
    for child in container:
        lt = _local_tag(child.tag)
        if lt == "p":
            style, ptxt = _p_text(child)
            if ptxt:
                items.append(("p", f"doc:p:{p_idx}", style, ptxt))
                p_idx += 1
        elif lt == "tbl":
            rows_out: List[str] = []
            for tr in child:
                if _local_tag(tr.tag) != "tr":
                    continue
                cells: List[str] = []
                for tc in tr:
                    if _local_tag(tc.tag) != "tc":
                        continue
                    cparts = []
                    for sub_p in tc.iter():
                        if _local_tag(sub_p.tag) == "p":
                            _, ct = _p_text(sub_p)
                            if ct:
                                cparts.append(ct)
                    cells.append(" ".join(cparts).strip())
                if any(cells):
                    rows_out.append(" | ".join(cells))
            if rows_out:
                items.append(("tbl", f"doc:tbl:{t_idx}", "Table", "\n".join(rows_out)))
                t_idx += 1
    return items, has_tracked


# ==================== 5. HTML / MHTML OA-EXPORTED .DOC EXTRACTOR ====================


class _SimpleHTMLDocParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items: List[Tuple[str, str, str, str]] = []
        self._p_idx = 0
        self._t_idx = 0
        self._skip_depth = 0
        self._in_table = 0
        self._cur_table: List[List[str]] = []
        self._cur_row: List[str] = []
        self._in_cell = False
        self._cell_buf: List[str] = []
        self._block_buf: List[str] = []
        self._block_style = ""

    def _flush_block(self):
        text = re.sub(r"\s+", " ", "".join(self._block_buf)).strip()
        self._block_buf.clear()
        if text:
            self.items.append(("p", f"doc:p:{self._p_idx}", self._block_style, text))
            self._p_idx += 1
        self._block_style = ""

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        if t in ("script", "style", "head", "title"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "table":
            self._flush_block()
            self._in_table += 1
            if self._in_table == 1:
                self._cur_table = []
        elif t == "tr" and self._in_table == 1:
            self._cur_row = []
        elif t in ("td", "th") and self._in_table == 1:
            self._in_cell = True
            self._cell_buf = []
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6") and self._in_table == 0:
            self._flush_block()
            self._block_style = "Heading"
        elif t in ("p", "div", "li") and self._in_table == 0:
            self._flush_block()
        elif t == "br":
            if self._in_cell:
                self._cell_buf.append(" ")
            elif self._in_table == 0:
                self._block_buf.append("\n")

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in ("script", "style", "head", "title"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0:
            return
        if t in ("td", "th") and self._in_table == 1:
            cell = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            self._cur_row.append(cell)
            self._cell_buf = []
            self._in_cell = False
        elif t == "tr" and self._in_table == 1:
            if any(self._cur_row):
                self._cur_table.append(list(self._cur_row))
            self._cur_row = []
        elif t == "table" and self._in_table > 0:
            if self._in_table == 1 and self._cur_table:
                txt = "\n".join(" | ".join(r) for r in self._cur_table)
                self.items.append(("tbl", f"doc:tbl:{self._t_idx}", "Table", txt))
                self._t_idx += 1
                self._cur_table = []
            self._in_table -= 1
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li") and self._in_table == 0:
            self._flush_block()

    def handle_data(self, data: str):
        if self._skip_depth > 0 or not data:
            return
        if self._in_cell:
            self._cell_buf.append(data)
        elif self._in_table == 0:
            self._block_buf.append(data)

    def finalize(self):
        self._flush_block()
        return self.items


def _extract_html_items(raw: bytes) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    html_bytes = raw
    head_lower = raw[:2048].lower()
    if b"mime-version:" in head_lower and b"multipart" in head_lower:
        msg = message_from_bytes(raw)
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    html_bytes = payload
                    break

    html_str = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            html_str = html_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not html_str:
        html_str = html_bytes.decode("utf-8", errors="ignore")

    parser = _SimpleHTMLDocParser()
    parser.feed(html_str)
    return parser.finalize(), False


# ==================== PUBLIC ENTRYPOINT ====================


def read_doc_structure(file_path: Path) -> Tuple[List[Tuple[str, str, str, str]], bool]:
    """
    Universal pure-Python `.doc` structure reader.
    Returns `(items, has_tracked_changes)` matching `read_docx_structure`.
    """
    raw = file_path.read_bytes()
    if not raw:
        return [], False

    # 1. Disguised .docx ZIP renamed to .doc
    if raw[:4] == b"PK\x03\x04":
        return read_docx_structure(file_path)

    # 2. Authentic OLE2 Compound Binary Word 97-2003 .doc
    if raw[:8] == _CFB_SIGNATURE:
        streams = _read_cfb_streams(raw)
        return _extract_word_binary_items(streams)

    stripped = raw.lstrip()
    head_lower = stripped[:2048].lower()

    # 3. RTF saved as .doc
    if head_lower.startswith(b"{\\rtf"):
        return _extract_rtf_items(raw)

    # 4. Word 2003 XML / Flat OPC XML saved as .doc
    if (
        head_lower.startswith(b"<?xml")
        or head_lower.startswith(b"<w:worddocument")
        or head_lower.startswith(b"<pkg:package")
    ):
        return _extract_word_xml_items(raw)

    # 5. HTML / MHTML exported as .doc (common in Chinese OA/ERP systems)
    if (
        b"<html" in head_lower
        or b"<!doctype html" in head_lower
        or b"mime-version:" in head_lower
    ):
        return _extract_html_items(raw)

    # 6. Plain text fallback (e.g. text file renamed .doc)
    decoded = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded:
        printable = sum(1 for c in decoded if c.isprintable() or c in "\r\n\t")
        if len(decoded) > 0 and (printable / len(decoded)) >= 0.85:
            items: List[Tuple[str, str, str, str]] = []
            p_idx = 0
            for para in re.split(r"\r?\n\s*\r?\n|\r?\n", decoded):
                s = para.strip()
                if s:
                    items.append(("p", f"doc:p:{p_idx}", "", s))
                    p_idx += 1
            if items:
                return items, False

    raise ValueError("无法识别该 .doc 文件内容结构，请确认文件未损坏")


# ==================== PURE-PYTHON OLE2 .DOC TEST FIXTURE WRITER ====================


def write_simple_doc_ole2(
    output_path: Path,
    elements: List[Tuple[str, object]],
) -> Path:
    """
    Generates a standards-compliant 512-byte-sector `[MS-CFB] + [MS-DOC]` binary `.doc` file
    (UTF-16LE WordDocument stream + MiniStream `1Table` Clx piece descriptor) for testing.
    Supports `("title" | "h1" | "p", str)` and `("table", List[List[str]])`.
    """
    parts: List[str] = []
    for kind, content in elements:
        if kind == "table":
            rows = content  # type: ignore[assignment]
            for row in rows:
                parts.append("".join(f"{cell}\x07" for cell in row) + "\x07")
        else:
            parts.append(f"{content}\r")

    full_text = "".join(parts)
    utf16_bytes = full_text.encode("utf-16le")

    # Build 21-byte Clx (`Pcdt` with 1 uncompressed UTF-16LE piece at offset 0x0400)
    text_offset = 0x0400
    plc_pcd = (
        struct.pack("<II", 0, len(full_text))
        + struct.pack("<HIH", 0, text_offset, 0)
    )
    clx_bytes = b"\x02" + struct.pack("<I", len(plc_pcd)) + plc_pcd  # 21 bytes (< 4096 -> MiniStream)

    # Build WordDocument stream (1024-byte FIB + UTF-16LE text, padded >= 4096 bytes for regular FAT)
    fib = bytearray(text_offset)
    struct.pack_into("<HH", fib, 0x00, 0xA5EC, 0x00C1)  # wIdent, nFib
    struct.pack_into("<H", fib, 0x0A, 0x0200)  # flags: fWhichTblStm = 1 ("1Table")
    struct.pack_into("<II", fib, 0x18, text_offset, text_offset + len(utf16_bytes))
    struct.pack_into("<H", fib, 0x20, 14)  # csw
    struct.pack_into("<H", fib, 0x3E, 22)  # cslw
    struct.pack_into("<I", fib, 0x4C, len(full_text))  # ccpText
    struct.pack_into("<H", fib, 0x98, 93)  # cbRgFcLcb
    struct.pack_into("<II", fib, 0x1A2, 0, len(clx_bytes))  # fcClx, lcbClx

    wdoc_raw = bytes(fib) + utf16_bytes
    wdoc_size = max(4096, len(wdoc_raw))
    wdoc_padded_len = ((wdoc_size + 511) // 512) * 512
    wdoc_sectors_data = wdoc_raw.ljust(wdoc_padded_len, b"\x00")
    k = wdoc_padded_len // 512

    def _dir_entry(
        name: str,
        obj_type: int,
        left: int,
        right: int,
        child: int,
        start_sid: int,
        size: int,
    ) -> bytes:
        ent = bytearray(128)
        if name:
            encoded = (name + "\x00").encode("utf-16le")
            ent[: len(encoded)] = encoded
            struct.pack_into("<H", ent, 0x40, len(encoded))
        ent[0x42] = obj_type
        ent[0x43] = 1  # black node
        struct.pack_into("<III", ent, 0x44, left, right, child)
        struct.pack_into("<II", ent, 0x74, start_sid, size)
        return bytes(ent)

    # Sector 0: Directory (4 entries x 128 bytes)
    dir_sector = (
        _dir_entry("Root Entry", 5, _FREESECT, _FREESECT, 1, 2, 512)
        + _dir_entry("WordDocument", 2, 2, _FREESECT, _FREESECT, 3, wdoc_size)
        + _dir_entry("1Table", 2, _FREESECT, _FREESECT, _FREESECT, 0, len(clx_bytes))
        + _dir_entry("", 0, _FREESECT, _FREESECT, _FREESECT, 0, 0)
    )

    # Sector 1: MiniFAT (entry 0 -> ENDOFCHAIN)
    minifat_entries = [_ENDOFCHAIN] + [_FREESECT] * 127
    minifat_sector = struct.pack("<128I", *minifat_entries)

    # Sector 2: Root Entry MiniStream (holds `1Table` Clx at mini-sector 0)
    ministream_sector = clx_bytes.ljust(512, b"\x00")

    # Sector 3 + k: FAT sector (supports up to 120 WordDocument sectors = 60 KB test docs)
    fat_sid = 3 + k
    fat_entries = [_FREESECT] * 128
    fat_entries[0] = _ENDOFCHAIN  # Directory
    fat_entries[1] = _ENDOFCHAIN  # MiniFAT
    fat_entries[2] = _ENDOFCHAIN  # MiniStream
    for s in range(3, 3 + k - 1):
        fat_entries[s] = s + 1
    fat_entries[3 + k - 1] = _ENDOFCHAIN
    fat_entries[fat_sid] = _FATSECT
    fat_sector = struct.pack("<128I", *fat_entries)

    # 512-byte CFB Header
    header = bytearray(512)
    header[0:8] = _CFB_SIGNATURE
    struct.pack_into("<HHHHH", header, 0x18, 0x003E, 0x0003, 0xFFFE, 9, 6)
    struct.pack_into(
        "<9I",
        header,
        0x28,
        0,  # csectDir (v3 = 0)
        1,  # csectFat
        0,  # sectDirStart
        0,  # txSig
        4096,  # ulMiniSectorCutoff
        1,  # sectMiniFatStart
        1,  # csectMiniFat
        _ENDOFCHAIN,  # sectDifatStart
        0,  # csectDifat
    )
    difat = [fat_sid] + [_FREESECT] * 108
    struct.pack_into("<109I", header, 0x4C, *difat)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(
        bytes(header)
        + dir_sector
        + minifat_sector
        + ministream_sector
        + wdoc_sectors_data
        + fat_sector
    )
    return output_path
