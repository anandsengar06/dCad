"""YAML parsing that keeps line numbers (ruamel round-trip) and hands back plain Python data."""
from __future__ import annotations

from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError


class YamlSyntaxError(Exception):
    def __init__(self, message: str, line: int | None):
        super().__init__(message)
        self.message = message
        self.line = line


def _plain(node: Any) -> Any:
    if isinstance(node, CommentedMap):
        return {str(k): _plain(v) for k, v in node.items()}
    if isinstance(node, CommentedSeq):
        return [_plain(v) for v in node]
    return node


def parse(text: str) -> tuple[Any, Any]:
    """Return (plain_data, round_trip_tree). Duplicate keys are an error."""
    yaml = YAML(typ="rt")
    yaml.allow_duplicate_keys = False
    try:
        tree = yaml.load(text)
    except YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        msg = (getattr(e, "problem", None) or str(e)).strip().splitlines()[0]
        raise YamlSyntaxError(msg, mark.line + 1 if mark else None) from None
    if tree is None:
        raise YamlSyntaxError("file is empty", 1)
    return _plain(tree), tree


def line_of(tree: Any, path: list[str | int]) -> int | None:
    """1-based line of the node at `path`, or of the deepest ancestor that exists."""
    node, line = tree, None
    for key in path:
        try:
            lc = node.lc
            if isinstance(node, CommentedMap):
                line = lc.data[key][0] + 1 if key in lc.data else line
            elif isinstance(node, CommentedSeq):
                line = lc.data[key][0] + 1
            node = node[key]
        except (AttributeError, KeyError, IndexError, TypeError):
            break
    if line is None and hasattr(tree, "lc"):
        line = tree.lc.line + 1
    return line


def format_path(path: list[str | int]) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out
