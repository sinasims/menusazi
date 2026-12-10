"""Safe upload validation shared by every image / GLB field (PRD 26).

Client-supplied ``Content-Type`` and file names are never trusted: the real
bytes are inspected, images are re-opened with Pillow, and GLB files must carry
the binary glTF magic header. Rejecting SVG also removes a common stored-XSS
path.

Images are also re-encoded to a fresh buffer (metadata/EXIF and any trailing
bytes dropped) so a polyglot payload appended after a valid image cannot
survive the upload.

ALL images are converted to WebP format for optimal performance.
Aggressive compression is applied based on image size.
"""
import io

from PIL import Image, UnidentifiedImageError
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.utils.translation import gettext_lazy as _

# All images are converted to WebP
IMAGE_MAX_BYTES = 5 * 1024 * 1024      # 5 MB hard limit
GLB_MAX_BYTES = 20 * 1024 * 1024       # 20 MB (matches the field help text)

# Compression tiers based on pixel count
# Large images get more aggressive compression
WEBP_QUALITY_TIERS = [
    (4000000, 55),   # > 4MP (e.g., 2000x2000) -> quality 55
    (2000000, 65),   # > 2MP (e.g., 1400x1400) -> quality 65
    (1000000, 75),   # > 1MP (e.g., 1000x1000) -> quality 75
    (500000, 80),    # > 0.5MP (e.g., 700x700) -> quality 80
    (0, 85),         # smaller -> quality 85
]

# Maximum dimension for any image (downscale if larger)
MAX_DIMENSION = 2048

# --------------------------------------------------------------------------- #
# Favicon validation (ICO / PNG / SVG) — separate from store images because
# SVG is allowed here and the re-encode step is different.
# --------------------------------------------------------------------------- #
FAVICON_TYPES = {
    'ico': _('ICO'),
    'png': _('PNG'),
    'svg': _('SVG'),
}
FAVICON_MAX_BYTES = 512 * 1024         # 512 KB (favicons are tiny)


def _detect_favicon(head):
    """Return 'ico', 'png', 'svg', or None based on magic bytes."""
    if head.startswith(b'\x00\x00\x01\x00') or head.startswith(b'\x00\x00\x02\x00'):
        return 'ico'                     # ICO / CUR
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if head.lstrip().startswith(b'<svg') or head.lstrip().startswith(b'<?xml'):
        return 'svg'
    return None


def _reencode_favicon_png_to_webp(value):
    """Convert PNG favicon to WebP with high quality (small files)."""
    value.seek(0)
    with Image.open(value) as image:
        image.load()

        # Downscale if too large (favicons should be small)
        if image.width > 512 or image.height > 512:
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)

        # Ensure proper mode
        if image.mode not in ('RGB', 'RGBA'):
            has_alpha = 'A' in (image.getbands() or ())
            image = image.convert('RGBA' if has_alpha else 'RGB')

        # High quality for favicons (small file size anyway)
        save_kwargs = {
            'format': 'WEBP',
            'quality': 90,
            'method': 6,
            'optimize': True,
            'lossless': False,
        }

        buf = io.BytesIO()
        image.save(buf, **save_kwargs)

    buf.seek(0)
    value.file = buf
    value.size = buf.getbuffer().nbytes
    value.seek(0)
    base = (value.name or 'favicon').rsplit('.', 1)[0]
    value.name = f'{base}.webp'
    return value


def validate_favicon(value):
    """Accept only well-formed ICO / PNG / SVG favicons up to 512 KB.

    PNG favicons are converted to WebP for consistency.
    ICO and SVG are kept as-is (ICO for multi-resolution, SVG for scalability).
    """
    kind = _detect_favicon(_head(value, 64))
    if kind is None:
        raise ValidationError(_('تنها فایل‌های ICO، PNG یا SVG مجاز هستند.'))
    if value.size > FAVICON_MAX_BYTES:
        raise ValidationError(_('اندازهٔ فایل نباید از ۵۱۲ کیلوبایت بیشتر باشد.'))

    # For raster formats, verify with Pillow.
    if kind in ('ico', 'png'):
        try:
            with Image.open(value) as image:
                image.verify()
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
            raise ValidationError(_('فایل تصویری معتبر نیست.'))

    # For SVG, just a lightweight well-formedness check.
    if kind == 'svg':
        value.seek(0)
        content = value.read(4096).decode('utf-8', errors='ignore')
        value.seek(0)
        if '<svg' not in content:
            raise ValidationError(_('محتوای SVG معتبر نیست.'))

    # Convert PNG favicons to WebP for consistency
    if kind == 'png' and isinstance(value, UploadedFile):
        try:
            value.seek(0)
            _reencode_favicon_png_to_webp(value)
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
            raise ValidationError(_('فایل تصویری معتبر نیست.'))

    # ICO and SVG are kept as-is
    try:
        value.seek(0)
    except (AttributeError, OSError, ValueError):
        pass


