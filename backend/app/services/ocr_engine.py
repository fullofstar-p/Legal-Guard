"""
Local Pure-CPU OCR Engine wrapper (RapidOCR ONNX Runtime + PyMuPDF/pypdf image extraction).
Gracefully detects availability so local dev without ONNX wheels still runs cleanly,
while pure-CPU Docker Linux deployments automatically enable full scanned-PDF OCR.
"""
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

try:
    from rapidocr_onnxruntime import RapidOCR  # type: ignore

    _HAS_RAPIDOCR = True
except Exception:
    RapidOCR = None  # type: ignore
    _HAS_RAPIDOCR = False

try:
    import fitz  # type: ignore # PyMuPDF

    _HAS_PYMUPDF = True
except Exception:
    fitz = None  # type: ignore
    _HAS_PYMUPDF = False


@lru_cache(maxsize=1)
def _get_ocr_instance():
    if not _HAS_RAPIDOCR:
        return None
    return RapidOCR()


def get_ocr_capabilities() -> Dict[str, object]:
    return {
        "rapidocr_available": _HAS_RAPIDOCR,
        "pymupdf_available": _HAS_PYMUPDF,
        "scanned_pdf_ready": _HAS_RAPIDOCR,
        "engine_label": (
            "RapidOCR (ONNX 纯CPU就绪)"
            if _HAS_RAPIDOCR
            else "未安装 rapidocr-onnxruntime（Docker 生产镜像已内置，本地仅解析文字型 PDF）"
        ),
    }


def ocr_image_bytes(image_bytes: bytes) -> str:
    """Runs local RapidOCR on raw PNG/JPEG bytes and joins detected lines in reading order."""
    ocr = _get_ocr_instance()
    if ocr is None or not image_bytes:
        return ""
    result, _ = ocr(image_bytes)
    if not result:
        return ""
    lines = [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
    return "\n".join(lines)


def ocr_pdf_page(pdf_path: Path, page_index_0based: int, pypdf_page=None) -> Optional[str]:
    """
    Attempts local OCR on a scanned PDF page:
      1. If PyMuPDF (fitz) + RapidOCR are installed, renders full page at 2x DPI and OCRs it.
      2. Else if RapidOCR is installed and pypdf exposes embedded page images, OCRs each image.
      3. Returns None if OCR engine is unavailable.
    """
    if not _HAS_RAPIDOCR:
        return None

    if _HAS_PYMUPDF:
        try:
            doc = fitz.open(str(pdf_path))
            page = doc.load_page(page_index_0based)
            pix = page.get_pixmap(dpi=180)
            img_bytes = pix.tobytes("png")
            doc.close()
            text = ocr_image_bytes(img_bytes)
            if text.strip():
                return text.strip()
        except Exception:
            pass

    if pypdf_page is not None:
        try:
            parts: List[str] = []
            for img_file in getattr(pypdf_page, "images", []):
                data = getattr(img_file, "data", None)
                if data:
                    t = ocr_image_bytes(data)
                    if t:
                        parts.append(t)
            if parts:
                return "\n".join(parts)
        except Exception:
            pass

    return None
