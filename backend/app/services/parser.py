from dataclasses import dataclass
from pathlib import Path
from typing import List
import re

from pypdf import PdfReader

from app.services.doc_legacy import read_doc_structure
from app.services.docx_xml import read_docx_structure
from app.services.ocr_engine import ocr_pdf_page
from app.services.pptx_xml import read_pptx_structure
from app.services.xlsx_xml import parse_xlsx_workbook


@dataclass
class ParsedBlock:
    order_index: int
    block_type: str  # heading | paragraph | table
    section_path: str
    page_num: int
    xml_xpath: str  # e.g. "p:12", "tbl:1", "slide:2:1", "pdf:p1:0"
    raw_text: str


@dataclass
class ParseResult:
    blocks: List[ParsedBlock]
    has_tracked_changes: bool = False
    ocr_pages_count: int = 0


_HEADING_PATTERNS = [
    re.compile(r"^第[一二三四五六七八九十百零\d]+[条章节部分篇]\s*.*$"),
    re.compile(r"^[一二三四五六七八九十]+[、.．]\s*.{1,40}$"),
    re.compile(r"^\d+(\.\d+){0,2}[\s、.．]+.{1,40}$"),
]


def _looks_like_heading(text: str, style_name: str = "") -> bool:
    s = (style_name or "").lower()
    if "heading" in s or "标题" in s or "title" in s:
        return True
    stripped = text.strip()
    if not stripped or len(stripped) > 60:
        return False
    return any(p.match(stripped) for p in _HEADING_PATTERNS)


def parse_docx(file_path: Path) -> ParseResult:
    items, has_tracked = read_docx_structure(file_path)
    blocks: List[ParsedBlock] = []
    current_section = "文档开头"
    order = 0
    approx_chars = 0

    for kind, xml_xpath, style_name, text in items:
        page_num = max(1, (approx_chars // 1200) + 1)
        if kind == "hdr":
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="header",
                    section_path="文档页眉",
                    page_num=1,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        elif kind == "ftr":
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="footer",
                    section_path="文档页脚",
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        elif kind == "p":
            is_heading = _looks_like_heading(text, style_name)
            if is_heading:
                current_section = text[:80]
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="heading" if is_heading else "paragraph",
                    section_path=current_section,
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        else:
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="table",
                    section_path=current_section,
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        if kind not in ("hdr", "ftr"):
            approx_chars += len(text)
        order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=has_tracked)


def parse_pptx(file_path: Path) -> ParseResult:
    items = read_pptx_structure(file_path)
    blocks: List[ParsedBlock] = []
    current_section = "幻灯片首页"
    order = 0

    for slide_num, block_type, xml_xpath, text in items:
        if block_type == "heading":
            current_section = text[:80]
        blocks.append(
            ParsedBlock(
                order_index=order,
                block_type=block_type,
                section_path=current_section,
                page_num=slide_num,
                xml_xpath=xml_xpath,
                raw_text=text,
            )
        )
        order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=False)


def parse_pdf(file_path: Path) -> ParseResult:
    reader = PdfReader(str(file_path))
    blocks: List[ParsedBlock] = []
    current_section = "第 1 页"
    order = 0
    ocr_pages = 0

    for page_idx, page in enumerate(reader.pages, start=1):
        raw_page = (page.extract_text() or "").strip()
        # Low text coverage (< 25 chars) -> likely a scanned image PDF page -> trigger local RapidOCR!
        if len(raw_page) < 25:
            ocr_text = ocr_pdf_page(file_path, page_idx - 1, pypdf_page=page)
            if ocr_text:
                raw_page = ocr_text
                ocr_pages += 1
            elif not raw_page:
                raw_page = (
                    f"[第 {page_idx} 页检测为扫描图片页，当前本地环境未安装 RapidOCR；"
                    f"使用 Docker 部署镜像后将自动启用纯 CPU RapidOCR 识别]"
                )

        paragraphs = [
            p.strip()
            for p in re.split(r"\n{2,}|(?=\n第[一二三四五六七八九十\d]+[条章节])", raw_page)
            if p.strip()
        ]
        if not paragraphs:
            paragraphs = [line.strip() for line in raw_page.splitlines() if line.strip()]
        for p_idx, text in enumerate(paragraphs):
            cleaned = re.sub(r"[ \t]+", " ", text).strip()
            if not cleaned:
                continue
            is_heading = _looks_like_heading(cleaned)
            if is_heading:
                current_section = cleaned[:80]
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="heading" if is_heading else "paragraph",
                    section_path=current_section,
                    page_num=page_idx,
                    xml_xpath=f"pdf:p{page_idx}:{p_idx}",
                    raw_text=cleaned,
                )
            )
            order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=False, ocr_pages_count=ocr_pages)


