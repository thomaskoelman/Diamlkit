"""Read-only queries over an :class:`~diamlkit.model.Annotation`.

Works on finished or partially built annotations (use ``AnnotationBuilder.build()``,
or the delegating methods on the builder). Functions that need the taxonomy
default to the edition the annotation declares.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from .model import Annotation, DialogueAct, FunctionalSegment, Modality, TimeSpan
from .taxonomy import Taxonomy


def _modality_str(m: Modality | str) -> str:
    return m.value if isinstance(m, Modality) else m


def _tax(ann: Annotation, taxonomy: Taxonomy | None) -> Taxonomy:
    return taxonomy if taxonomy is not None else Taxonomy.load(ann.taxonomy)


def _rejected(act: DialogueAct) -> bool:
    return act.provenance is not None and act.provenance.status == "rejected"


# --------------------------------------------------------------------------
# time and order
# --------------------------------------------------------------------------


def segment_time_range(segment: FunctionalSegment) -> tuple[int, int] | None:
    """(earliest start, latest end) in ms over the segment's time-aligned components."""
    spans = [c.anchor for c in segment.components if isinstance(c.anchor, TimeSpan)]
    if not spans:
        return None
    return min(s.start_ms for s in spans), max(s.end_ms for s in spans)


def act_time_range(ann: Annotation, act: DialogueAct) -> tuple[int, int] | None:
    """(earliest start, latest end) in ms over all of the act's segments, if time-aligned."""
    ranges = [r for sid in act.segment_ids
              if (r := segment_time_range(ann.segment(sid))) is not None]
    if not ranges:
        return None
    return min(r[0] for r in ranges), max(r[1] for r in ranges)


def timeline(ann: Annotation) -> list[DialogueAct]:
    """Acts in chronological order (by start time; untimed acts keep insertion order, last)."""
    inf = float("inf")
    keyed = []
    for i, act in enumerate(ann.dialogue_acts):
        r = act_time_range(ann, act)
        keyed.append(((r[0] if r else inf), i, act))
    return [a for _, _, a in sorted(keyed, key=lambda t: (t[0], t[1]))]


def act_text(ann: Annotation, act: DialogueAct) -> str | None:
    """The act's transcript: its segments' texts joined with spaces (``None`` if none)."""
    parts = [t for sid in act.segment_ids if (t := ann.segment(sid).text)]
    return " ".join(parts) if parts else None


def last_act(ann: Annotation) -> DialogueAct | None:
    """The chronologically last act, or ``None`` if there are none."""
    tl = timeline(ann)
    return tl[-1] if tl else None


# --------------------------------------------------------------------------
# finding
# --------------------------------------------------------------------------


def find_acts(
    ann: Annotation,
    *,
    sender: str | None = None,
    addressee: str | None = None,
    dimension: str | None = None,
    function: str | None = None,
    include_subtypes: bool = True,
    segment: str | None = None,
    modality: Modality | str | None = None,
    status: str | None = None,
    text_contains: str | None = None,
    taxonomy: Taxonomy | None = None,
) -> list[DialogueAct]:
    """Acts matching all given criteria, in insertion order.

    ``function`` also matches subtypes (``"answer"`` matches ``confirm``) unless
    ``include_subtypes=False``. ``modality`` matches acts having a component of
    that modality in one of their segments. ``status`` matches provenance status
    (acts without provenance count as ``"accepted"``). ``text_contains`` is a
    case-insensitive substring match on the act's transcript (see ``act_text``).
    """
    tax = _tax(ann, taxonomy) if function is not None and include_subtypes else None
    want_mod = _modality_str(modality) if modality is not None else None
    out = []
    for a in ann.dialogue_acts:
        if sender is not None and a.sender_id != sender:
            continue
        if addressee is not None and addressee not in a.addressee_ids:
            continue
        if dimension is not None and a.dimension != dimension:
            continue
        if function is not None:
            ok = tax.is_a(a.function, function) if tax is not None else a.function == function
            if not ok:
                continue
        if segment is not None and segment not in a.segment_ids:
            continue
        if want_mod is not None and not any(
                _modality_str(c.modality) == want_mod
                for sid in a.segment_ids for c in ann.segment(sid).components):
            continue
        if status is not None:
            actual = a.provenance.status if a.provenance else "accepted"
            if actual != status:
                continue
        if text_contains is not None and text_contains.lower() not in (act_text(ann, a) or "").lower():
            continue
        out.append(a)
    return out


