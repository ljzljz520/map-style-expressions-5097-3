"""Map-style expression engine (zero third-party dependencies)."""

from .pipeline import Pipeline, fresh_document
from .reference import reference_bucket, reference_hits
from .sample import SAMPLE_DOCUMENT, ZOOM_THRESHOLDS, all_rules
from .values import EMPTY, FAILURE, MISSING, Failure, classify, state_name

__all__ = [
    "Pipeline",
    "fresh_document",
    "reference_hits",
    "reference_bucket",
    "SAMPLE_DOCUMENT",
    "ZOOM_THRESHOLDS",
    "all_rules",
    "EMPTY",
    "FAILURE",
    "MISSING",
    "Failure",
    "classify",
    "state_name",
]
