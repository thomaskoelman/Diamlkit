"""Data model for ISO 24617-2 (DiAML) annotations.

All classes are frozen dataclasses. Objects reference each other by string id,
never by object reference, so serialization stays trivial and there are no cycles.
See ``docs/design.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from functools import cached_property
from typing import Literal

# --------------------------------------------------------------------------
# Primary data
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Participant:
    id: str
    name: str | None = None
    role: str | None = None


@dataclass(frozen=True)
class Media:
    id: str
    uri: str
    kind: Literal["audio", "video", "text"]


class Modality(str, Enum):
    """Common modalities. Custom modalities may be given as plain strings."""

    SPEECH = "speech"
    GESTURE = "gesture"
    GAZE = "gaze"
    FACE = "face"
    POSTURE = "posture"
    TEXT = "text"
    OTHER = "other"


@dataclass(frozen=True)
class TimeSpan:
    """A time interval in a media file, in integer milliseconds."""

    media_id: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class CharSpan:
    """A character interval in a text source."""

    media_id: str
    start: int
    end: int


Anchor = TimeSpan | CharSpan


@dataclass(frozen=True)
class Component:
    """One contiguous piece of communicative behaviour by one participant."""

    anchor: Anchor
    modality: Modality | str
    participant_id: str


@dataclass(frozen=True)
class FunctionalSegment:
    """ISO 24617-2 functional segment (markable); may be discontinuous/multimodal.

    ``text`` is the optional transcript of the segment's verbal/textual content
    (annotations are stand-off, so it is a convenience copy, not the primary data).
    """

    id: str
    components: tuple[Component, ...]
    text: str | None = None


@dataclass(frozen=True)
class Conversation:
    id: str
    participants: tuple[Participant, ...]
    media: tuple[Media, ...] = ()
    language: str | None = None


# --------------------------------------------------------------------------
# Annotation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Qualifiers:
    certainty: Literal["certain", "uncertain"] | None = None
    conditionality: Literal["conditional", "unconditional"] | None = None
    sentiment: str | None = None


@dataclass(frozen=True)
class Provenance:
    source: Literal["human", "model", "rule", "import"]
    annotator: str | None = None
    confidence: float | None = None
    status: Literal["proposed", "accepted", "rejected"] = "accepted"


@dataclass(frozen=True)
class DialogueAct:
    id: str
    segment_ids: tuple[str, ...]
    sender_id: str
    addressee_ids: tuple[str, ...]
    dimension: str
    function: str
    other_participant_ids: tuple[str, ...] = ()
    qualifiers: Qualifiers = Qualifiers()
    provenance: Provenance | None = None


@dataclass(frozen=True)
class FunctionalDependence:
    """The act depends functionally on antecedent acts (e.g. answer -> question)."""

    dact_id: str
    antecedent_ids: tuple[str, ...]


@dataclass(frozen=True)
class FeedbackDependence:
    """The feedback act is about the given earlier segments."""

    dact_id: str
    segment_ids: tuple[str, ...]


@dataclass(frozen=True)
class RhetoricalLink:
    relation: str
    antecedent_id: str
    relatum_id: str


@dataclass(frozen=True)
class Annotation:
    """A complete annotation document over one conversation."""

    conversation: Conversation
    segments: tuple[FunctionalSegment, ...] = ()
    dialogue_acts: tuple[DialogueAct, ...] = ()
    functional_dependences: tuple[FunctionalDependence, ...] = ()
    feedback_dependences: tuple[FeedbackDependence, ...] = ()
    rhetorical_links: tuple[RhetoricalLink, ...] = ()
    taxonomy: str = "iso24617-2:2012"

    # Lookup helpers. Built lazily from the (immutable) tuples; the first id wins
    # if ids are duplicated (``validate`` is responsible for reporting that).

    @cached_property
    def _participants_by_id(self) -> dict[str, Participant]:
        return _index(self.conversation.participants)

    @cached_property
    def _segments_by_id(self) -> dict[str, FunctionalSegment]:
        return _index(self.segments)

    @cached_property
    def _acts_by_id(self) -> dict[str, DialogueAct]:
        return _index(self.dialogue_acts)

    def participant(self, id: str) -> Participant:
        return self._participants_by_id[id]

    def segment(self, id: str) -> FunctionalSegment:
        return self._segments_by_id[id]

    def act(self, id: str) -> DialogueAct:
        return self._acts_by_id[id]

    def acts_in_segment(self, segment_id: str) -> tuple[DialogueAct, ...]:
        return tuple(a for a in self.dialogue_acts if segment_id in a.segment_ids)

    def acts_by_sender(self, participant_id: str) -> tuple[DialogueAct, ...]:
        return tuple(a for a in self.dialogue_acts if a.sender_id == participant_id)


def _index(items) -> dict:
    out: dict = {}
    for item in items:
        out.setdefault(item.id, item)
    return out