# --------------------------------------------------------------------------
# relations
# --------------------------------------------------------------------------


def antecedents(ann: Annotation, act_id: str) -> list[DialogueAct]:
    """Acts that ``act_id`` functionally depends on."""
    ids = [i for d in ann.functional_dependences if d.dact_id == act_id for i in d.antecedent_ids]
    return [ann.act(i) for i in ids if i in {a.id for a in ann.dialogue_acts}]


def responses(ann: Annotation, act_id: str) -> list[DialogueAct]:
    """Acts that functionally depend on ``act_id``."""
    dependents = {d.dact_id for d in ann.functional_dependences if act_id in d.antecedent_ids}
    return [a for a in ann.dialogue_acts if a.id in dependents]


def feedback_on(ann: Annotation, segment_id: str) -> list[DialogueAct]:
    """Acts giving feedback about the given segment (via feedback dependences)."""
    ids = {d.dact_id for d in ann.feedback_dependences if segment_id in d.segment_ids}
    return [a for a in ann.dialogue_acts if a.id in ids]


@dataclass(frozen=True)
class OpenAct:
    """An act that invites a response which has not (yet) been annotated."""

    act: DialogueAct
    expected: tuple[str, ...]  # functions that would be a fitting response


def open_acts(
    ann: Annotation,
    taxonomy: Taxonomy | None = None,
    *,
    addressee: str | None = None,
) -> list[OpenAct]:
    """Acts awaiting a response, according to the taxonomy's ``responsive_to`` rules.

    For example an unanswered question, request, offer or greeting. An act counts
    as answered once any non-rejected act has a functional dependence on it. With
    ``addressee``, only acts addressed to that participant are returned, which
    answers "what is this participant expected to respond to?".
    """
    tax = _tax(ann, taxonomy)
    by_id = {a.id: a for a in ann.dialogue_acts}
    answered = {
        aid
        for d in ann.functional_dependences
        if d.dact_id in by_id and not _rejected(by_id[d.dact_id])
        for aid in d.antecedent_ids
    }
    out = []
    for act in ann.dialogue_acts:
        if _rejected(act) or act.id in answered:
            continue
        if addressee is not None and addressee not in act.addressee_ids:
            continue
        expected = tuple(
            f.id for f in tax.functions.values()
            if f.responsive_to is not None and tax.is_a(act.function, f.responsive_to))
        if expected:
            out.append(OpenAct(act, expected))
    return out


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------


def count_acts(ann: Annotation, by: str = "function") -> Counter[str]:
    """Count acts by ``"function"``, ``"dimension"``, ``"sender"`` or ``"status"``."""
    if by == "function":
        return Counter(a.function for a in ann.dialogue_acts)
    if by == "dimension":
        return Counter(a.dimension for a in ann.dialogue_acts)
    if by == "sender":
        return Counter(a.sender_id for a in ann.dialogue_acts)
    if by == "status":
        return Counter(a.provenance.status if a.provenance else "accepted"
                       for a in ann.dialogue_acts)
    raise ValueError(f"cannot count by {by!r} (use function, dimension, sender or status)")


def count_modalities(ann: Annotation) -> Counter[str]:
    """Count segment components by modality."""
    return Counter(_modality_str(c.modality) for s in ann.segments for c in s.components)


def acts_of(ann: Annotation, segment_ids: Iterable[str]) -> list[DialogueAct]:
    """Acts that target any of the given segments."""
    wanted = set(segment_ids)
    return [a for a in ann.dialogue_acts if wanted & set(a.segment_ids)]
