"""Upload MIME/size validation (PRD 26) — no files are saved."""
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.core.exceptions import ValidationError  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from apps.catalog.models import Category  # noqa: E402
from apps.core.validators import validate_glb_model, validate_store_image  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


def accepts(label, validator, content, name='test.png', ctype='image/png'):
    try:
        validator(SimpleUploadedFile(name, content, ctype))
    except ValidationError as exc:
        check(label, False, str(exc.messages[0])[:80])
    else:
        check(label, True)


def rejects(label, validator, content, name='test.png', ctype='image/png'):
    try:
        validator(SimpleUploadedFile(name, content, ctype))
    except ValidationError:
        check(label, True)
    else:
        check(label, False, 'بدون خطا پذیرفته شد')


def image_bytes(fmt):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new('RGB', (4, 4), (120, 80, 60)).save(buffer, format=fmt)
    return buffer.getvalue()


def main():
    png = image_bytes('PNG')
    jpeg = image_bytes('JPEG')
    webp = image_bytes('WEBP')

    accepts('valid PNG accepted', validate_store_image, png)
    accepts('valid JPEG accepted', validate_store_image, jpeg, 'a.jpg', 'image/jpeg')
    accepts('valid WebP accepted', validate_store_image, webp, 'a.webp', 'image/webp')
    rejects('SVG blocked even with image/png header',
            validate_store_image, b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    rejects('corrupt PNG header rejected',
            validate_store_image, b'\x89PNG\r\n\x1a\n' + b'broken-bytes')
    rejects('oversized image rejected', validate_store_image, png + b'\x00' * (5 * 1024 * 1024))

    glb = b'glTF' + (2).to_bytes(4, 'little') + b'\x00' * 64
    accepts('valid GLB accepted', validate_glb_model, glb, 'model.glb', 'model/gltf-binary')
    rejects('GLTF extension rejected', validate_glb_model, glb, 'model.gltf')
    rejects('fake GLB magic rejected', validate_glb_model, b'not-a-glb' + b'\x00' * 64, 'model.glb')
    rejects('oversized GLB rejected', validate_glb_model, glb + b'\x00' * (20 * 1024 * 1024), 'model.glb')

    # «دربارهٔ ما» editor: the image endpoint applies the same rules and the
    # file is removed again so this suite never leaves media behind.
    from django.core.files.storage import default_storage  # noqa: E402
    from django.test import Client  # noqa: E402

    store = Store.objects.get(slug='cafe')
    owner = store.memberships.filter(role='owner').first().user
    upload_url = '/dashboard/settings/about-image/'
    owner_client = Client()
    owner_client.force_login(owner)

    good = owner_client.post(upload_url, {
        'image': SimpleUploadedFile('ok.png', png, 'image/png'),
    })
    body = good.json() if good.status_code == 200 else {}
    check('about image endpoint accepts a real PNG',
          good.status_code == 200 and body.get('ok'), str(good.status_code))
    if body.get('url'):
        stored = body['url'].split('/media/', 1)[-1]
        check('about image lands in its own store folder',
              stored.startswith(f'about_images/{store.pk}/'), stored)
        check('about image is readable from disk', default_storage.exists(stored))
        default_storage.delete(stored)

    bad_svg = owner_client.post(upload_url, {
        'image': SimpleUploadedFile('x.svg', b'<svg onload="alert(1)"></svg>',
                                    'image/svg+xml'),
    })
    check('about image endpoint refuses an SVG',
          bad_svg.status_code == 400 and bad_svg.json().get('ok') is False,
          str(bad_svg.status_code))

    empty = owner_client.post(upload_url, {})
    check('about image endpoint requires a file',
          empty.status_code == 400 and empty.json().get('ok') is False,
          str(empty.status_code))

    staff = store.memberships.filter(role='staff', status='active').first()
    if staff:
        staff_client = Client()
        staff_client.force_login(staff.user)
        denied = staff_client.post(upload_url, {
            'image': SimpleUploadedFile('ok.png', png, 'image/png'),
        })
        check('staff without settings.manage cannot upload',
              denied.status_code == 403, str(denied.status_code))

    guest = Client()
    anonymous = guest.post(upload_url, {
        'image': SimpleUploadedFile('ok.png', png, 'image/png'),
    })
    check('anonymous upload is redirected to login',
          anonymous.status_code in (302, 403), str(anonymous.status_code))

    # Model fields carry the validators, so ModelForms and the API are covered too.
    category = Category(store=store, name='تست آپلود')
    category.image = SimpleUploadedFile('x.svg', b'<svg onload="alert(1)"></svg>', 'image/png')
    try:
        category.full_clean(exclude=['store'])
    except ValidationError as exc:
        check('model.full_clean rejects unsafe upload', 'image' in exc.message_dict)
    else:
        check('model.full_clean rejects unsafe upload', False)


if __name__ == '__main__':
    main()
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed.')
    sys.exit(0 if passed == len(results) else 1)
