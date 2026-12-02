"""Flat, tabular views of an annotation for pandas, CSV and other tools.

``to_records`` gives one dict per dialogue act, ``to_component_records`` one per
segment component. Both return plain lists of dicts with no dependencies, so
``pandas.DataFrame(to_records(ann))`` works directly.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .model import Annotation, CharSpan, Modality, TimeSpan
from .query import act_time_range

TextSource = Mapping[str, str] | Callable[[str], str | None]

ACT_COLUMNS = [
    "conversation_id", "act_id", "segment_ids", "sender", "addressees", "other_participants",
    "dimension", "function", "certainty", "conditionality", "sentiment",
    "responds_to", "feedback_on", "start_ms", "end_ms", "modalities",
    "source", "annotator", "confidence", "status", "text",
]
COMPONENT_COLUMNS = [
    "conversation_id", "segment_id", "participant", "modality", "media",
    "start_ms", "end_ms", "char_start", "char_end",
]


def _mod(m: Modality | str) -> str:
    return m.value if isinstance(m, Modality) else m


def _text_for(text: TextSource | None, ann: Annotation, segment_ids: tuple[str, ...]) -> str | None:
    """Text of an act: per segment the ``text`` source wins, else the segment's own text."""
    parts = []
    for sid in segment_ids:
        value = None
        if text is not None:
            value = text.get(sid) if isinstance(text, Mapping) else text(sid)
        if not value:
            value = ann.segment(sid).text
        if value:
            parts.append(value)
    return " ".join(parts) if parts else None


def to_records(
    ann: Annotation, *, text: TextSource | None = None, flat: bool = False
) -> list[dict[str, Any]]:
    """One record per dialogue act, in insertion order.

    List-valued fields (``segment_ids``, ``addressees``, ``responds_to`` ...) are
    Python lists, or ``;``-joined strings with ``flat=True`` (handy for CSV).
    ``start_ms``/``end_ms`` span the act's time-aligned segments (``None`` if none).
    ``text`` is the act's transcript: the segments' own ``text`` fields, joined with
    spaces. A ``text`` argument (mapping ``segment_id -> text`` or callable
    ``segment_id -> text | None``) overrides or fills in segment texts.
    """
    fdeps: dict[str, list[str]] = {}
    for d in ann.functional_dependences:
        fdeps.setdefault(d.dact_id, []).extend(d.antecedent_ids)
    fbdeps: dict[str, list[str]] = {}
    for d in ann.feedback_dependences:
        fbdeps.setdefault(d.dact_id, []).extend(d.segment_ids)

    rows = []
    for a in ann.dialogue_acts:
        rng = act_time_range(ann, a)
        mods = sorted({_mod(c.modality) for sid in a.segment_ids
                       for c in ann.segment(sid).components})
        p = a.provenance
        row: dict[str, Any] = {
            "conversation_id": ann.conversation.id,
            "act_id": a.id,
            "segment_ids": list(a.segment_ids),
            "sender": a.sender_id,
            "addressees": list(a.addressee_ids),
            "other_participants": list(a.other_participant_ids),
            "dimension": a.dimension,
            "function": a.function,
            "certainty": a.qualifiers.certainty,
            "conditionality": a.qualifiers.conditionality,
            "sentiment": a.qualifiers.sentiment,
            "responds_to": fdeps.get(a.id, []),
            "feedback_on": fbdeps.get(a.id, []),
            "start_ms": rng[0] if rng else None,
            "end_ms": rng[1] if rng else None,
            "modalities": mods,
            "source": p.source if p else None,
            "annotator": p.annotator if p else None,
            "confidence": p.confidence if p else None,
            "status": p.status if p else "accepted",
            "text": _text_for(text, ann, a.segment_ids),
        }
        if flat:
            row = {k: (";".join(v) if isinstance(v, list) else v) for k, v in row.items()}
        rows.append(row)
    return rows


def to_component_records(ann: Annotation) -> list[dict[str, Any]]:
    """One record per segment component (the multimodal view)."""
    rows = []
    for s in ann.segments:
        for c in s.components:
            row: dict[str, Any] = {
                "conversation_id": ann.conversation.id,
                "segment_id": s.id,
                "participant": c.participant_id,
                "modality": _mod(c.modality),
                "media": c.anchor.media_id,
                "start_ms": None, "end_ms": None, "char_start": None, "char_end": None,
            }
            if isinstance(c.anchor, TimeSpan):
                row["start_ms"], row["end_ms"] = c.anchor.start_ms, c.anchor.end_ms
            elif isinstance(c.anchor, CharSpan):
                row["char_start"], row["char_end"] = c.anchor.start, c.anchor.end
            rows.append(row)
    return rows


def to_csv(
    ann: Annotation, path: str | Path, *, text: TextSource | None = None,
    components: bool = False,
) -> None:
    """Write act records (or component records) as CSV; lists are ``;``-joined."""
    if components:
        rows, cols = to_component_records(ann), COMPONENT_COLUMNS
    else:
        rows, cols = to_records(ann, text=text, flat=True), ACT_COLUMNS
    with Path(path).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
