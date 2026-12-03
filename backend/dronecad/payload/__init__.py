"""Swappable payload mode (docs/PAYLOAD_SWAP.md): the user's own payload interface definition and the swap CG check.

Pure, deterministic modules (no I/O): `interface` validates the user's definition, `swap` evaluates the swap range against a balance report.
Nothing here moves a part or changes a stored mass; it reports and suggests. Not a structural, thermal, EMI or airworthiness analysis."""
from .interface import PayloadError, parse_interface, parse_options, DEFAULT_PAYLOAD_RANGE_KG, DEFAULT_UAV_CLASS_KG
from .swap import swap_check

__all__ = ["PayloadError", "parse_interface", "parse_options", "swap_check", "DEFAULT_PAYLOAD_RANGE_KG", "DEFAULT_UAV_CLASS_KG"]
