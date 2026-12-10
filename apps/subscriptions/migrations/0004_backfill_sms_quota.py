"""Give existing subscriptions the SMS credit their plan already declares."""
from django.db import migrations


def backfill_sms_quota(apps, schema_editor):
    Subscription = apps.get_model('subscriptions', 'Subscription')
    for subscription in Subscription.objects.select_related('plan').iterator():
        if subscription.sms_quota_granted:
            continue
        limits = subscription.plan.limits or {}
        subscription.sms_quota_granted = int(limits.get('sms_quota') or 0)
        subscription.save(update_fields=['sms_quota_granted'])


class Migration(migrations.Migration):
    dependencies = [
        ('subscriptions', '0003_subscription_sms_quota_granted_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill_sms_quota, migrations.RunPython.noop),
    ]
