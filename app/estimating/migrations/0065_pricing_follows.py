# B136: Bid.alloc_method (7.7 step 2) and Markup.base_from (7.6); bsbugs BS-009.

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("estimating", "0064_eligibility_change"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # A plain ADD COLUMN on both databases, as 0060: Django's SQLite AddField would rebuild
        # the bid table, which the item_bid_fk triggers that name it refuse.
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE bid ADD COLUMN alloc_method text NOT NULL DEFAULT ''",
                    "ALTER TABLE bid DROP COLUMN alloc_method",
                )
            ],
            state_operations=[
                migrations.AddField(
                    model_name="bid",
                    name="alloc_method",
                    field=models.TextField(blank=True, default=""),
                )
            ],
        ),
        migrations.AddField(
            model_name="markup",
            name="base_from",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="markup",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("base_from", ""),
                    (
                        "base_from__in",
                        ("Total direct cost (T5)", "Direct cost plus indirects"),
                    ),
                    _connector="OR",
                ),
                name="markup_base_from",
            ),
        ),
    ]
