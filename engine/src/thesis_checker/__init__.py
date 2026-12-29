"""Checks that the references in a thesis exist and are described correctly."""

from .models import CheckReport, Document, Reference, ReferenceResult, Status
from .pipeline import Settings, check_references
from .readers import UnreadableFile, read

__version__ = "0.2.3"
__all__ = [
    "CheckReport",
    "Document",
    "Reference",
    "ReferenceResult",
    "Settings",
    "Status",
    "UnreadableFile",
    "check_references",
    "read",
]
