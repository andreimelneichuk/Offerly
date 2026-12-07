"""Извлечение текста резюме из загруженных файлов (.pdf, .docx, .md, .txt)."""
import os
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Optional, Tuple
import xml.etree.ElementTree as ET

MAX_RESUME_FILE_BYTES = 10 * 1024 * 1024
ALLOWED_RESUME_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt"}


def _decode_text_bytes(raw_bytes: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1251", "utf-16"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _extract_docx_text(raw_bytes: bytes) -> str:
    try:
        zf = zipfile.ZipFile(BytesIO(raw_bytes))
    except zipfile.BadZipFile as e:
        raise ValueError("Файл .docx повреждён или не является корректным документом Word") from e

    with zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("В файле .docx не найден основной текст (word/document.xml)")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    paragraphs = []
    for p in root.iter():
        if not p.tag.endswith("}p") and p.tag != "p":
            continue
        chunks = []
        for elem in p.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "t" and elem.text:
                chunks.append(elem.text)
            elif tag == "tab":
                chunks.append("\t")
            elif tag in ("br", "cr"):
                chunks.append("\n")
        line = "".join(chunks).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def _extract_pdf_text(raw_bytes: bytes) -> str:
    # 1. Нативный Quartz PDFDocument на macOS (без лишних зависимостей)
    try:
        import Foundation
        import Quartz

        ns_data = Foundation.NSData.dataWithBytes_length_(raw_bytes, len(raw_bytes))
        doc = Quartz.PDFDocument.alloc().initWithData_(ns_data)
        if doc is not None:
            pages = []
            for idx in range(doc.pageCount()):
                page = doc.pageAtIndex_(idx)
                page_text = str(page.string() or "").strip() if page is not None else ""
                if page_text:
                    pages.append(page_text)
            if pages:
                return "\n\n".join(pages)
    except ImportError:
        pass
    except Exception:
        pass

    # 2. Портативный fallback на pypdf / PyPDF2, если установлен
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(BytesIO(raw_bytes))
            pages = [(p.extract_text() or "").strip() for p in reader.pages]
            joined = "\n\n".join(p for p in pages if p)
            if joined:
                return joined
        except ImportError:
            continue
        except Exception as e:
            raise ValueError(f"Не удалось прочитать PDF: {e}") from e

    raise ValueError("Не удалось извлечь текст из PDF (возможно, файл является сканом/картинкой — вставьте текст вручную).")


def infer_resume_title(filename: str, text: str, explicit_title: Optional[str] = None) -> str:
    """Подбирает аккуратное название резюме из заголовка файла или Markdown-шапки."""
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:120]

    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip()
            if 3 <= len(heading) <= 80:
                return heading
        elif stripped:
            break

    stem = Path(os.path.basename(filename or "")).stem
    cleaned = re.sub(r"[_]+", " ", stem).strip()
    return (cleaned or "Загруженное резюме")[:120]


def extract_resume_from_file(
    filename: str,
    raw_bytes: bytes,
    explicit_title: Optional[str] = None,
) -> Tuple[str, str]:
    """Извлекает `(title, text)` из загруженного файла резюме (.pdf, .docx, .md, .txt)."""
    if not raw_bytes:
        raise ValueError("Файл пустой")
    if len(raw_bytes) > MAX_RESUME_FILE_BYTES:
        raise ValueError("Файл слишком большой (максимум 10 МБ)")

    ext = Path(os.path.basename(filename or "")).suffix.lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise ValueError("Поддерживаются только файлы .pdf, .docx, .md и .txt")

    if ext == ".pdf":
        text = _extract_pdf_text(raw_bytes)
    elif ext == ".docx":
        text = _extract_docx_text(raw_bytes)
    else:
        text = _decode_text_bytes(raw_bytes)

    normalized = re.sub(r"\r\n?", "\n", text or "").strip()
    if len(normalized) < 30:
        raise ValueError("В файле слишком мало текста (нужно от 30 символов)")

    title = infer_resume_title(filename, normalized, explicit_title=explicit_title)
    return title, normalized
