"""Supplier data for the BOM (docs/SOURCING.md). Pure functions: item keys, BOM item resolution, findings, directory CSV / XLSX
import-export validation. The database glue and routes are in dronecad/app/sourcing_service.py. The module holds NO supplier data."""
from .core import (DISCLAIMER, SourcingError, bom_items, bom_view, catalogue, choose_record, normalize_item_key, sourcing_findings)  # noqa: F401
