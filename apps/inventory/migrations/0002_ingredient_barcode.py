from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='ingredient',
            name='barcode',
            field=models.CharField(
                blank=True,
                help_text='کد یکتای ماده اولیه برای اسکنر بارکد یا اسکن دوربین.',
                max_length=64,
                verbose_name='کد بارکد',
            ),
        ),
    ]
