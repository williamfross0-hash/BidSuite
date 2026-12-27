# B140 (BS-020): the attribute is internal_quote; the 7.4 column keeps its name, so the
# database is not touched.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("estimating", "0067_wage_class_map"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RenameField("quotelevel", "internal_pfc_quote", "internal_quote"),
                migrations.AlterField(
                    "quotelevel",
                    "internal_quote",
                    models.BooleanField(blank=True, db_column="internal_pfc_quote", null=True),
                ),
            ],
        ),
    ]
