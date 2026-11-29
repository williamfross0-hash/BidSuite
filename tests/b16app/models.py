"""SAMPLE referencing model (B16; test settings only)."""

from django.db import models


class SampleItemLine(models.Model):
    """Written as 6.2's EstimateLine (bid is the ForeignKey to estimating.Bid since B17a)."""

    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="sample_lines",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    note = models.TextField(default="SAMPLE")

    class Meta:
        db_table = "sample_item_line"

    def __str__(self) -> str:
        return f"SAMPLE line {self.pk}: {self.item_id}"
