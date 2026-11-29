"""Optional image OCR using EasyOCR.

EasyOCR is not a core dependency: it is imported lazily, so the app and the
test suite run without it. Install with: pip install -r requirements-ocr.txt
"""
import importlib.util
import io
import logging
import threading

logger = logging.getLogger(__name__)

MAX_IMAGE_PIXELS = 25_000_000
OCR_LANGUAGES = ["en"]

_reader = None
_lock = threading.Lock()


class OcrUnavailableError(RuntimeError):
    """EasyOCR is not installed."""


class ImageTooLargeError(ValueError):
    """Image exceeds the pixel limit."""


def ocr_available() -> bool:
    return importlib.util.find_spec("easyocr") is not None


def _check_dimensions(data: bytes) -> None:
    from PIL import Image  # installed together with EasyOCR

    with Image.open(io.BytesIO(data)) as img:
        width, height = img.size
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageTooLargeError(
            f"image is {width}x{height}px; the limit is {MAX_IMAGE_PIXELS // 1_000_000} megapixels."
        )


def _get_reader():
    global _reader
    if _reader is None:
        import easyocr

        logger.info("Loading EasyOCR model (the first use may download model files)...")
        _reader = easyocr.Reader(OCR_LANGUAGES, gpu=False)
    return _reader


def read_image_text(data: bytes) -> str:
    """Return the text found in an image, one detected block per line."""
    if not ocr_available():
        raise OcrUnavailableError(
            "Image OCR is not installed. Install it with: pip install -r requirements-ocr.txt"
        )
    _check_dimensions(data)
    with _lock:
        lines = _get_reader().readtext(data, detail=0, paragraph=True)
    return "\n".join(line.strip() for line in lines if line.strip())