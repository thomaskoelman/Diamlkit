"""JSON serialization of :class:`~diamlkit.model.Annotation`.

The JSON mirrors the dataclasses. ``None`` values and empty tuples are omitted.
The top-level object carries ``"format": "diamlkit-json"`` and a ``"version"``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..model import (
    Annotation, CharSpan, Component, Conversation, DialogueAct, FeedbackDependence,
    FunctionalDependence, FunctionalSegment, Media, Modality, Participant, Provenance,
    Qualifiers, RhetoricalLink, TimeSpan,
)
from .errors import FormatError

FORMAT = "diamlkit-json"
VERSION = 1

# --------------------------------------------------------------------------
# to dict
# --------------------------------------------------------------------------


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None and v != []}


def _modality_str(m: Modality | str) -> str:
    return m.value if isinstance(m, Modality) else m


def _anchor_to_dict(a: TimeSpan | CharSpan) -> dict[str, Any]:
    if isinstance(a, TimeSpan):
        return {"type": "time", "media_id": a.media_id, "start_ms": a.start_ms, "end_ms": a.end_ms}
    return {"type": "char", "media_id": a.media_id, "start": a.start, "end": a.end}


def to_dict(ann: Annotation) -> dict[str, Any]:
    conv = ann.conversation
    return {
        "format": FORMAT,
        "version": VERSION,
        "taxonomy": ann.taxonomy,
        "conversation": _clean({
            "id": conv.id,
            "language": conv.language,
            "participants": [_clean({"id": p.id, "name": p.name, "role": p.role})
                             for p in conv.participants],
            "media": [{"id": m.id, "uri": m.uri, "kind": m.kind} for m in conv.media],
        }),
        "segments": [
            _clean({"id": s.id, "text": s.text, "components": [
                {"anchor": _anchor_to_dict(c.anchor), "modality": _modality_str(c.modality),
                 "participant_id": c.participant_id}
                for c in s.components]})
            for s in ann.segments
        ],
        "dialogue_acts": [_act_to_dict(a) for a in ann.dialogue_acts],
        "functional_dependences": [
            {"dact_id": d.dact_id, "antecedent_ids": list(d.antecedent_ids)}
            for d in ann.functional_dependences],
        "feedback_dependences": [
            {"dact_id": d.dact_id, "segment_ids": list(d.segment_ids)}
            for d in ann.feedback_dependences],
        "rhetorical_links": [
            {"relation": r.relation, "antecedent_id": r.antecedent_id, "relatum_id": r.relatum_id}
            for r in ann.rhetorical_links],
    }


def _act_to_dict(a: DialogueAct) -> dict[str, Any]:
    q = a.qualifiers
    qualifiers = _clean({"certainty": q.certainty, "conditionality": q.conditionality,
                         "sentiment": q.sentiment})
    prov = None
    if a.provenance is not None:
        p = a.provenance
        prov = _clean({"source": p.source, "annotator": p.annotator,
                       "confidence": p.confidence, "status": p.status})
    return _clean({
        "id": a.id,
        "segment_ids": list(a.segment_ids),
        "sender_id": a.sender_id,
        "addressee_ids": list(a.addressee_ids),
        "other_participant_ids": list(a.other_participant_ids),
        "dimension": a.dimension,
        "function": a.function,
        "qualifiers": qualifiers or None,
        "provenance": prov,
    })


# --------------------------------------------------------------------------
# from dict
# --------------------------------------------------------------------------


def _req(d: Mapping[str, Any], key: str, where: str) -> Any:
    if not isinstance(d, Mapping) or key not in d:
        raise FormatError(f"{where}: missing required field {key!r}")
    return d[key]


def _list(d: Mapping[str, Any], key: str, where: str, required: bool = False) -> list[Any]:
    if key not in d:
        if required:
            raise FormatError(f"{where}: missing required field {key!r}")
        return []
    v = d[key]
    if not isinstance(v, list):
        raise FormatError(f"{where}: field {key!r} must be a list")
    return v


def _int(v: Any, where: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise FormatError(f"{where}: expected an integer, got {v!r}")
    return v


def _ids(d: Mapping[str, Any], key: str, where: str, required: bool = False) -> tuple[str, ...]:
    return tuple(str(x) for x in _list(d, key, where, required))


def _modality(s: str) -> Modality | str:
    try:
        return Modality(s)
    except ValueError:
        return s


def _anchor_from_dict(d: Mapping[str, Any], where: str) -> TimeSpan | CharSpan:
    t = _req(d, "type", where)
    media_id = _req(d, "media_id", where)
    if t == "time":
        return TimeSpan(media_id, _int(_req(d, "start_ms", where), where),
                        _int(_req(d, "end_ms", where), where))
    if t == "char":
        return CharSpan(media_id, _int(_req(d, "start", where), where),
                        _int(_req(d, "end", where), where))
    raise FormatError(f"{where}: unknown anchor type {t!r}")


def from_dict(data: Mapping[str, Any]) -> Annotation:
    if not isinstance(data, Mapping):
        raise FormatError("top level must be a JSON object")
    if data.get("format") != FORMAT:
        raise FormatError(f"not a {FORMAT} document (format={data.get('format')!r})")
    if data.get("version") != VERSION:
        raise FormatError(f"unsupported version {data.get('version')!r} (expected {VERSION})")
    cd = _req(data, "conversation", "document")
    conv = Conversation(
        id=_req(cd, "id", "conversation"),
        participants=tuple(
            Participant(_req(p, "id", "participant"), p.get("name"), p.get("role"))
            for p in _list(cd, "participants", "conversation")),
        media=tuple(
            Media(_req(m, "id", "media"), _req(m, "uri", "media"), _req(m, "kind", "media"))
            for m in _list(cd, "media", "conversation")),
        language=cd.get("language"),
    )
    segments = []
    for s in _list(data, "segments", "document"):
        sid = _req(s, "id", "segment")
        comps = tuple(
            Component(
                anchor=_anchor_from_dict(_req(c, "anchor", f"segment {sid}"), f"segment {sid}"),
                modality=_modality(_req(c, "modality", f"segment {sid}")),
                participant_id=_req(c, "participant_id", f"segment {sid}"))
            for c in _list(s, "components", f"segment {sid}", required=True))
        text = s.get("text")
        if text is not None and not isinstance(text, str):
            raise FormatError(f"segment {sid}: 'text' must be a string")
        segments.append(FunctionalSegment(sid, comps, text))
    return Annotation(
        conversation=conv,
        segments=tuple(segments),
        dialogue_acts=tuple(_act_from_dict(a) for a in _list(data, "dialogue_acts", "document")),
        functional_dependences=tuple(
            FunctionalDependence(_req(d, "dact_id", "functional dependence"),
                                 _ids(d, "antecedent_ids", "functional dependence", True))
            for d in _list(data, "functional_dependences", "document")),
        feedback_dependences=tuple(
            FeedbackDependence(_req(d, "dact_id", "feedback dependence"),
                               _ids(d, "segment_ids", "feedback dependence", True))
            for d in _list(data, "feedback_dependences", "document")),
        rhetorical_links=tuple(
            RhetoricalLink(_req(r, "relation", "rhetorical link"),
                           _req(r, "antecedent_id", "rhetorical link"),
                           _req(r, "relatum_id", "rhetorical link"))
            for r in _list(data, "rhetorical_links", "document")),
        taxonomy=data.get("taxonomy", "iso24617-2:2012"),
    )


def _act_from_dict(d: Mapping[str, Any]) -> DialogueAct:
    aid = _req(d, "id", "dialogue act")
    where = f"dialogue act {aid}"
    q = d.get("qualifiers") or {}
    p = d.get("provenance")
    prov = None
    if p is not None:
        prov = Provenance(
            source=_req(p, "source", where), annotator=p.get("annotator"),
            confidence=p.get("confidence"), status=p.get("status", "accepted"))
    return DialogueAct(
        id=aid,
        segment_ids=_ids(d, "segment_ids", where, True),
        sender_id=_req(d, "sender_id", where),
        addressee_ids=_ids(d, "addressee_ids", where, True),
        dimension=_req(d, "dimension", where),
        function=_req(d, "function", where),
        other_participant_ids=_ids(d, "other_participant_ids", where),
        qualifiers=Qualifiers(q.get("certainty"), q.get("conditionality"), q.get("sentiment")),
        provenance=prov,
    )


# --------------------------------------------------------------------------
# strings and files
# --------------------------------------------------------------------------


def dumps(ann: Annotation, *, indent: int | None = 2) -> str:
    return json.dumps(to_dict(ann), indent=indent, ensure_ascii=False)


def loads(text: str) -> Annotation:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise FormatError(f"invalid JSON: {e}") from e
    return from_dict(data)


def dump(ann: Annotation, path: str | Path, *, indent: int | None = 2) -> None:
    Path(path).write_text(dumps(ann, indent=indent) + "\n", encoding="utf-8")


def load(path: str | Path) -> Annotation:
    return loads(Path(path).read_text(encoding="utf-8"))
