import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0003_residence_pricelabs_listing_id"),
    ]

    operations = [
        migrations.CreateModel(
            name="Booking",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("check_in", models.DateField(db_index=True)),
                ("check_out", models.DateField(db_index=True)),
                ("guests", models.PositiveSmallIntegerField(default=1)),
                (
                    "status",
                    models.CharField(
                        choices=[("pending", "Pending"), ("confirmed", "Confirmed"), ("cancelled", "Cancelled")],
                        db_index=True,
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "residence",
                    models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="bookings", to="api.residence"),
                ),
            ],
            options={
                "db_table": "bookings",
                "indexes": [
                    models.Index(fields=["residence", "check_in", "check_out"], name="bookings_residence_id_78f8f8_idx"),
                    models.Index(fields=["status"], name="bookings_status_a6224c_idx"),
                ],
            },
        ),
    ]
