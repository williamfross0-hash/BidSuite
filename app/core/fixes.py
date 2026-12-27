"""Errors that say the fix (design 11.2a; B83d2b1).

"A validation message sits next to the field and says in plain words what is wrong and what
to enter, for example "Raw quantity must be a number above 0, or Unknown with an RFI"."

The engines keep their own messages (grids.save_row GridInputError, takeoff LineRefused and
the upload row checks); many tests read them. This module only presents them: each message
is turned into "<Header>: <what is wrong>. <What to enter>." and the engine's words are kept
inside it unchanged. The pages put the result next to the field (class field-error, role
alert, the field's aria-describedby), as B83d1's Your settings page does.

TODO(design): 11.2a gives one example and no wording rule; the "what to enter" sentences
below are written here, per register-grid column kind and per takeoff column.
"""

from typing import Any

# What to enter, per register-grid column kind (app/estimating/grids.py Column.kind).
ENTER = {
    "text": "Enter the text for this column",
    "date": "Enter a date as YYYY-MM-DD, or pick one",
    "time": "Enter a time as HH:MM (24-hour)",
    "tz": "Enter a time zone name such as America/New_York",
    "rank": "Enter a whole number of 1 or more, or leave it blank for Unknown",
    "days": "Enter a whole number of days of 1 or more, or leave it blank for Unknown",
    "money": "Enter an amount such as 1250.00, or leave it blank for Unknown",
    "tracked": 'Enter a number, "Not applicable: <reason>" or "Known zero: <reason>", or '
    "leave it blank for Unknown",
    "ref": "Enter the ID of a row that is already on this bid",
    "person": "Choose a person on the bid team",
    "file": "Choose a file of this bid from the list",
    "unit": "Choose a business unit from the list",
    "items": "Enter Item IDs of this bid, separated by commas",
    "formula": "Change the values it is worked out from",
}
# What to enter, for a text column whose name says more than its kind (B95).
ENTER_BY_NAME = {
    "item_id": "Enter the Item ID of an Active item of this bid, as Takeoff Detail shows it "
    "(for example P22-0001), or of an estimate-only -EST item",
}
LISTED = 8  # a choice column with this many values or fewer names them in the fix

# What to enter, per takeoff grid column (8.7, 8.7a; the workbook's Takeoff Detail headers).
TAKEOFF_ENTER = {
    "Raw Quantity": 'Enter a number above 0, or "Unknown" with an RFI in Linked RFI ID, or '
    "leave it blank and give a Formula or Dimensions",
    "Linked RFI ID": "Enter the RFI ID of an RFI on this bid's RFI log (T8)",
    "Formula or Dimensions": "Enter dimensions such as 12'-6\", 3 x 20' or 4 x 3 x 0.5, or "
    "type the Raw Quantity instead",
    "Waste %": 'Enter a fraction such as 0.05 for 5 %, "Unknown" or "Not applicable: <reason>"',
    "Units per Purchase Unit": 'Enter a number, "Unknown" or "Not applicable: <reason>"',
    "Sheet": "Enter a sheet number from this bid's Sheet Register; a Scaled line needs a sheet "
    "whose scale check passed",
    "Source Document": "With no sheet, enter another document of the bid",
    "Source Reason": "With no sheet, enter a short reason for using that document",
    "Item ID": "Leave Item ID blank for a new row",
}
TAKEOFF_LISTS = ("Measurement Method", "Unit", "Confidence", "Package")


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:] if text else text


def say(header: str, wrong: str, enter: str) -> str:
    """ "<Header>: <what is wrong>. <What to enter>." The engine's words are kept as written,
    and the second sentence is left out when the first already says what to enter."""
    wrong = wrong.strip().rstrip(".")
    lead = f"{header}: {wrong}." if header and not wrong.startswith(header) else f"{wrong}."
    if not enter or enter.lower().rstrip(".") in wrong.lower():
        return _sentence(lead)
    return f"{_sentence(lead)} {_sentence(enter.strip().rstrip('.'))}."


def grid_enter(col: Any, options: list[tuple[str, str]] | None = None) -> str:
    """What to enter in one register-grid column (its kind, or its listed values)."""
    values = [label for value, label in (options or []) if value] or list(col.choices)
    if col.kind == "choice" or (options and col.kind in ("text", "choice")):
        if values and len(values) <= LISTED:
            return "Choose one of: " + ", ".join(values)
        return "Choose one of the listed values"
    if col.kind == "text" and getattr(col, "name", "") in ENTER_BY_NAME:
        return ENTER_BY_NAME[col.name]
    return ENTER.get(col.kind, ENTER["text"])


def grid_fix(col: Any, message: str, options: list[tuple[str, str]] | None = None) -> str:
    """A register-grid refusal (grids.save_row GridInputError) for one column, as its fix."""
    if message.startswith(("a ", "an ")):  # the engine already says what to enter
        return say(col.header, "the value is not accepted", f"Enter {message}")
    if col.kind in ("date", "time") and message != "required":
        if message.startswith(("Invalid", "invalid", "month", "day", "year", "hour")):
            message = f"not a {col.kind}"  # Python's own parse error, put in plain words
    if message.endswith("is already used on this bid"):  # BS-022
        return say(col.header, message, "Enter an ID that no other row of this bid has")
    if message == "required":
        message = "required, and nothing was entered"
    return say(col.header, message, grid_enter(col, options))


def row_fix(message: str) -> str:
    """A refusal of the whole row (GridInputError key "")."""
    return say(
        "",
        f"This row was not saved: {message}",
        "Change the values the message names and save again",
    )


def grid_fixes(columns: Any, errors: dict[str, str]) -> dict[str, str]:
    """Every GridInputError message turned into its fix, by column name ("" for the row)."""
    by_name = {c.name: c for c in columns}
    fixes = {}
    for name, message in errors.items():
        col = by_name.get(name)
        fixes[name] = grid_fix(col, message) if col is not None else row_fix(message)
    return fixes


def takeoff_fix(header: str, message: str) -> str:
    """A takeoff grid cell refusal (the 8.7 upload row checks, the grid's own checks)."""
    if header in TAKEOFF_LISTS:
        enter = f"Choose a {header.lower()} from the list"
    else:
        enter = TAKEOFF_ENTER.get(header, f"Enter the {header}")
    return say(header, message, enter)
