"""The addresses and the delivery of observation photos (/observations/<pk>/photo/).

The gallery shows hundreds of photo cards. Each card used to load the full photo (1920 px, ~400 KB) and the photo
was sent "private, no-store", so every visit downloaded every photo again. Now:

- photo_url(sample) carries the photo's version (?v=<first characters of image_hash>): when the photo changes, the
  address changes, so a public photo at its current version is sent "public, max-age=1 year, immutable" and the
  browser keeps it;
- photo_url(sample, thumb=True) adds size=thumb: a THUMB_SIZE px copy (~50-90 KB), made once and kept under
  MEDIA_ROOT/cache/thumbs/<image hash>-<size>.jpg (the cache folder is no observation image: the image manager skips
  it), used for the gallery's cards;
- a photo that is not public (pending, deleted -- seen by its owner or a manager) stays "private, no-store".
An ETag (the image hash) answers a repeated request with 304."""
from pathlib import Path

from django.conf import settings

VERSION_LENGTH = 10
THUMB_SIZE = 800
CACHE_DIR = 'cache'
THUMB_DIR = 'cache/thumbs'


def photo_url(sample, thumb=False):
    url = f'/observations/{sample.pk}/photo/'
    params = []
    if sample.image_hash:
        params.append('v=' + sample.image_hash[:VERSION_LENGTH])
    if thumb:
        params.append('size=thumb')
    return url + ('?' + '&'.join(params) if params else '')


def thumbnail_path(sample):
    """The cached small copy of the sample's photo (made on first request); None when it cannot be made."""
    if not sample.image_hash:
        return None
    root = Path(settings.MEDIA_ROOT)
    path = root / THUMB_DIR / f'{sample.image_hash}-{THUMB_SIZE}.jpg'
    if path.is_file():
        return path
    try:
        from PIL import Image, ImageOps
        with sample.image.open('rb') as handle, Image.open(handle) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((THUMB_SIZE, THUMB_SIZE))
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + '.part')
            image.save(temporary, 'JPEG', quality=82, optimize=True, progressive=True)
            temporary.replace(path)
        return path
    except (OSError, ValueError):
        return None
