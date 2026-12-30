"""Build an X4 EPUB with smaller images and unchanged reading coordinates."""
from copy import copy
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_STORED, ZipFile

X4_SIZE = (480, 800)
MAX_IMAGE_BYTES = 8 * 1024**2
MAX_IMAGE_PIXELS = 8_000_000
MAX_UPLOAD_PIXELS = 80_000_000
IMAGE_FORMATS = {'.jpeg': 'JPEG', '.jpg': 'JPEG', '.png': 'PNG'}
PROTECTED_ENTRIES = {'META-INF/encryption.xml', 'META-INF/signatures.xml', 'META-INF/rights.xml'}
OPTIMIZED_FILENAME = 'crosspoint.epub'


def smaller_image(raw, expected_format, remaining_pixels):
    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(raw), formats=[expected_format]) as image:
            pixels = image.width * image.height
            if pixels > min(MAX_IMAGE_PIXELS, remaining_pixels) or getattr(image, 'is_animated', False):
                return None, 0
            if image.width <= X4_SIZE[0] and image.height <= X4_SIZE[1]:
                return None, 0
            # Honor orientation while keeping the original media type and image path.
            if expected_format == 'JPEG':
                image.draft('RGB', X4_SIZE)
            rendered = ImageOps.exif_transpose(image)
            rendered.thumbnail(X4_SIZE, Image.Resampling.LANCZOS)
            output = BytesIO()
            if expected_format == 'JPEG':
                if rendered.mode not in ('L', 'RGB'):
                    rendered = rendered.convert('RGB')
                rendered.save(output, 'JPEG', quality=78, progressive=False)
            else:
                rendered.save(output, 'PNG')
            encoded = output.getvalue()
            return (encoded if len(encoded) < len(raw) else None), pixels
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, 0


def optimize_epub(original, optimized):
    """Publish a smaller derivative if it can keep every non-image entry intact."""
    if optimized.exists():
        raise FileExistsError(optimized)
    changed = False
    keep = False
    remaining = MAX_UPLOAD_PIXELS
    with ZipFile(original) as source:
        if PROTECTED_ENTRIES.intersection(source.namelist()) or any(
            info.flag_bits & 1 for info in source.infolist()
        ):
            return False
        try:
            with ZipFile(optimized, 'x') as destination:
                destination.writestr('mimetype', source.read('mimetype'), compress_type=ZIP_STORED)
                for info in source.infolist():
                    if info.filename == 'mimetype':
                        continue
                    expected = IMAGE_FORMATS.get(Path(info.filename).suffix.lower())
                    replacement = None
                    if expected and remaining and 0 < info.file_size <= MAX_IMAGE_BYTES:
                        replacement, pixels = smaller_image(source.read(info), expected, remaining)
                        remaining -= pixels
                    if replacement is not None:
                        destination.writestr(copy(info), replacement)
                        changed = True
                    else:
                        with source.open(info) as src, destination.open(copy(info), 'w') as dst:
                            copyfileobj(src, dst, 65536)
            keep = changed and optimized.stat().st_size < original.stat().st_size
        finally:
            if not keep:
                optimized.unlink(missing_ok=True)
    return keep
