"""
Определение типов медиафайлов по mime-type и расширению.

Используется при удалении метаданных, чтобы понять:
  • к какой категории относится файл (photo / video / document);
  • поддерживается ли он вообще;
  • какая библиотека будет его обрабатывать.

Три категории:
  ─ PHOTO    — JPG, JPEG, PNG, WEBP, HEIC, HEIF
  ─ VIDEO    — MP4, MOV, AVI, MKV, WEBM, 3GP
  ─ DOCUMENT — PDF, DOCX, XLSX, PPTX

Категория определяет:
  • лимит размера (фото/видео/документ — разные);
  • способ отправки (альбом vs документ);
  • алгоритм очистки метаданных.
"""

from __future__ import annotations

from pathlib import Path


# ═══════════════════════════════════════════════════════════════
# КАТЕГОРИИ
# ═══════════════════════════════════════════════════════════════

CATEGORY_PHOTO = "photo"
CATEGORY_VIDEO = "video"
CATEGORY_DOCUMENT = "document"

ALL_CATEGORIES = (CATEGORY_PHOTO, CATEGORY_VIDEO, CATEGORY_DOCUMENT)


# ═══════════════════════════════════════════════════════════════
# РАСШИРЕНИЯ ФАЙЛОВ
# ═══════════════════════════════════════════════════════════════

PHOTO_EXTENSIONS: frozenset[str] = frozenset({
    ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",
})

VIDEO_EXTENSIONS: frozenset[str] = frozenset({
    ".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp", ".m4v",
})

DOCUMENT_EXTENSIONS: frozenset[str] = frozenset({
    ".pdf", ".docx", ".xlsx", ".pptx",
})

ALL_EXTENSIONS: frozenset[str] = (
    PHOTO_EXTENSIONS | VIDEO_EXTENSIONS | DOCUMENT_EXTENSIONS
)


# ═══════════════════════════════════════════════════════════════
# MIME-TYPES (Telegram присылает их в message.document.mime_type)
# ═══════════════════════════════════════════════════════════════

PHOTO_MIMES: frozenset[str] = frozenset({
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
})

VIDEO_MIMES: frozenset[str] = frozenset({
    "video/mp4",
    "video/quicktime",       # MOV
    "video/x-msvideo",       # AVI
    "video/x-matroska",      # MKV
    "video/webm",
    "video/3gpp",
    "video/x-m4v",
})

DOCUMENT_MIMES: frozenset[str] = frozenset({
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",   # docx
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",         # xlsx
    "application/vnd.openxmlformats-officedocument.presentationml.presentation", # pptx
})


# ═══════════════════════════════════════════════════════════════
# ОПРЕДЕЛЕНИЕ КАТЕГОРИИ
# ═══════════════════════════════════════════════════════════════

def detect_category_by_extension(filename: str | None) -> str | None:
    """
    Определяет категорию по расширению файла.

    :param filename: имя файла (с расширением)
    :return: 'photo' / 'video' / 'document' / None (неизвестно)
    """
    if not filename:
        return None
    ext = Path(filename).suffix.lower()
    if ext in PHOTO_EXTENSIONS:
        return CATEGORY_PHOTO
    if ext in VIDEO_EXTENSIONS:
        return CATEGORY_VIDEO
    if ext in DOCUMENT_EXTENSIONS:
        return CATEGORY_DOCUMENT
    return None


def detect_category_by_mime(mime_type: str | None) -> str | None:
    """
    Определяет категорию по mime-type.

    :param mime_type: MIME (например, 'image/jpeg', 'video/mp4')
    :return: 'photo' / 'video' / 'document' / None
    """
    if not mime_type:
        return None
    mime = mime_type.lower().split(";")[0].strip()
    if mime in PHOTO_MIMES:
        return CATEGORY_PHOTO
    if mime in VIDEO_MIMES:
        return CATEGORY_VIDEO
    if mime in DOCUMENT_MIMES:
        return CATEGORY_DOCUMENT
    return None


def detect_category(
    filename: str | None = None,
    mime_type: str | None = None,
) -> str | None:
    """
    Определяет категорию по расширению ИЛИ mime-type.
    Приоритет: сначала mime, потом расширение.

    :return: 'photo' / 'video' / 'document' / None
    """
    cat = detect_category_by_mime(mime_type)
    if cat is not None:
        return cat
    return detect_category_by_extension(filename)


# ═══════════════════════════════════════════════════════════════
# ПРОВЕРКИ
# ═══════════════════════════════════════════════════════════════

def is_supported(filename: str | None = None, mime_type: str | None = None) -> bool:
    """True, если файл поддерживается (любая из 3 категорий)."""
    return detect_category(filename=filename, mime_type=mime_type) is not None


def is_photo(filename: str | None = None, mime_type: str | None = None) -> bool:
    return detect_category(filename=filename, mime_type=mime_type) == CATEGORY_PHOTO


def is_video(filename: str | None = None, mime_type: str | None = None) -> bool:
    return detect_category(filename=filename, mime_type=mime_type) == CATEGORY_VIDEO


def is_document(filename: str | None = None, mime_type: str | None = None) -> bool:
    return detect_category(filename=filename, mime_type=mime_type) == CATEGORY_DOCUMENT


def category_matches(
    expected: str,
    filename: str | None = None,
    mime_type: str | None = None,
) -> bool:
    """
    Проверяет, что файл принадлежит ОЖИДАЕМОЙ категории.

    Например, когда юзер выбрал «📷 Фото» и прислал видео —
    expected='photo', category='video' → False.
    """
    actual = detect_category(filename=filename, mime_type=mime_type)
    return actual == expected


# ═══════════════════════════════════════════════════════════════
# ПОДСКАЗКИ ДЛЯ ЮЗЕРА
# ═══════════════════════════════════════════════════════════════

def category_display_name(category: str) -> str:
    """Человекочитаемое название категории."""
    return {
        CATEGORY_PHOTO: "📷 Фото",
        CATEGORY_VIDEO: "🎬 Видео",
        CATEGORY_DOCUMENT: "📄 Документы",
    }.get(category, category)


def category_extensions_str(category: str) -> str:
    """Список расширений для подсказки юзеру (в верхнем регистре)."""
    if category == CATEGORY_PHOTO:
        exts = PHOTO_EXTENSIONS
    elif category == CATEGORY_VIDEO:
        exts = VIDEO_EXTENSIONS
    elif category == CATEGORY_DOCUMENT:
        exts = DOCUMENT_EXTENSIONS
    else:
        return ""
    return ", ".join(sorted(e.lstrip(".").upper() for e in exts))