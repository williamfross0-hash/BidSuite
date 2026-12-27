"""The validation stack's settings: BidSuite's production settings, unchanged, plus one thing only: server errors are
written to the web log with their traceback, so a failure found by the harness can be diagnosed (see BS-057)."""
from app.config.settings.prod import *  # noqa: F401,F403
from app.config.settings.prod import LOGGING as _L
import copy
LOGGING = copy.deepcopy(_L)
LOGGING.setdefault("handlers", {})["bsv_errors"] = {"class": "logging.StreamHandler"}
LOGGING.setdefault("loggers", {})["django.request"] = {"handlers": ["bsv_errors"], "level": "ERROR", "propagate": False}
