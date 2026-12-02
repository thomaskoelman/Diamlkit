"""Pluggable annotation logic (dependency injection).

diamlkit does not decide *what* the dialogue acts of a segment are. That is the
job of an **annotator**: any object with a ``propose(context)`` method (a human
interface, an LLM wrapper, a rule-based policy, a replay of gold data ...) or
simply a function ``context -> proposals``. The annotator is injected into
:func:`annotate` / :func:`aannotate` (or ``AnnotationBuilder.annotate``), which
take care of state, validation, ids and provenance::

    class MyPolicy:
        source = "rule"            # optional: provenance source (default "model")
        name = "my-policy-v1"      # optional: provenance annotator name

        def propose(self, ctx):    # may also be ``async def``
            text = ctx.text() or ""
            return [ActProposal("propositionalQuestion")] if text.endswith("?") else []

    result = annotate(builder, MyPolicy())

The annotator sees an immutable :class:`AnnotationContext` and returns
:class:`ActProposal` objects. A proposal that the builder rejects (unknown
function, wrong dimension ...) never raises into the caller by default; it is
reported in :attr:`AnnotateResult.rejected` (pass ``strict=True`` to raise).
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from .model import Annotation, DialogueAct, Provenance
from .query import OpenAct, open_acts, timeline
from .taxonomy import Taxonomy

if TYPE_CHECKING:
    from .builder import AnnotationBuilder


def _tuple(value: str | Iterable[str] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


# --------------------------------------------------------------------------
# what an annotator receives and returns
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AnnotationContext:
    """Read-only view handed to an annotator for one target segment."""

    annotation: Annotation          # snapshot of everything annotated so far
    segment_ids: tuple[str, ...]    # the segment(s) to annotate (normally one)
    taxonomy: Taxonomy
    open_acts: tuple[OpenAct, ...]  # acts still awaiting a response

    @property
    def target(self) -> str:
        return self.segment_ids[0]

    def text(self, segment_id: str | None = None) -> str | None:
        """Transcript text of the target segment (or of ``segment_id``)."""
        return self.annotation.segment(segment_id or self.target).text

    def speakers(self, segment_id: str | None = None) -> tuple[str, ...]:
        """Participants who produced components of the segment."""
        seg = self.annotation.segment(segment_id or self.target)
        return tuple(dict.fromkeys(c.participant_id for c in seg.components))

    def recent_acts(self, n: int = 5) -> list[DialogueAct]:
        """The last ``n`` acts, in chronological order."""
        return timeline(self.annotation)[-n:] if n > 0 else []

    def open_acts_for(self, participant: str) -> list[OpenAct]:
        """Open acts addressed to ``participant`` (what they may be responding to)."""
        return [o for o in self.open_acts if participant in o.act.addressee_ids]


@dataclass(frozen=True)
class ActProposal:
    """A dialogue act an annotator wants to add. Unset fields get the builder's defaults.

    ``status`` defaults to ``"proposed"``: an external program proposes and
    something else (typically a human) accepts. A human annotator interface
    would return ``status="accepted"``. ``rationale`` is passed back in the
    result for review UIs but is not stored in the annotation. ``id`` lets one
    proposal batch refer to another (``responds_to``) before ids exist.
    """

    function: str
    dimension: str | None = None
    segment_ids: tuple[str, ...] = ()           # empty = the context's target segment
    sender: str | None = None
    addressees: tuple[str, ...] | None = None
    others: tuple[str, ...] = ()
    responds_to: tuple[str, ...] = ()
    feedback_on: tuple[str, ...] = ()
    certainty: str | None = None
    conditionality: str | None = None
    sentiment: str | None = None
    confidence: float | None = None
    status: Literal["proposed", "accepted"] = "proposed"
    rationale: str | None = None
    provenance: Provenance | None = None        # overrides the derived provenance
    id: str | None = None

    def __post_init__(self) -> None:
        for name in ("segment_ids", "others", "responds_to", "feedback_on"):
            object.__setattr__(self, name, _tuple(getattr(self, name)))
        if self.addressees is not None:
            object.__setattr__(self, "addressees", _tuple(self.addressees))


@runtime_checkable
class Annotator(Protocol):
    """Anything that can propose dialogue acts for a segment."""

    def propose(self, context: AnnotationContext) -> Sequence[ActProposal]: ...


@runtime_checkable
class AsyncAnnotator(Protocol):
    """Same, for annotators that await I/O (LLM calls, UIs, queues)."""

    async def propose(self, context: AnnotationContext) -> Sequence[ActProposal]: ...


class AnnotatorBase(ABC):
    """Optional base class for annotators that prefer an explicit interface.

    Subclass it, implement :meth:`propose`, and optionally set ``source`` (one of
    ``"human"``, ``"model"``, ``"rule"``, ``"import"``) and ``name``, which end up
    in the provenance of every act the annotator proposes.
    """

    source: Literal["human", "model", "rule", "import"] = "model"
    name: str | None = None

    @abstractmethod
    def propose(self, context: AnnotationContext) -> Sequence[ActProposal]: ...


class AsyncAnnotatorBase(ABC):
    """Asynchronous counterpart of :class:`AnnotatorBase` (use with :func:`aannotate`)."""

    source: Literal["human", "model", "rule", "import"] = "model"
    name: str | None = None

    @abstractmethod
    async def propose(self, context: AnnotationContext) -> Sequence[ActProposal]: ...


AnnotatorLike = Annotator | AsyncAnnotator | Callable[[AnnotationContext], object]


# --------------------------------------------------------------------------
# results
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Rejection:
    segment_id: str
    proposal: ActProposal
    reason: str


@dataclass
class AnnotateResult:
    added: list[str] = field(default_factory=list)          # ids of acts added
    rejected: list[Rejection] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.rejected


# --------------------------------------------------------------------------
# runner
# --------------------------------------------------------------------------


def _resolve(annotator: AnnotatorLike) -> Callable[[AnnotationContext], object]:
    fn = getattr(annotator, "propose", None)
    if fn is None and callable(annotator):
        fn = annotator
    if fn is None:
        raise TypeError("annotator must have a propose(context) method or be callable")
    return fn


def _targets(builder: AnnotationBuilder, segments: str | Iterable[str] | None) -> tuple[str, ...]:
    ann = builder.build()
    if segments is None:
        annotated = {sid for a in ann.dialogue_acts for sid in a.segment_ids}
        return tuple(s.id for s in ann.segments if s.id not in annotated)
    ids = _tuple(segments)
    known = {s.id for s in ann.segments}
    for sid in ids:
        if sid not in known:
            from .builder import AnnotationError
            raise AnnotationError(f"unknown segment {sid!r}")
    return ids


def _context(builder: AnnotationBuilder, segment_id: str) -> AnnotationContext:
    ann = builder.build()
    return AnnotationContext(ann, (segment_id,), builder.taxonomy,
                             tuple(open_acts(ann, builder.taxonomy)))


def _check_proposals(annotator: AnnotatorLike, proposals: object) -> list[ActProposal]:
    if isinstance(proposals, (str, bytes)) or not isinstance(proposals, Iterable):
        raise TypeError(f"annotator must return a sequence of ActProposal, got {type(proposals).__name__}")
    out = list(proposals)
    for p in out:
        if not isinstance(p, ActProposal):
            raise TypeError(f"annotator returned {type(p).__name__}, expected ActProposal")
    return out


def _apply(builder: AnnotationBuilder, annotator: AnnotatorLike, segment_id: str,
           proposals: list[ActProposal], strict: bool, result: AnnotateResult) -> None:
    from .builder import AnnotationError

    for p in proposals:
        prov = p.provenance or Provenance(
            source=getattr(annotator, "source", "model"),
            annotator=getattr(annotator, "name", None),
            confidence=p.confidence,
            status=p.status,
        )
        try:
            aid = builder.act(
                p.segment_ids or (segment_id,), p.function,
                sender=p.sender, addressees=p.addressees, dimension=p.dimension,
                others=p.others, responds_to=p.responds_to, feedback_on=p.feedback_on,
                certainty=p.certainty, conditionality=p.conditionality,
                sentiment=p.sentiment, provenance=prov, id=p.id)
        except AnnotationError as e:
            if strict:
                raise
            result.rejected.append(Rejection(segment_id, p, str(e)))
        else:
            result.added.append(aid)


def annotate(
    builder: AnnotationBuilder,
    annotator: AnnotatorLike,
    segments: str | Iterable[str] | None = None,
    *,
    strict: bool = False,
) -> AnnotateResult:
    """Ask ``annotator`` for acts on each target segment and add the valid ones.

    ``segments`` defaults to every segment that has no acts yet. The annotator is
    called once per segment, in order, and sees the acts added for earlier
    segments. If the annotator itself raises, the exception propagates and acts
    added so far are kept (use ``builder.undo()`` to revert).
    """
    fn = _resolve(annotator)
    result = AnnotateResult()
    for sid in _targets(builder, segments):
        raw = fn(_context(builder, sid))
        if inspect.isawaitable(raw):
            if inspect.iscoroutine(raw):
                raw.close()
            raise TypeError("annotator is asynchronous; use aannotate() instead of annotate()")
        _apply(builder, annotator, sid, _check_proposals(annotator, raw), strict, result)
    return result


async def aannotate(
    builder: AnnotationBuilder,
    annotator: AnnotatorLike,
    segments: str | Iterable[str] | None = None,
    *,
    strict: bool = False,
) -> AnnotateResult:
    """Async version of :func:`annotate`; accepts sync or async annotators."""
    fn = _resolve(annotator)
    result = AnnotateResult()
    for sid in _targets(builder, segments):
        raw = fn(_context(builder, sid))
        if inspect.isawaitable(raw):
            raw = await raw
        _apply(builder, annotator, sid, _check_proposals(annotator, raw), strict, result)
    return result


__all__ = [
    "ActProposal", "AnnotateResult", "AnnotationContext", "Annotator", "AnnotatorBase",
    "AnnotatorLike", "AsyncAnnotator", "AsyncAnnotatorBase", "Rejection", "aannotate", "annotate",
]
