from dataclasses import dataclass
from pathlib import Path
from typing import List
import re

from pypdf import PdfReader

from app.services.docx_xml import read_docx_structure


@dataclass
class ParsedBlock:
    order_index: int
    block_type: str  # heading | paragraph | table
    section_path: str
    page_num: int
    xml_xpath: str  # e.g. "p:12" or "tbl:1"
    raw_text: str


@dataclass
class ParseResult:
    blocks: List[ParsedBlock]
    has_tracked_changes: bool = False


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
        if kind == "p":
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
        approx_chars += len(text)
        order += 1

    return ParseResult(blocks=blocks, has_tracked_changes=has_tracked)


def parse_pdf(file_path: Path) -> ParseResult:
    reader = PdfReader(str(file_path))
    blocks: List[ParsedBlock] = []
    current_section = "第 1 页"
    order = 0

    for page_idx, page in enumerate(reader.pages, start=1):
        raw_page = (page.extract_text() or "").strip()
        if not raw_page:
            raw_page = f"[第 {page_idx} 页未检测到可选中文字层，若为扫描件请在 Docker 生产环境启用 RapidOCR]"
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

    return ParseResult(blocks=blocks, has_tracked_changes=False)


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


def parse_document(file_path: Path) -> ParseResult:
    ext = file_path.suffix.lower()
    if ext == ".docx":
        return parse_docx(file_path)
    if ext == ".pdf":
        return parse_pdf(file_path)
    if ext in {".txt", ".md"}:
        return parse_text(file_path)
    raise ValueError(f"暂不支持的文件格式: {ext}（Phase 1 支持 .docx / .pdf / .txt / .md）")
