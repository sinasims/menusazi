from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0004_customeraddress'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='coupon_code',
            field=models.CharField(blank=True, max_length=40, verbose_name='کد کوپن'),
        ),
    ]
