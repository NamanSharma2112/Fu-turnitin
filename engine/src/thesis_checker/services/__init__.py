"""The outside databases. Each one turns its own answers into plain `Record` objects."""

from .base import Caller, Sent, ServiceDown
from .crossref import Crossref
from .datacite import DataCite
from .openalex import OpenAlex
from .registry import DoiRegistry

__all__ = ["Caller", "Crossref", "DataCite", "DoiRegistry", "OpenAlex", "Sent", "ServiceDown"]
