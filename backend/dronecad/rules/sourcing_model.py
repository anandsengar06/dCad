"""sourcing.yaml: sourcing rules for the bought-in parts of a BOM (SRC-* rules, docs/SOURCING.md). All values PLACEHOLDER.

The file holds NO supplier data (names, part numbers, prices, lead times belong to purchasing and live in the directory the app
stores). It only decides which gaps in that directory become WARN findings on a BOM and with which threshold. Optional file:
without it the sourcing features answer SOURCING_RULES_MISSING (409), never a silent default.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .models import Meta, Rule, Strict

Status = Literal["approved", "pending", "blocked"]
STATUSES: tuple[str, ...] = ("approved", "pending", "blocked")


class SrcDirectory(Rule):
    """SRC-DIR-001: directory policy."""
    default_status: Status
    max_records_per_item_count: Annotated[int, Field(ge=1, le=50)]
    require_currency_with_price: bool


class SrcFlag(Rule):
    """SRC-NSP-001 / SRC-SGL-001 / SRC-APR-001: a finding that is on or off."""
    enabled: bool


class SrcLeadTime(Rule):
    """SRC-LTM-001: lead-time threshold."""
    enabled: bool
    lead_time_warn_days: Annotated[float, Field(gt=0, le=3650)]
    warn_when_missing: bool


class SrcMoq(Rule):
    """SRC-MOQ-001: MOQ against the monthly need."""
    enabled: bool
    moq_to_monthly_need_ratio: Annotated[float, Field(gt=0, le=1000)]


class SrcPricing(Rule):
    """SRC-PRC-001: purchased-parts cost from recorded prices only."""
    show_purchased_cost: bool
    unpriced_label: Annotated[str, Field(min_length=3, max_length=60)]


class SourcingFile(Strict):
    meta: Meta
    directory: SrcDirectory
    no_supplier: SrcFlag
    single_source: SrcFlag
    lead_time: SrcLeadTime
    approval: SrcFlag
    moq: SrcMoq
    pricing: SrcPricing