def parse_text(file_path: Path) -> ParseResult:
    content = file_path.read_text(encoding="utf-8", errors="ignore")
    blocks: List[ParsedBlock] = []
    current_section = "正文"
    order = 0

    for idx, para in enumerate(re.split(r"\n\s*\n", content)):
        text = para.strip()
        if not text:
            continue
        is_heading = text.startswith("#") or _looks_like_heading(text)
        clean_title = text.lstrip("#").strip()
        if is_heading:
            current_section = clean_title[:80]
        blocks.append(
            ParsedBlock(
                order_index=order,
                block_type="heading" if is_heading else "paragraph",
                section_path=current_section,
                page_num=max(1, (order // 12) + 1),
                xml_xpath=f"txt:{idx}",
                raw_text=text,
            )
        )
        order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=False)


def parse_xlsx_as_blocks(file_path: Path) -> ParseResult:
    sheets = parse_xlsx_workbook(file_path)
    blocks: List[ParsedBlock] = []
    order = 0
    for s_idx, sh in enumerate(sheets, start=1):
        blocks.append(
            ParsedBlock(
                order_index=order,
                block_type="heading",
                section_path=sh.name,
                page_num=s_idx,
                xml_xpath=f"sheet:{s_idx}:header",
                raw_text=f"工作表：{sh.name}（共 {len(sh.rows)} 条记录）",
            )
        )
        order += 1
        for r_idx, row in enumerate(sh.rows, start=1):
            parts = [
                f"{sh.headers[c_i]}：{row[c_i]}"
                for c_i in range(min(len(sh.headers), len(row)))
                if row[c_i].strip()
            ]
            if not parts:
                continue
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="paragraph",
                    section_path=sh.name,
                    page_num=s_idx,
                    xml_xpath=f"sheet:{s_idx}:r{r_idx}",
                    raw_text=" | ".join(parts),
                )
            )
            order += 1
    return ParseResult(blocks=blocks, has_tracked_changes=False)


def parse_doc(file_path: Path) -> ParseResult:
    items, has_tracked = read_doc_structure(file_path)
    blocks: List[ParsedBlock] = []
    current_section = "文档开头"
    order = 0
    approx_chars = 0

    for kind, xml_xpath, style_name, text in items:
        page_num = max(1, (approx_chars // 1200) + 1)
        if kind == "hdr":
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="header",
                    section_path="文档页眉",
                    page_num=1,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        elif kind == "ftr":
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="footer",
                    section_path="文档页脚",
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        elif kind == "p":
            is_heading = _looks_like_heading(text, style_name)
            if is_heading:
                current_section = text[:80]
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="heading" if is_heading else "paragraph",
                    section_path=current_section,
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        else:
            blocks.append(
                ParsedBlock(
                    order_index=order,
                    block_type="table",
                    section_path=current_section,
                    page_num=page_num,
                    xml_xpath=xml_xpath,
                    raw_text=text,
                )
            )
        if kind not in ("hdr", "ftr"):
            approx_chars += len(text)
        order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=has_tracked)


def parse_document(file_path: Path) -> ParseResult:
    ext = file_path.suffix.lower()
    if ext == ".doc":
        return parse_doc(file_path)
    if ext == ".docx":
        return parse_docx(file_path)
    if ext == ".pptx":
        return parse_pptx(file_path)
    if ext == ".xlsx":
        return parse_xlsx_as_blocks(file_path)
    if ext == ".pdf":
        return parse_pdf(file_path)
    if ext in {".txt", ".md"}:
        return parse_text(file_path)
    raise ValueError(f"暂不支持的文件格式: {ext}（支持 .doc / .docx / .pptx / .xlsx / .pdf / .txt / .md）")
