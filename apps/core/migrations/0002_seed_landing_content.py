"""Seed the editable landing copy and the SiteSettings singleton.

Seeding keeps the landing page identical to its previous hardcoded content,
while making every row editable by super-users in the admin. The reverse
operation is a no-op so user edits are never destroyed by a rollback.
"""
from django.db import migrations

FEATURES = [
    ('🌐', 'زیردامنه اختصاصی',
     'آدرس مخصوص کافه خودت را بگیر؛ مثل rosta — متعلق به تو، برای همیشه.'),
    ('🧾', 'منوی زنده',
     'قیمت، تخفیف و موجودی را در چند ثانیه عوض کن؛ تغییر بلافاصله روی گوشی مشتری اعمال می‌شود.'),
    ('📱', 'کد QR خودکار',
     'برای هر میز یک QR اختصاصی؛ آماده دانلود و چاپ، با لینک مستقیم منوی همان میز.'),
    ('🎨', 'پوسته اختصاصی',
     'رنگ برند، فونت، لوگو و تصویر کاور را با حال‌وهوای کافه‌ات هماهنگ کن.'),
    ('🪑', 'مدیریت میزها',
     'وضعیت آزاد، اشغال و رزرو هر میز را از پنل کنترل کن؛ اسکن QR هرگز میز را آزاد نمی‌کند.'),
    ('🌙', 'حالت تیره خودکار',
     'برای فضای شب کافه، منو خودکار به حالت تاریک می‌رود؛ بدون تنظیم اضافه.'),
    ('🔒', 'امنیت چندمستأجری',
     'داده‌های هر فروشگاه کاملاً جداست؛ هیچ‌کس به اطلاعات فروشگاه دیگر دسترسی ندارد.'),
    ('⚡', 'موبایل‌محور و سبک',
     'منو روی گوشی مشتری سریع و خوانا باز می‌شود؛ بدون نیاز به نصب هیچ برنامه‌ای.'),
]

FAQ = [
    ('مشتری برای دیدن منو باید اپلیکیشن نصب کند؟',
     'خیر. مشتری فقط کد QR روی میز را اسکن می‌کند و منو مستقیم در مرورگر موبایل باز می‌شود؛ '
     'حتی می‌تواند منو را مثل یک اپ روی صفحه گوشی ذخیره کند.'),
    ('زیردامنه اختصاصی یعنی چه؟',
     'کافه شما یک آدرس مخصوص می‌گیرد؛ مثلا rosta. دامنه شما. این آدرس فقط به شما تعلق دارد و '
     'هیچ فروشگاه دیگری به اطلاعات شما دسترسی ندارد. در پلن‌های پولی می‌توانید دامنه اختصاصی '
     'خودتان را هم متصل کنید.'),
    ('تغییر قیمت یا ناموجود کردن محصول چقدر طول می‌کشد؟',
     'کمتر از ده ثانیه. از پنل مدیریت محصول را ویرایش یا خاموش کنید؛ تغییر بلافاصله روی منوی '
     'مشتری اعمال می‌شود و دیگر نیازی به چاپ دوباره نیست.'),
    ('آیا می‌توانم ظاهر منو را با برند کافه‌ام هماهنگ کنم؟',
     'بله. رنگ اصلی، رنگ تاکیدی، فونت، لوگو، تصویر کاور، بخش‌های نمایشی و ترتیب آن‌ها کاملا '
     'قابل شخصی‌سازی است تا منو دقیقا حس کافه شما را منتقل کند.'),
    ('اسکن QR با میزهای اشغال‌شده چه می‌کند؟',
     'هیچ! اسکن QR فقط منوی همان میز را باز می‌کند و هرگز وضعیت میز را تغییر نمی‌دهد. آزاد '
     'کردن میز فقط از طریق کارکنان و با ثبت در تاریخچه انجام می‌شود.'),
    ('چطور هزینه اشتراک را پرداخت کنم؟',
     'از پنل مدیریت، مدت موردنظرتان را انتخاب و از طریق درگاه زرین‌پال پرداخت می‌کنید؛ اشتراک '
     'فوراً فعال می‌شود و هر زمان بخواهید از همان صفحه قابل تمدید است.'),
]


def seed(apps, schema_editor):
    SiteSettings = apps.get_model('core', 'SiteSettings')
    LandingFeature = apps.get_model('core', 'LandingFeature')
    LandingFAQ = apps.get_model('core', 'LandingFAQ')

    SiteSettings.objects.get_or_create(pk=1)

    if not LandingFeature.objects.exists():
        LandingFeature.objects.bulk_create([
            LandingFeature(icon=icon, title=title, text=text,
                           sort_order=index, is_active=True)
            for index, (icon, title, text) in enumerate(FEATURES, start=1)
        ])

    if not LandingFAQ.objects.exists():
        LandingFAQ.objects.bulk_create([
            LandingFAQ(question=question, answer=answer,
                       sort_order=index, is_active=True)
            for index, (question, answer) in enumerate(FAQ, start=1)
        ])


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
