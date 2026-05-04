"""
services/pdf_extractor.py
Extracts raw text from academic calendar PDFs.
- Primary: pdfplumber (works on text-based PDFs)
- Fallback: pytesseract OCR (works on scanned/image PDFs)
"""

import os
import uuid
import logging
import tempfile

logger = logging.getLogger("acadease.pdf")

# Match pdf_router minimum usable text — avoids falling through to slow OCR when
# pdfplumber already got enough for the pipeline (table PDFs often yield 30–99 chars).
MIN_PDFPLUMBER_CHARS = 30
# OCR is expensive; cap cost so uploads cannot appear to hang indefinitely.
MAX_OCR_PAGES = 25
OCR_RENDER_DPI = 150


def extract_text_pdfplumber(pdf_path: str) -> str:
    """
    Extract text from a text-based PDF using pdfplumber.
    Returns empty string if extraction fails.
    """
    try:
        import pdfplumber

        full_text = ""
        with pdfplumber.open(pdf_path) as pdf:
            logger.info(f"[PDF] Opened: {len(pdf.pages)} pages")
            for i, page in enumerate(pdf.pages):
                page_text = page.extract_text()
                if page_text:
                    full_text += f"\n--- PAGE {i+1} ---\n{page_text}"

        logger.info(f"[PDF] pdfplumber extracted {len(full_text)} chars")
        return full_text

    except ImportError:
        logger.warning("[PDF] pdfplumber not installed, skipping")
        return ""
    except Exception as e:
        logger.error(f"[PDF] pdfplumber error: {e}")
        return ""


def extract_text_tesseract(pdf_path: str) -> str:
    """
    OCR fallback for scanned PDFs using pytesseract + Pillow.
    Converts each PDF page to an image, then runs OCR.
    """
    try:
        import pytesseract
        from PIL import Image
        import fitz  # PyMuPDF — renders PDF pages as images

        full_text = ""
        doc = fitz.open(pdf_path)
        try:
            logger.info(f"[OCR] Opened: {len(doc)} pages via PyMuPDF")

            n_pages = min(len(doc), MAX_OCR_PAGES)
            if len(doc) > MAX_OCR_PAGES:
                logger.warning(
                    f"[OCR] PDF has {len(doc)} pages; OCR limited to first {MAX_OCR_PAGES} pages"
                )

            scale = OCR_RENDER_DPI / 72.0
            mat = fitz.Matrix(scale, scale)

            for i in range(n_pages):
                page = doc[i]
                pix = page.get_pixmap(matrix=mat)
                img_path = os.path.join(
                    tempfile.gettempdir(), f"acadease_{uuid.uuid4().hex}_p{i}.png"
                )
                try:
                    pix.save(img_path)
                    img = Image.open(img_path)
                    text = pytesseract.image_to_string(img, lang="eng")
                    full_text += f"\n--- PAGE {i+1} ---\n{text}"
                finally:
                    if os.path.isfile(img_path):
                        try:
                            os.remove(img_path)
                        except OSError:
                            pass

            logger.info(f"[OCR] Tesseract extracted {len(full_text)} chars")
            return full_text
        finally:
            doc.close()

    except ImportError as e:
        logger.warning(f"[OCR] Missing dependency: {e}")
        return ""
    except Exception as e:
        logger.error(f"[OCR] Tesseract error: {e}")
        return ""


def extract_text_from_pdf(pdf_path: str) -> tuple[str, str]:
    """
    Main entry point. Tries pdfplumber first, falls back to OCR.
    Returns: (extracted_text, method_used)
    """
    logger.info(f"[PDF] Starting extraction: {pdf_path}")

    # Attempt 1: pdfplumber (fast, accurate for text PDFs)
    text = extract_text_pdfplumber(pdf_path)

    # If we got enough text for downstream validation, skip OCR (see MIN_PDFPLUMBER_CHARS).
    if text and len(text.strip()) >= MIN_PDFPLUMBER_CHARS:
        return text, "pdfplumber"

    logger.info("[PDF] pdfplumber got insufficient text, trying OCR fallback...")

    # Attempt 2: Tesseract OCR (for scanned PDFs)
    text = extract_text_tesseract(pdf_path)

    if text and len(text.strip()) >= MIN_PDFPLUMBER_CHARS:
        return text, "tesseract_ocr"

    # Both failed
    logger.error("[PDF] Both extraction methods failed or returned empty text")
    return "", "none"
