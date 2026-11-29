"""SAMPLE referencing model (B16; test settings only)."""

from django.db import models


class SampleItemLine(models.Model):
    """Written as 6.2's EstimateLine, with bid_id a uuid until the Bid model exists (B17)."""

    bid_id = models.UUIDField()
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="sample_lines",
        from_fields=("bid_id", "item_id"),
        to_fields=("bid_id", "item_id"),
    )
    note = models.TextField(default="SAMPLE")

    class Meta:
        db_table = "sample_item_line"

    def __str__(self) -> str:
        return f"SAMPLE line {self.pk}: {self.item_id}"
