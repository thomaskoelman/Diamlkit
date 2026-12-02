"""Reading and writing annotations (JSON and DiAML-style XML)."""

from __future__ import annotations

from pathlib import Path

from ..model import Annotation
from . import diaml_xml, elan, json_io
from .errors import FormatError

__all__ = ["FormatError", "diaml_xml", "elan", "json_io", "load_annotation", "save_annotation"]

_XML_SUFFIXES = {".xml", ".diaml"}
_ELAN_SUFFIXES = {".eaf"}


def load_annotation(path: str | Path) -> Annotation:
    """Load an annotation, choosing the format from the file suffix."""
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        return json_io.load(path)
    if suffix in _XML_SUFFIXES:
        return diaml_xml.load(path)
    if suffix in _ELAN_SUFFIXES:
        return elan.load(path)
    raise FormatError(f"cannot infer format from suffix {suffix!r} (use .json, .xml, .diaml or .eaf)")


def save_annotation(ann: Annotation, path: str | Path) -> None:
    """Save an annotation, choosing the format from the file suffix."""
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        json_io.dump(ann, path)
    elif suffix in _XML_SUFFIXES:
        diaml_xml.dump(ann, path)
    elif suffix in _ELAN_SUFFIXES:
        elan.dump(ann, path)
    else:
        raise FormatError(f"cannot infer format from suffix {suffix!r} (use .json, .xml, .diaml or .eaf)")
