"""Read evidence files (read-only) and pull out common identifiers."""
import os
import re
import subprocess
import tempfile

PATTERNS = {
    "phone": r"(?<!\d)(?:\+?91[- ]?)?([6-9]\d{9})(?!\d)",
    "imei": r"(?<!\d)(\d{15})(?!\d)",
    "ip": r"(?<![\d.])((?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d))(?![\d.])",
    "email": r"([\w.+-]+@[\w-]+\.[\w.-]*\w)",
    "ifsc": r"\b([A-Z]{4}0[A-Z0-9]{6})\b",
}


def extract_text(path):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".txt", ".csv", ".json", ".log"):
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                return f.read()
        if ext == ".pdf":
            from pypdf import PdfReader
            return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    except Exception as e:
        print(f"Could not read {path}: {e}")
    return ""


def find_identifiers(text):
    return {(kind, value) for kind, pattern in PATTERNS.items()
            for value in re.findall(pattern, text)}


IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
READABLE = (".txt", ".csv", ".json", ".log", ".pdf") + IMAGES


def ocr_file(path):
    import pytesseract
    from PIL import Image
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGES:
        return pytesseract.image_to_string(Image.open(path))
    if ext == ".pdf":
        text = extract_text(path)
        if text.strip():
            return text
        with tempfile.TemporaryDirectory() as tmp:  # scanned PDF: render pages, then OCR
            subprocess.run(["pdftoppm", "-r", "200", "-png", path, f"{tmp}/p"], check=True)
            return "\n".join(pytesseract.image_to_string(Image.open(f"{tmp}/{n}"))
                             for n in sorted(os.listdir(tmp)))
    return extract_text(path)
