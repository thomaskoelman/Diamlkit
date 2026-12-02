"""Pluggable segmentation logic (dependency injection), the sibling of :mod:`annotators`.

A **segmenter** decides where functional segments begin and end. It receives raw
material (a typed turn, an ASR result, a chat message, gesture events ...) and returns
:class:`SegmentProposal` objects. :func:`segment` adds the valid ones to a builder;
invalid ones are reported in the result, never raised (unless ``strict=True``).

    class ByPause(SegmenterBase):
        def propose(self, ctx):
            turn = ctx.raw                      # whatever your program passes in
            return [SegmentProposal.speech(turn.speaker, s, e, text=t) for s, e, t in turn.chunks]

    segment(builder, ByPause(), my_turn)        # or: process(builder, ByPause(), my_annotator, my_turn)

Like annotators, a segmenter is any object with ``propose(context)`` (sync or ``async``),
a subclass of :class:`SegmenterBase`, or a plain function.
"""

from __future__ import annotations

import inspect
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from .annotators import AnnotateResult, _resolve, aannotate, annotate
from .model import Annotation, Media, Modality

if TYPE_CHECKING:
    from .annotators import AnnotatorLike
    from .builder import AnnotationBuilder


# --------------------------------------------------------------------------
# raw input helpers (optional: a segmenter may take any raw object)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RawEvent:
    """A non-verbal event (gesture, gaze ...) that a segmenter may fold into a segment."""

    modality: Modality | str
    participant: str
    start_ms: int
    end_ms: int
    label: str | None = None


@dataclass(frozen=True)
class RawTurn:
    """A convenient raw input: one participant's turn, positioned in time or in a text medium."""

    participant: str
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    char_offset: int | None = None   # where ``text`` starts within a text medium
    media: str | None = None
    events: tuple[RawEvent, ...] = ()


# --------------------------------------------------------------------------
# what a segmenter receives and returns
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SegmentationContext:
    annotation: Annotation          # snapshot of what exists so far
    raw: Any                        # the caller's raw input, passed through untouched
    participants: tuple[str, ...]
    media: tuple[Media, ...]


@dataclass(frozen=True)
class ComponentProposal:
    """One piece of a proposed segment: give either a time span or a character span."""

    participant: str
    modality: Modality | str = Modality.SPEECH
    media: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    char_start: int | None = None
    char_end: int | None = None

    def __post_init__(self) -> None:
        timed = self.start_ms is not None or self.end_ms is not None
        chars = self.char_start is not None or self.char_end is not None
        if timed == chars:
            raise ValueError("give either start_ms/end_ms or char_start/char_end")
        if timed and (self.start_ms is None or self.end_ms is None):
            raise ValueError("start_ms and end_ms must both be given")
        if chars and (self.char_start is None or self.char_end is None):
            raise ValueError("char_start and char_end must both be given")


@dataclass(frozen=True)
class SegmentProposal:
    components: tuple[ComponentProposal, ...]
    text: str | None = None
    id: str | None = None
    confidence: float | None = None     # reported back in results, not stored
    rationale: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "components", tuple(self.components))
        if not self.components:
            raise ValueError("a segment proposal needs at least one component")

    @classmethod
    def speech(cls, participant: str, start_ms: int, end_ms: int, text: str | None = None, *,
               media: str | None = None, modality: Modality | str = Modality.SPEECH,
               id: str | None = None, **kw: Any) -> SegmentProposal:
        comp = ComponentProposal(participant, modality, media, start_ms=start_ms, end_ms=end_ms)
        return cls((comp,), text, id, **kw)

    @classmethod
    def chars(cls, participant: str, start: int, end: int, text: str | None = None, *,
              media: str | None = None, id: str | None = None, **kw: Any) -> SegmentProposal:
        comp = ComponentProposal(participant, Modality.TEXT, media, char_start=start, char_end=end)
        return cls((comp,), text, id, **kw)


@runtime_checkable
class Segmenter(Protocol):
    def propose(self, context: SegmentationContext) -> Sequence[SegmentProposal]: ...


@runtime_checkable
class AsyncSegmenter(Protocol):
    async def propose(self, context: SegmentationContext) -> Sequence[SegmentProposal]: ...


class SegmenterBase(ABC):
    """Optional base class for an explicit interface; ``name`` is informational."""

    name: str | None = None

    @abstractmethod
    def propose(self, context: SegmentationContext) -> Sequence[SegmentProposal]: ...


class AsyncSegmenterBase(ABC):
    name: str | None = None

    @abstractmethod
    async def propose(self, context: SegmentationContext) -> Sequence[SegmentProposal]: ...


SegmenterLike = Segmenter | AsyncSegmenter | Callable[[SegmentationContext], object]


# --------------------------------------------------------------------------
# results and runner
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SegmentRejection:
    proposal: SegmentProposal
    reason: str


@dataclass
class SegmentResult:
    added: list[str] = field(default_factory=list)          # ids of segments added
    rejected: list[SegmentRejection] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.rejected


@dataclass
class ProcessResult:
    segments: SegmentResult
    annotations: AnnotateResult

    @property
    def ok(self) -> bool:
        return self.segments.ok and self.annotations.ok


def _context(builder: AnnotationBuilder, raw: Any) -> SegmentationContext:
    ann = builder.build()
    return SegmentationContext(ann, raw, tuple(p.id for p in ann.conversation.participants),
                               ann.conversation.media)


