"""4D.6 capture_field rows for the 4D.4 A (bid start) and 4D.4 G (data handling and
service-quote intake) fields (block B57a; design 4D.2 1 "Every field is defined once in a
seeded capture_field registry").

Columns are filled only from the 4D.4 text: gate "Blocks" where the row says the value
blocks a step or is "Required before step N"; owner_designation and ai_task_id only where
the text names them (the Contracts Lead accepts EST-04's routing proposals). Everything
else is left blank (Unknown): TODO(design) 4D.4 A/G name no owner or gate for those rows.
"""

from typing import Any

from django.db import migrations

A = "Estimating §1; User Guide §4"
EST04 = "EST-04"
CL = "Contracts Lead"

# key, label, scope, storage, data_type, required, default, validation, asked_at, step,
# gate, owner, ai_task, source_cite
FIELDS: list[tuple[Any, ...]] = [
    ("procurement_phase", "Procurement phase", "Bid", "bid.procurement_phase",
     "enum: Prequalification, QualificationsOnly, RFQ, RFP, SealedBid, BAFO, Phase1, "
     "Phase2, NegotiatedRevision", "Required", "none", "", "BidStart", None, "", "", "", A),
    ("price_required_this_phase", "Price required this phase", "Bid",
     "bid.price_required_this_phase", "boolean (derived; user may confirm)", "Required",
     "false for QualificationsOnly and Phase1, true otherwise",
     "Must be confirmed against the solicitation (step 2)", "BidStart", 2, "", "", "",
     "Estimating §1 (\"deliver the requested qualifications and carry the pricing work "
     "forward\"); Product 4 WT-2"),
    ("funding_source", "Funding source", "Bid", "bid_routing.funding_source",
     "enum: DirectFederal, FederalSubcontract, FederallyAssisted, StateLocal, Private",
     "Required", "none", "", "BidStart", 3, "", "", "", "Estimating §1, §2 Q1"),
    ("bid_type", "Bid type", "Bid", "bid.bid_type",
     "enum: Commercial, StateLocal, Federal, Defense", "Required",
     "Derived from the routing", "A change from the derived value needs a reason",
     "BidStart", 1, "Blocks", CL, EST04, "Extension, decided 2026-11-26 (2.1)"),
    ("host_country", "Host country", "Bid", "bid_capture_value.value_json", "text",
     "Required if the location is outside the US", "Unknown", "", "BidStart", 3, "Blocks",
     "", "", "Estimating §2 Q1"),
    ("host_country_verifier", "Host country verifier", "Bid", "bid_capture_value.value_json",
     "person",
     "Required if the location is outside the US", "Unknown", "", "BidStart", 3, "Blocks",
     "", "", "Estimating §2 Q1"),
    ("evaluated_price_rule", "Evaluated price rule", "Bid", "bid_routing.evaluated_price_rule",
     "text with source ref", "Required before step 6", "Unknown",
     "Must cite a solicitation location", "BidStart", 6, "Blocks", "", "",
     "Estimating §2 Q2; Product 2 §A"),
    ("responsiveness_criteria", "Responsiveness criteria", "Bid", "bid_capture_value.value_json",
     "list of {criterion, source ref}", "Required before step 8", "Unknown",
     "Each row has a source", "BidStart", 8, "Blocks", "", "", "Estimating §2 Q2"),
    ("material_threshold_override", "Material threshold override", "Bid",
     "bid_threshold_tier", "threshold tiers", "Optional", "Company snapshot",
     "Never below the company table", "BidStart", None, "None", "", "", "Estimating §5"),
    ("bid_team_designations", "Bid team designations", "Bid", "bid_team_member", "users",
     "Required", "Role defaults", "Second Reviewer ≠ preparer", "BidStart", None, "Blocks",
     "", "", "Product 2 §C"),
    ("naics_code", "NAICS code", "Bid", "bid_routing.naics_code", "text", "", "", "",
     "BidStart", None, "", CL, EST04, "4D.4 A (bid start and routing)"),
    ("size_standard", "Size standard", "Bid", "regulatory_check", "regulatory_check", "",
     "Copied from the company row for that NAICS", "", "BidStart", None, "", CL, EST04,
     "4D.4 A (bid start and routing)"),
    ("set_aside_type", "Set-aside type", "Bid", "bid_routing.set_aside_type",
     "enum: None, Total small business, Partial small business, 8(a), HUBZone, SDVOSB, "
     "WOSB, EDWOSB, Other, Unknown", "", "", "", "BidStart", None, "Blocks", CL, EST04,
     "4D.4 A (bid start and routing); gate G-17, release check 19"),
    ("subcontracting_plan_required", "Subcontracting plan required", "Bid",
     "bid_routing.subcontracting_plan_required", "enum: Yes, No, Not verified", "", "", "",
     "BidStart", None, "", CL, EST04, "4D.4 A (bid start and routing); release check 20"),
    ("redaction_authorization", "Redaction authorized, authorizer, scope", "Bid",
     "redaction_authorization", "boolean, person, text",
     "Required before a redacted file is sent to AI", "", "", "Step", 0, "Blocks", "", "",
     "Estimating §4; User Guide §2"),
    ("customer_spec", "Customer spec", "Bid", "T5-S line (7.11)", "text",
     "Required per T5-S line", "", "", "Step", None, "Blocks", "", "", "Product 3 T5-S; 7.11"),
    ("cleanliness_requirement", "Cleanliness requirement", "Bid", "T5-S line (7.11)", "text",
     "Required per T5-S line", "", "", "Step", None, "Blocks", "", "", "Product 3 T5-S; 7.11"),
    ("test_pressure", "Test pressure", "Bid", "T5-S line (7.11)", "Tracked",
     "Required per T5-S line", "", "", "Step", None, "Blocks", "", "", "Product 3 T5-S; 7.11"),
    ("test_medium", "Test medium", "Bid", "T5-S line (7.11)", "text",
     "Required per T5-S line", "", "", "Step", None, "Blocks", "", "", "Product 3 T5-S; 7.11"),
]  # fmt: skip


def seed(apps: Any, schema_editor: Any) -> None:
    model = apps.get_model("estimating", "CaptureField")
    for row in FIELDS:
        (key, label, scope, storage, data_type, required, default, validation, asked_at,
         step, gate, owner, ai_task, cite) = row  # fmt: skip
        model.objects.create(
            field_key=key,
            label=label,
            scope=scope,
            storage=storage,
            data_type=data_type,
            required_rule=required,
            default_rule=default,
            validation_rule=validation,
            asked_at=asked_at,
            needed_by_step=step,
            gate=gate,
            owner_designation=owner,
            ai_extractable=bool(ai_task),
            ai_task_id=ai_task,
            source_cite=cite,
        )


class Migration(migrations.Migration):
    dependencies = [("estimating", "0020_rom_plug")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
