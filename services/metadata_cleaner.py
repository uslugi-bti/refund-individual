"""
Удаление метаданных из файлов — ASYNC версия.

Все тяжёлые операции (Pillow, pypdf, zipfile, ffmpeg) выполняются
в отдельных потоках через asyncio.to_thread() — event loop НЕ блокируется.

Поддерживаемые форматы:
  • ФОТО:      JPG, JPEG, PNG, WEBP, HEIC, HEIF
  • ВИДЕО:     MP4, MOV, AVI, MKV, WEBM, 3GP, M4V
  • ДОКУМЕНТЫ: PDF, DOCX, XLSX, PPTX

Стратегии:
  ─ JPG:      piexif.remove() — без пересохранения, без потери качества
  ─ PNG/WEBP: Pillow — пересохранение без метаданных
  ─ HEIC:     pillow-heif + Pillow → JPG (quality=95)
  ─ Видео:    ffmpeg -map_metadata -1 -c copy (без перекодирования)
  ─ PDF:      pypdf — пустой /Info + удаление XMP
  ─ OOXML:    zipfile — очистка docProps/core.xml + docProps/app.xml

Точка входа:
    path = await clean_metadata(input_path, output_path=None)
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import zipfile
from pathlib import Path

import imageio_ffmpeg
import piexif
from PIL import Image
from pillow_heif import register_heif_opener

from utils.logger import logger


# ─── Регистрируем HEIC-плагин в Pillow (один раз при импорте) ───
register_heif_opener()


# ═══════════════════════════════════════════════════════════════
# ТОЧКА ВХОДА (ASYNC)
# ═══════════════════════════════════════════════════════════════

async def clean_metadata(
    input_path: str | Path,
    output_path: str | Path | None = None,
) -> Path:
    """
    Удаляет метаданные из файла (асинхронно).

    Все операции уходят в отдельные потоки — event loop свободен.

    :param input_path: путь к исходному файлу
    :param output_path: путь к результату. Если None — заменяет исходный
    :return: Path к очищенному файлу
    :raises ValueError: если формат не поддерживается
    """
    input_path = Path(input_path).resolve()

    if not input_path.is_file():
        raise FileNotFoundError(f"Файл не найден: {input_path}")

    if output_path is None:
        output_path = input_path
    else:
        output_path = Path(output_path).resolve()

    ext = input_path.suffix.lower()

    if ext in (".jpg", ".jpeg"):
        return await _clean_jpg(input_path, output_path)
    if ext == ".png":
        return await _clean_png(input_path, output_path)
    if ext == ".webp":
        return await _clean_webp(input_path, output_path)
    if ext in (".heic", ".heif"):
        return await _clean_heic(input_path, output_path)
    if ext in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp", ".m4v"):
        return await _clean_video(input_path, output_path)
    if ext == ".pdf":
        return await _clean_pdf(input_path, output_path)
    if ext == ".docx":
        return await _clean_docx(input_path, output_path)
    if ext == ".xlsx":
        return await _clean_xlsx(input_path, output_path)
    if ext == ".pptx":
        return await _clean_pptx(input_path, output_path)

    raise ValueError(f"Неподдерживаемый формат: {ext}")


# ═══════════════════════════════════════════════════════════════
# ФОТО — JPG
# ═══════════════════════════════════════════════════════════════

async def _clean_jpg(input_path: Path, output_path: Path) -> Path:
    """
    JPG/JPEG: piexif.remove() — удаляет EXIF без пересохранения.
    """
    if input_path != output_path:
        await asyncio.to_thread(shutil.copy2, input_path, output_path)

    try:
        await asyncio.to_thread(piexif.remove, str(output_path))
        logger.debug("JPG EXIF удалён: {}", output_path.name)
    except Exception as e:
        logger.debug("JPG: EXIF не найден или ошибка piexif: {}", e)

    return output_path


# ═══════════════════════════════════════════════════════════════
# ФОТО — PNG
# ═══════════════════════════════════════════════════════════════

async def _clean_png(input_path: Path, output_path: Path) -> Path:
    """PNG: пересохранение через Pillow без метаданных."""
    def _do() -> None:
        with Image.open(input_path) as img:
            img.save(output_path, format="PNG", optimize=True)

    await asyncio.to_thread(_do)
    logger.debug("PNG метаданные удалены: {}", output_path.name)
    return output_path


# ═══════════════════════════════════════════════════════════════
# ФОТО — WEBP
# ═══════════════════════════════════════════════════════════════

async def _clean_webp(input_path: Path, output_path: Path) -> Path:
    """WEBP: пересохранение через Pillow без метаданных."""
    def _do() -> None:
        with Image.open(input_path) as img:
            img.save(output_path, format="WEBP", quality=95, method=6)

    await asyncio.to_thread(_do)
    logger.debug("WEBP метаданные удалены: {}", output_path.name)
    return output_path


# ═══════════════════════════════════════════════════════════════
# ФОТО — HEIC / HEIF
# ═══════════════════════════════════════════════════════════════

async def _clean_heic(input_path: Path, output_path: Path) -> Path:
    """
    HEIC/HEIF: конвертация в JPG (quality=95) без EXIF.
    Возвращает путь с расширением .jpg.
    """
    output_jpg = output_path.with_suffix(".jpg")

    def _do() -> None:
        with Image.open(input_path) as img:
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            img.save(output_jpg, format="JPEG", quality=95, optimize=True)

    await asyncio.to_thread(_do)
    logger.debug("HEIC → JPG (без метаданных): {}", output_jpg.name)
    return output_jpg


# ═══════════════════════════════════════════════════════════════
# ВИДЕО
# ═══════════════════════════════════════════════════════════════

async def _clean_video(input_path: Path, output_path: Path) -> Path:
    """
    Видео: ffmpeg -map_metadata -1 -c copy.
    Неблокирующий вызов через asyncio.to_thread.
    """
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    if output_path.exists() and output_path != input_path:
        await asyncio.to_thread(output_path.unlink)

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", str(input_path),
        "-map_metadata", "-1",
        "-map_chapters", "-1",
        "-c", "copy",
        "-movflags", "use_metadata_tags",
        str(output_path),
    ]

    def _run() -> subprocess.CompletedProcess:
        return subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,
            check=False,
        )

    try:
        result = await asyncio.to_thread(_run)
    except subprocess.TimeoutExpired:
        raise RuntimeError("ffmpeg: превышено время обработки (5 минут)")

    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="ignore")
        logger.error("ffmpeg error ({}): {}", result.returncode, stderr[:500])
        raise RuntimeError(f"ffmpeg вернул код {result.returncode}")

    logger.debug("Видео метаданные удалены: {}", output_path.name)
    return output_path


# ═══════════════════════════════════════════════════════════════
# PDF
# ═══════════════════════════════════════════════════════════════

async def _clean_pdf(input_path: Path, output_path: Path) -> Path:
    """PDF: удаление /Info и XMP-метаданных."""
    def _do() -> None:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(str(input_path))
        writer = PdfWriter()

        for page in reader.pages:
            writer.add_page(page)

        writer.add_metadata({})

        try:
            writer.xmp_metadata = None
        except Exception:
            pass

        with open(output_path, "wb") as f:
            writer.write(f)

    await asyncio.to_thread(_do)
    logger.debug("PDF метаданные удалены: {}", output_path.name)
    return output_path


# ═══════════════════════════════════════════════════════════════
# DOCX / XLSX / PPTX
# ═══════════════════════════════════════════════════════════════

async def _clean_docx(input_path: Path, output_path: Path) -> Path:
    await asyncio.to_thread(_clean_ooxml_sync, input_path, output_path)
    logger.debug("DOCX метаданные удалены: {}", output_path.name)
    return output_path


async def _clean_xlsx(input_path: Path, output_path: Path) -> Path:
    await asyncio.to_thread(_clean_ooxml_sync, input_path, output_path)
    logger.debug("XLSX метаданные удалены: {}", output_path.name)
    return output_path


async def _clean_pptx(input_path: Path, output_path: Path) -> Path:
    await asyncio.to_thread(_clean_ooxml_sync, input_path, output_path)
    logger.debug("PPTX метаданные удалены: {}", output_path.name)
    return output_path


# ═══════════════════════════════════════════════════════════════
# OOXML — синхронная реализация (вызывается через to_thread)
# ═══════════════════════════════════════════════════════════════

def _clean_ooxml_sync(input_path: Path, output_path: Path) -> None:
    """
    Чистит docProps в OOXML (docx/xlsx/pptx) через zipfile.
    Сохраняет всё содержимое, кроме метаданных.
    """
    empty_core = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        b'<cp:coreProperties '
        b'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        b'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        b'xmlns:dcterms="http://purl.org/dc/terms/" '
        b'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
        b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        b'</cp:coreProperties>'
    )
    empty_app = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        b'<Properties '
        b'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        b'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        b'</Properties>'
    )
    replacements = {
        "docProps/core.xml": empty_core,
        "docProps/app.xml": empty_app,
    }

    with zipfile.ZipFile(input_path, "r") as zin:
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == "docProps/custom.xml":
                    continue
                if item.filename in replacements:
                    zout.writestr(item, replacements[item.filename])
                    continue
                zout.writestr(item, zin.read(item.filename))