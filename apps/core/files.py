"""Automatic cleanup of media files when model instances are deleted or
file fields are cleared/replaced, or when rich-text content drops images.

Usage:
    class MyModel(AutoDeleteFilesMixin, RichTextCleanupMixin, models.Model):
        image = models.ImageField(...)
        body = models.TextField(...)  # rich text with <img src="/media/...">

    # Declare which fields contain rich text with media URLs:
    _rich_text_fields = ['body', 'description']

The mixins use ``post_delete`` and ``pre_save`` signals.
"""
import logging
import re
from pathlib import Path
from django.db import models
from django.db.models.signals import post_delete, pre_save
from django.dispatch import receiver
from django.conf import settings

logger = logging.getLogger('apps.core.files')

# Matches /media/... URLs in HTML/text content
MEDIA_URL_RE = re.compile(r'/media/([^\s"\'<>\\]+)')


class AutoDeleteFilesMixin:
    """Mixin that deletes associated files when the instance is deleted
    or when a FileField/ImageField value changes.
    """

    @classmethod
    def _get_auto_delete_fields(cls):
        """Return FileField/ImageField names for this concrete model."""
        if cls._meta.abstract:
            return []
        return [
            f.name
            for f in cls._meta.concrete_fields
            if isinstance(f, models.FileField)
        ]


class RichTextCleanupMixin:
    """Mixin that deletes media files referenced in rich-text fields
    when those references are removed from the content.
    """

    # Override in subclass: list of field names that contain rich text with /media/ URLs
    _rich_text_fields: list[str] = []

    @classmethod
    def _get_rich_text_fields(cls):
        if cls._meta.abstract:
            return []
        return getattr(cls, '_rich_text_fields', [])


def _delete_file(field_file):
    """Safely delete a single file, ignoring missing files."""
    if not field_file:
        return
    try:
        field_file.delete(save=False)
    except FileNotFoundError:
        pass
    except Exception:
        logger.exception('Failed to delete file %s', field_file.name)


def _extract_media_paths(text: str) -> set[str]:
    """Return set of relative media paths found in text."""
    if not text:
        return set()
    return {m.group(1) for m in MEDIA_URL_RE.finditer(text)}


def _delete_media_by_paths(paths: set[str]):
    """Delete files under MEDIA_ROOT for the given relative paths."""
    media_root = Path(settings.MEDIA_ROOT)
    for rel in paths:
        try:
            abs_path = media_root / rel
            # Security: ensure path stays inside MEDIA_ROOT
            abs_path.resolve().relative_to(media_root.resolve())
            if abs_path.is_file():
                abs_path.unlink()
                logger.info('Deleted orphan rich-text media: %s', rel)
                # Try to remove empty parent directories
                parent = abs_path.parent
                while parent != media_root and parent.exists():
                    try:
                        parent.rmdir()
                        parent = parent.parent
                    except OSError:
                        break
        except (ValueError, OSError):
            pass


def _get_fields(sender):
    if hasattr(sender, '_get_auto_delete_fields'):
        return sender._get_auto_delete_fields()
    return []


def _get_rich_fields(sender):
    if hasattr(sender, '_get_rich_text_fields'):
        return sender._get_rich_text_fields()
    return []


@receiver(pre_save)
def _auto_delete_on_change(sender, instance, **kwargs):
    """Delete old files when a FileField is replaced or cleared,
    and delete media files when rich-text references are removed."""
    fields = _get_fields(sender)
    rich_fields = _get_rich_fields(sender)

    if not fields and not rich_fields:
        return
    if not instance.pk:
        return

    try:
        old = sender._default_manager.get(pk=instance.pk)
    except sender.DoesNotExist:
        return

    # 1. FileField/ImageField changes
    for field_name in fields:
        old_file = getattr(old, field_name, None)
        new_file = getattr(instance, field_name, None)
        if old_file and old_file != new_file:
            _delete_file(old_file)

    # 2. Rich-text field changes: find media URLs that disappeared
    for field_name in rich_fields:
        old_text = getattr(old, field_name, '') or ''
        new_text = getattr(instance, field_name, '') or ''
        if old_text == new_text:
            continue
        old_paths = _extract_media_paths(old_text)
        new_paths = _extract_media_paths(new_text)
        removed = old_paths - new_paths
        if removed:
            _delete_media_by_paths(removed)


@receiver(post_delete)
def _auto_delete_on_delete(sender, instance, **kwargs):
    """Delete all files when the instance itself is deleted."""
    fields = _get_fields(sender)
    rich_fields = _get_rich_fields(sender)

    for field_name in fields:
        field_file = getattr(instance, field_name, None)
        _delete_file(field_file)

    # Also clean up any remaining rich-text media (defense in depth)
    for field_name in rich_fields:
        text = getattr(instance, field_name, '') or ''
        paths = _extract_media_paths(text)
        if paths:
            _delete_media_by_paths(paths)