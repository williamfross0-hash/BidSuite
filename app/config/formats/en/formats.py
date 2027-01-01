"""How dates read on every page that names no format of its own (BS-125): the year-month-day
the other pages already use, so one table never shows two styles. Django reads these names."""

DATE_FORMAT = SHORT_DATE_FORMAT = "Y-m-d"
DATETIME_FORMAT = SHORT_DATETIME_FORMAT = "Y-m-d H:i T"
TIME_FORMAT = "H:i"
