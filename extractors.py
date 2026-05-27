from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET


SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".txt", ".md", ".markdown", ".csv", ".xlsx"}


@dataclass
class ExtractedDocument:
    filename: str
    suffix: str
    text: str


class ExtractionError(RuntimeError):
    pass


def extract_text(path: str | Path) -> ExtractedDocument:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(f"暂不支持的文件类型：{suffix}")

    if suffix == ".pdf":
        text = _extract_pdf(file_path)
    elif suffix == ".docx":
        text = _extract_docx(file_path)
    elif suffix == ".pptx":
        text = _extract_pptx(file_path)
    elif suffix == ".xlsx":
        text = _extract_xlsx_text(file_path)
    else:
        text = file_path.read_text(encoding="utf-8", errors="ignore")

    return ExtractedDocument(filename=file_path.name, suffix=suffix, text=_clean_text(text))


def _clean_text(text: str) -> str:
    text = text.replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractionError("缺少 pypdf，无法解析 PDF。") from exc

    reader = PdfReader(str(path))
    chunks = []
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            chunks.append(f"[Page {index}]\n{text.strip()}")
    return "\n\n".join(chunks)


def _extract_docx(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise ExtractionError("缺少 python-docx，无法解析 DOCX。") from exc

    doc = Document(str(path))
    chunks: list[str] = []
    chunks.extend(p.text for p in doc.paragraphs if p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                chunks.append(" | ".join(cells))
    return "\n".join(chunks)


def _extract_pptx(path: Path) -> str:
    chunks: list[str] = []
    with zipfile.ZipFile(path) as archive:
        slide_names = sorted(
            (name for name in archive.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", name)),
            key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)),
        )
        for slide_index, slide_name in enumerate(slide_names, start=1):
            root = ET.fromstring(archive.read(slide_name))
            texts = [node.text for node in root.iter() if node.tag.endswith("}t") and node.text]
            if texts:
                chunks.append(f"[Slide {slide_index}]\n" + "\n".join(texts))
    return "\n\n".join(chunks)


def _extract_xlsx_text(path: Path) -> str:
    # Minimal XLSX text extraction for BP-like workbooks. It avoids requiring openpyxl.
    shared_strings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.iter():
                if item.tag.endswith("}si"):
                    parts = [node.text for node in item.iter() if node.tag.endswith("}t") and node.text]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(name for name in archive.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", name))
        chunks = []
        for sheet_name in sheet_names:
            root = ET.fromstring(archive.read(sheet_name))
            values = []
            for cell in root.iter():
                if not cell.tag.endswith("}c"):
                    continue
                cell_type = cell.attrib.get("t")
                value = next((child.text for child in cell if child.tag.endswith("}v")), None)
                if value is None:
                    continue
                if cell_type == "s":
                    try:
                        values.append(shared_strings[int(value)])
                    except (ValueError, IndexError):
                        continue
                else:
                    values.append(value)
            if values:
                chunks.append("\n".join(values))
    return "\n\n".join(chunks)


def truncate(text: str, limit: int = 90000) -> str:
    return text if len(text) <= limit else text[:limit] + "\n...[已截断]"


def first_nonempty(values: Iterable[str | None], default: str = "") -> str:
    for value in values:
        if value and str(value).strip():
            return str(value).strip()
    return default