def _check(proposals: object) -> list[SegmentProposal]:
    if isinstance(proposals, (str, bytes)) or not isinstance(proposals, Iterable):
        raise TypeError(f"segmenter must return a sequence of SegmentProposal, got {type(proposals).__name__}")
    out = list(proposals)
    for p in out:
        if not isinstance(p, SegmentProposal):
            raise TypeError(f"segmenter returned {type(p).__name__}, expected SegmentProposal")
    return out


def _apply(builder: AnnotationBuilder, proposals: list[SegmentProposal], strict: bool,
           result: SegmentResult) -> None:
    from .builder import AnnotationError

    for p in proposals:
        try:
            comps = []
            for c in p.components:
                if c.start_ms is not None:
                    comps.append(builder.time_component(
                        c.participant, c.start_ms, c.end_ms, modality=c.modality, media=c.media))
                else:
                    comp = builder.char_component(c.participant, c.char_start, c.char_end, media=c.media)
                    comps.append(comp)
            sid = builder.add_segment(comps, id=p.id, text=p.text)
        except AnnotationError as e:
            if strict:
                raise
            result.rejected.append(SegmentRejection(p, str(e)))
        else:
            result.added.append(sid)


def segment(builder: AnnotationBuilder, segmenter: SegmenterLike, raw: Any = None, *,
            strict: bool = False) -> SegmentResult:
    """Ask ``segmenter`` for segments for ``raw`` and add the valid ones to ``builder``."""
    raw_result = _resolve(segmenter)(_context(builder, raw))
    if inspect.isawaitable(raw_result):
        if inspect.iscoroutine(raw_result):
            raw_result.close()
        raise TypeError("segmenter is asynchronous; use asegment() instead of segment()")
    result = SegmentResult()
    _apply(builder, _check(raw_result), strict, result)
    return result


async def asegment(builder: AnnotationBuilder, segmenter: SegmenterLike, raw: Any = None, *,
                   strict: bool = False) -> SegmentResult:
    """Async version of :func:`segment`; accepts sync or async segmenters."""
    raw_result = _resolve(segmenter)(_context(builder, raw))
    if inspect.isawaitable(raw_result):
        raw_result = await raw_result
    result = SegmentResult()
    _apply(builder, _check(raw_result), strict, result)
    return result


def process(builder: AnnotationBuilder, segmenter: SegmenterLike, annotator: AnnotatorLike | None,
            raw: Any = None, *, strict: bool = False) -> ProcessResult:
    """Segment ``raw`` and then annotate exactly the segments that were added."""
    seg = segment(builder, segmenter, raw, strict=strict)
    ann = (annotate(builder, annotator, seg.added, strict=strict)
           if annotator is not None else AnnotateResult())
    return ProcessResult(seg, ann)


async def aprocess(builder: AnnotationBuilder, segmenter: SegmenterLike,
                   annotator: AnnotatorLike | None, raw: Any = None, *,
                   strict: bool = False) -> ProcessResult:
    seg = await asegment(builder, segmenter, raw, strict=strict)
    ann = (await aannotate(builder, annotator, seg.added, strict=strict)
           if annotator is not None else AnnotateResult())
    return ProcessResult(seg, ann)


# --------------------------------------------------------------------------
# a small reference segmenter
# --------------------------------------------------------------------------


class SentenceSegmenter(SegmenterBase):
    """Splits a :class:`RawTurn` into one segment per sentence (``. ! ?``).

    With ``char_offset`` the segments are character spans in a text medium. With
    ``start_ms``/``end_ms`` the turn's time range is divided in proportion to character
    positions, a rough estimate that a real segmenter with word timings should replace.
    """

    name = "sentence-splitter"
    _SENTENCE = re.compile(r"[^.!?]+[.!?]*")

    def propose(self, ctx: SegmentationContext) -> list[SegmentProposal]:
        turn = ctx.raw
        if not isinstance(turn, RawTurn):
            raise TypeError("SentenceSegmenter expects a RawTurn as raw input")
        by_time = turn.start_ms is not None and turn.end_ms is not None
        if not by_time and turn.char_offset is None:
            raise ValueError("RawTurn needs start_ms/end_ms or char_offset")
        n = max(len(turn.text), 1)
        out = []
        for m in self._SENTENCE.finditer(turn.text):
            piece = m.group()
            lead = len(piece) - len(piece.lstrip())
            text = piece.strip()
            if not text:
                continue
            i, j = m.start() + lead, m.start() + lead + len(text)
            if by_time:
                span = turn.end_ms - turn.start_ms
                s = turn.start_ms + span * i // n
                e = max(turn.start_ms + span * j // n, s + 1)
                out.append(SegmentProposal.speech(turn.participant, s, e, text, media=turn.media))
            else:
                out.append(SegmentProposal.chars(turn.participant, turn.char_offset + i,
                                                 turn.char_offset + j, text, media=turn.media))
        return out


__all__ = [
    "AsyncSegmenter", "AsyncSegmenterBase", "ComponentProposal", "ProcessResult", "RawEvent",
    "RawTurn", "SegmentProposal", "SegmentRejection", "SegmentResult", "SegmentationContext",
    "Segmenter", "SegmenterBase", "SegmenterLike", "SentenceSegmenter", "aprocess", "asegment",
    "process", "segment",
]
