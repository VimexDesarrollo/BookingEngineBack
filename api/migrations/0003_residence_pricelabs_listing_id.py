# Generated manually

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0002_residence_promotional_nightly_rate_usd'),
    ]

    operations = [
        migrations.AddField(
            model_name='residence',
            name='pricelabs_listing_id',
            field=models.CharField(blank=True, max_length=120),
        ),
    ]