def _head(value, length=16):
    try:
        value.seek(0)
    except (AttributeError, OSError, ValueError):
        pass
    head = value.read(length)
    try:
        value.seek(0)
    except (AttributeError, OSError, ValueError):
        pass
    return head


def _detect_image(head):
    if head.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if len(head) >= 12 and head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return None


def _reencode_image(value, kind):
    """Re-encode to WebP with aggressive compression based on image size.

    All images are converted to WebP format. Quality is dynamically adjusted
    based on pixel count. Images larger than MAX_DIMENSION are downscaled.
    """
    value.seek(0)
    with Image.open(value) as image:
        image.load()  # force full decode before the original handle is closed

        # Handle transparency for JPEG input
        if kind == 'jpeg':
            if image.mode in ('RGBA', 'LA') or (
                image.mode == 'P' and 'transparency' in image.info
            ):
                rgba = image.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                image = bg
            else:
                image = image.convert('RGB')

        # Downscale if image is too large
        width, height = image.size
        if width > MAX_DIMENSION or height > MAX_DIMENSION:
            image.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)

        # Determine quality based on final pixel count
        pixel_count = image.width * image.height
        quality = 85  # default
        for threshold, q in WEBP_QUALITY_TIERS:
            if pixel_count > threshold:
                quality = q
                break

        # Prepare for WebP encoding
        if image.mode not in ('RGB', 'RGBA'):
            has_alpha = 'A' in (image.getbands() or ())
            image = image.convert('RGBA' if has_alpha else 'RGB')

        save_kwargs = {
            'format': 'WEBP',
            'quality': quality,
            'method': 6,  # Best compression (0=fast, 6=best)
            'optimize': True,
            'lossless': False,
        }

        buf = io.BytesIO()
        image.save(buf, **save_kwargs)

    buf.seek(0)
    # Replace the uploaded file content in-place (works for InMemory/TemporaryUploadedFile).
    value.file = buf
    value.size = buf.getbuffer().nbytes
    value.seek(0)
    # Normalise extension to .webp
    base = (value.name or 'image').rsplit('.', 1)[0]
    value.name = f'{base}.webp'
    return value


def validate_store_image(value):
    """Accept only well-formed JPEG/PNG/WebP images up to 5 MB."""
    kind = _detect_image(_head(value))
    if kind is None:
        raise ValidationError(_('??? ????? JPEG? PNG ?? WebP ???? ??? (SVG ??????? ???????).'))
    if value.size > IMAGE_MAX_BYTES:
        raise ValidationError(_('??? ????? ????? ????? ?? ? ??????? ????.'))
    try:
        with Image.open(value) as image:
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ValidationError(_('????? ??????? ??? ?? ???? ??????? ????.'))
    # Re-encode to a fresh buffer so EXIF/metadata and any trailing payload
    # bytes (polyglot) are discarded. This also normalises the file extension.
    # Only freshly uploaded files are rewritten: validators also run on a
    # model's already-stored ImageFieldFile, which is read-only (``size``)
    # and was produced by this very validator on upload.
    if isinstance(value, UploadedFile):
        try:
            value.seek(0)
            _reencode_image(value, kind)
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
            raise ValidationError(_('????? ??????? ??? ?? ???? ??????? ????.'))
    try:
        value.seek(0)
    except (AttributeError, OSError, ValueError):
        pass


def validate_glb_model(value):
    """Accept only a real binary glTF 2.0 file up to 20 MB."""
    if not (value.name or '').lower().endswith('.glb'):
        raise ValidationError(_('???? ??????? ???? ?? ????? .glb ????.'))
    if value.size > GLB_MAX_BYTES:
        raise ValidationError(_('??? ???? ??????? ????? ????? ?? ?? ??????? ????.'))
    head = _head(value, 12)
    if head[:4] != b'glTF' or head[4:8] != b'\x02\x00\x00\x00':
        raise ValidationError(_('???? ?????????? ?? ??? GLB ????? ????.'))
