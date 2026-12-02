"""Incremental construction of annotations.

``AnnotationBuilder`` is a mutable session: start from an empty conversation and
add participants, segments and dialogue acts as the conversation goes. Every
step is checked immediately (unknown ids, taxonomy violations, wrong antecedent
functions raise :class:`AnnotationError` and change nothing), ids are generated
for you, and steps can be undone. ``build()`` returns an immutable
:class:`~diamlkit.model.Annotation`.

    b = AnnotationBuilder("c1", ["A", "B"])
    b.add_media("m1", "talk.mp4", "video")
    s1 = b.segment("A", 0, 900)
    q = b.act(s1, "propositionalQuestion")
    s2 = b.segment("B", 1000, 1400)
    b.act(s2, "confirm", responds_to=q)
    print(b)
"""

from __future__ import annotations

import difflib
import json
from collections.abc import Iterable, Sequence
from pathlib import Path

from .model import (
    Annotation, CharSpan, Component, Conversation, DialogueAct, FeedbackDependence,
    FunctionalDependence, FunctionalSegment, Media, Modality, Participant, Provenance,
    Qualifiers, RhetoricalLink, TimeSpan,
)
from .taxonomy import DEFAULT_EDITION, Taxonomy
from .validate import Issue, validate

_CERTAINTY = ("certain", "uncertain")
_CONDITIONALITY = ("conditional", "unconditional")
_MEDIA_KINDS = ("audio", "video", "text")


class AnnotationError(ValueError):
    """A builder operation was rejected; the builder is left unchanged."""


def _as_tuple(value: str | Iterable[str] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(value)


class AnnotationBuilder:
    def __init__(
        self,
        conversation_id: str = "conversation",
        participants: Iterable[str | Participant] = (),
        *,
        media: Iterable[Media] = (),
        language: str | None = None,
        taxonomy: Taxonomy | None = None,
    ) -> None:
        self.conversation_id = conversation_id
        self.language = language
        self.taxonomy = taxonomy or Taxonomy.load(DEFAULT_EDITION)
        self._participants: list[Participant] = []
        self._media: list[Media] = []
        self._segments: list[FunctionalSegment] = []
        self._acts: list[DialogueAct] = []
        self._fdeps: dict[str, list[str]] = {}
        self._fbdeps: dict[str, list[str]] = {}
        self._links: list[RhetoricalLink] = []
        self._undo: list[tuple] = []
        for p in participants:
            self.add_participant(*((p,) if isinstance(p, str) else (p.id, p.name, p.role)))
        for m in media:
            self.add_media(m.id, m.uri, m.kind)
        self._undo.clear()

    @classmethod
    def from_annotation(cls, ann: Annotation, taxonomy: Taxonomy | None = None) -> AnnotationBuilder:
        """Continue working on an existing annotation."""
        b = cls(ann.conversation.id, language=ann.conversation.language,
                taxonomy=taxonomy or Taxonomy.load(ann.taxonomy))
        b._participants = list(ann.conversation.participants)
        b._media = list(ann.conversation.media)
        b._segments = list(ann.segments)
        b._acts = list(ann.dialogue_acts)
        for d in ann.functional_dependences:
            b._fdeps.setdefault(d.dact_id, []).extend(d.antecedent_ids)
        for d in ann.feedback_dependences:
            b._fbdeps.setdefault(d.dact_id, []).extend(d.segment_ids)
        b._links = list(ann.rhetorical_links)
        return b

    # ------------------------------------------------------------------ ids

    def _used_ids(self) -> set[str]:
        return ({p.id for p in self._participants} | {m.id for m in self._media}
                | {s.id for s in self._segments} | {a.id for a in self._acts})

    def _new_id(self, prefix: str, given: str | None) -> str:
        used = self._used_ids()
        if given is not None:
            if not given or any(ch.isspace() for ch in given):
                raise AnnotationError(f"invalid id {given!r}")
            if given in used:
                raise AnnotationError(f"id {given!r} is already in use")
            return given
        n = 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    # -------------------------------------------------------------- undo

    def _snapshot(self) -> None:
        self._undo.append((
            list(self._participants), list(self._media), list(self._segments),
            list(self._acts), {k: list(v) for k, v in self._fdeps.items()},
            {k: list(v) for k, v in self._fbdeps.items()}, list(self._links)))

    def undo(self) -> None:
        """Revert the last successful change."""
        if not self._undo:
            raise AnnotationError("nothing to undo")
        (self._participants, self._media, self._segments, self._acts,
         self._fdeps, self._fbdeps, self._links) = self._undo.pop()

    # ----------------------------------------------- conversation (setup)

    def add_participant(self, id: str, name: str | None = None, role: str | None = None) -> str:
        pid = self._new_id("p", id)
        self._snapshot()
        self._participants.append(Participant(pid, name, role))
        return pid

    def add_media(self, id: str, uri: str, kind: str = "video") -> str:
        if kind not in _MEDIA_KINDS:
            raise AnnotationError(f"media kind must be one of {_MEDIA_KINDS}, got {kind!r}")
        mid = self._new_id("m", id)
        self._snapshot()
        self._media.append(Media(mid, uri, kind))  # type: ignore[arg-type]
        return mid

    def _check_participant(self, pid: str) -> str:
        if pid not in {p.id for p in self._participants}:
            known = ", ".join(p.id for p in self._participants) or "none yet"
            raise AnnotationError(f"unknown participant {pid!r} (known: {known}); "
                                  "add it with add_participant()")
        return pid

    def _media_id(self, media: str | None) -> str:
        ids = [m.id for m in self._media]
        if media is None:
            if len(ids) == 1:
                return ids[0]
            raise AnnotationError(
                "no media given and the conversation has "
                + ("none; add one with add_media()" if not ids else f"several ({', '.join(ids)})"))
        if media not in ids:
            raise AnnotationError(f"unknown media {media!r}")
        return media

    # ------------------------------------------------------------ segments

    def time_component(self, participant: str, start_ms: int, end_ms: int, *,
                       modality: Modality | str = Modality.SPEECH,
                       media: str | None = None) -> Component:
        if start_ms < 0 or start_ms >= end_ms:
            raise AnnotationError(f"invalid time span [{start_ms}, {end_ms})")
        return Component(TimeSpan(self._media_id(media), start_ms, end_ms), modality,
                         self._check_participant(participant))

    def char_component(self, participant: str, start: int, end: int, *,
                       media: str | None = None) -> Component:
        if start < 0 or start >= end:
            raise AnnotationError(f"invalid character span [{start}, {end})")
        return Component(CharSpan(self._media_id(media), start, end), Modality.TEXT,
                         self._check_participant(participant))

    def add_segment(self, components: Sequence[Component], *, id: str | None = None,
                    text: str | None = None) -> str:
        """Add a (possibly discontinuous, multimodal) segment made of ``components``.

        ``text`` is an optional transcript of the segment's verbal content.
        """
        if not components:
            raise AnnotationError("a segment needs at least one component")
        sid = self._new_id("fs", id)
        self._snapshot()
        self._segments.append(FunctionalSegment(sid, tuple(components), text))
        return sid

    def segment(self, participant: str, start_ms: int, end_ms: int, *,
                modality: Modality | str = Modality.SPEECH, media: str | None = None,
                id: str | None = None, text: str | None = None) -> str:
        """Add a single-component time-aligned segment (the common case)."""
        comp = self.time_component(participant, start_ms, end_ms, modality=modality, media=media)
        return self.add_segment([comp], id=id, text=text)

    def text_segment(self, participant: str, start: int, end: int, *,
                     media: str | None = None, id: str | None = None,
                     text: str | None = None) -> str:
        """Add a segment over a character range of a text source."""
        return self.add_segment([self.char_component(participant, start, end, media=media)],
                                id=id, text=text)

    def set_text(self, segment: str, text: str | None) -> None:
        """Set (or clear, with ``None``) the transcript text of an existing segment."""
        if segment not in {s.id for s in self._segments}:
            raise AnnotationError(f"unknown segment {segment!r}")
        self._snapshot()
        self._segments = [FunctionalSegment(s.id, s.components, text) if s.id == segment else s
                          for s in self._segments]

    # ---------------------------------------------------------------- acts

    def _function(self, name: str):
        fn = self.taxonomy.functions.get(name)
        if fn is None:
            hint = difflib.get_close_matches(name, self.taxonomy.functions, n=3, cutoff=0.5)
            raise AnnotationError(f"unknown communicative function {name!r}"
                                  + (f"; did you mean {', '.join(hint)}?" if hint else ""))
        return fn

    def _segment_ids(self, ids: Iterable[str]) -> tuple[str, ...]:
        known = {s.id for s in self._segments}
        out = _as_tuple(ids)
        for sid in out:
            if sid not in known:
                raise AnnotationError(f"unknown segment {sid!r}")
        return out

    def _check_antecedents(self, function: str, dact_id: str, antecedents: tuple[str, ...]) -> None:
        acts = {a.id: a for a in self._acts}
        needs = self.taxonomy.functions[function].responsive_to
        for aid in antecedents:
            if aid not in acts:
                raise AnnotationError(f"unknown act {aid!r}")
            if aid == dact_id:
                raise AnnotationError("an act cannot respond to itself")
            if needs and not self.taxonomy.is_a(acts[aid].function, needs):
                raise AnnotationError(
                    f"{function!r} responds to a {needs!r}, but {aid!r} is a "
                    f"{acts[aid].function!r}")

    def act(
        self,
        segment: str | Iterable[str],
        function: str,
        *,
        sender: str | None = None,
        addressees: str | Iterable[str] | None = None,
        dimension: str | None = None,
        others: str | Iterable[str] = (),
        responds_to: str | Iterable[str] = (),
        feedback_on: str | Iterable[str] = (),
        certainty: str | None = None,
        conditionality: str | None = None,
        sentiment: str | None = None,
        provenance: Provenance | None = None,
        id: str | None = None,
    ) -> str:
        """Add a dialogue act and return its id.

        Defaults: ``sender`` is the single participant producing the segment(s);
        ``addressees`` are all other participants; ``dimension`` is the function's
        own dimension, or ``"task"`` for general-purpose functions.
        """
        seg_ids = self._segment_ids(_as_tuple(segment))
        if not seg_ids:
            raise AnnotationError("an act needs at least one segment")
        fn = self._function(function)

        by_id = {s.id: s for s in self._segments}
        producers = {c.participant_id for sid in seg_ids for c in by_id[sid].components}
        if sender is None:
            if len(producers) != 1:
                raise AnnotationError(
                    "cannot infer sender (segments are produced by "
                    f"{', '.join(sorted(producers))}); pass sender=")
            sender = next(iter(producers))
        self._check_participant(sender)
        if addressees is None:
            addr = tuple(p.id for p in self._participants if p.id != sender)
        else:
            addr = _as_tuple(addressees)
        for p in (*addr, *_as_tuple(others)):
            self._check_participant(p)
        if not addr:
            raise AnnotationError("an act needs at least one addressee")
        if sender in addr:
            raise AnnotationError("the sender cannot also be an addressee")

        dim = dimension or fn.dimension or "task"
        if dim not in self.taxonomy.dimensions:
            raise AnnotationError(f"unknown dimension {dim!r}")
        if not self.taxonomy.allowed(function, dim):
            raise AnnotationError(
                f"function {function!r} is not allowed in dimension {dim!r}"
                + (f" (it belongs to {fn.dimension!r})" if fn.dimension else ""))
        if certainty is not None and certainty not in _CERTAINTY:
            raise AnnotationError(f"certainty must be one of {_CERTAINTY}")
        if conditionality is not None and conditionality not in _CONDITIONALITY:
            raise AnnotationError(f"conditionality must be one of {_CONDITIONALITY}")

        aid = self._new_id("da", id)
        resp = _as_tuple(responds_to)
        self._check_antecedents(function, aid, resp)
        fb = self._segment_ids(_as_tuple(feedback_on))

        self._snapshot()
        self._acts.append(DialogueAct(
            aid, seg_ids, sender, addr, dim, function, tuple(_as_tuple(others)),
            Qualifiers(certainty, conditionality, sentiment), provenance))  # type: ignore[arg-type]
        if resp:
            self._fdeps.setdefault(aid, []).extend(resp)
        if fb:
            self._fbdeps.setdefault(aid, []).extend(fb)
        return aid

    def link(self, act: str, *, responds_to: str | Iterable[str] = (),
             feedback_on: str | Iterable[str] = ()) -> None:
        """Add functional/feedback dependences to an existing act."""
        found = [a for a in self._acts if a.id == act]
        if not found:
            raise AnnotationError(f"unknown act {act!r}")
        resp = _as_tuple(responds_to)
        self._check_antecedents(found[0].function, act, resp)
        fb = self._segment_ids(_as_tuple(feedback_on))
        self._snapshot()
        if resp:
            self._fdeps.setdefault(act, []).extend(x for x in resp if x not in self._fdeps.get(act, []))
        if fb:
            self._fbdeps.setdefault(act, []).extend(x for x in fb if x not in self._fbdeps.get(act, []))

    def rhetorical(self, relation: str, antecedent: str, relatum: str) -> None:
        ids = {a.id for a in self._acts}
        for a in (antecedent, relatum):
            if a not in ids:
                raise AnnotationError(f"unknown act {a!r}")
        self._snapshot()
        self._links.append(RhetoricalLink(relation, antecedent, relatum))

    # -------------------------------------------------------------- removal

    def remove_act(self, act: str) -> None:
        """Remove an act together with the relations that mention it."""
        if act not in {a.id for a in self._acts}:
            raise AnnotationError(f"unknown act {act!r}")
        self._snapshot()
        self._remove_act(act)

    def _remove_act(self, act: str) -> None:
        self._acts = [a for a in self._acts if a.id != act]
        self._fdeps.pop(act, None)
        self._fbdeps.pop(act, None)
        for k in list(self._fdeps):
            self._fdeps[k] = [x for x in self._fdeps[k] if x != act]
            if not self._fdeps[k]:
                del self._fdeps[k]
        self._links = [r for r in self._links if act not in (r.antecedent_id, r.relatum_id)]

    def remove_segment(self, segment: str, *, cascade: bool = False) -> None:
        """Remove a segment. Fails if acts use it, unless ``cascade=True``.

        With ``cascade``, acts that only target this segment are removed; acts
        with several segments just lose this one.
        """
        if segment not in {s.id for s in self._segments}:
            raise AnnotationError(f"unknown segment {segment!r}")
        users = [a for a in self._acts if segment in a.segment_ids]
        if users and not cascade:
            raise AnnotationError(
                f"segment {segment!r} is used by {', '.join(a.id for a in users)}; "
                "remove them first or pass cascade=True")
        self._snapshot()
        for a in users:
            rest = tuple(s for s in a.segment_ids if s != segment)
            if rest:
                self._acts = [DialogueAct(**{**a.__dict__, "segment_ids": rest}) if x.id == a.id else x
                              for x in self._acts]
            else:
                self._remove_act(a.id)
        self._segments = [s for s in self._segments if s.id != segment]
        for k in list(self._fbdeps):
            self._fbdeps[k] = [x for x in self._fbdeps[k] if x != segment]
            if not self._fbdeps[k]:
                del self._fbdeps[k]

    # -------------------------------------------------------------- output

    def build(self) -> Annotation:
        """Return the current state as an immutable annotation."""
        return Annotation(
            Conversation(self.conversation_id, tuple(self._participants), tuple(self._media),
                         self.language),
            tuple(self._segments), tuple(self._acts),
            tuple(FunctionalDependence(k, tuple(v)) for k, v in self._fdeps.items()),
            tuple(FeedbackDependence(k, tuple(v)) for k, v in self._fbdeps.items()),
            tuple(self._links),
            self.taxonomy.edition,
        )

    def check(self, *, for_export: bool = False) -> list[Issue]:
        """Validate the current state (includes warnings such as missing dependences)."""
        return validate(self.build(), self.taxonomy, for_export=for_export)

    def set_status(self, act: str, status: str) -> None:
        """Accept or reject an act (provenance status ``accepted``/``proposed``/``rejected``).

        Acts without provenance are treated as human-made when their status is set.
        """
        if status not in ("accepted", "proposed", "rejected"):
            raise AnnotationError(f"invalid status {status!r}")
        found = next((a for a in self._acts if a.id == act), None)
        if found is None:
            raise AnnotationError(f"unknown act {act!r}")
        prov = found.provenance or Provenance("human")
        self._snapshot()
        self._acts = [DialogueAct(**{**a.__dict__, "provenance": Provenance(
            prov.source, prov.annotator, prov.confidence, status)}) if a.id == act else a
            for a in self._acts]

    def annotate(self, annotator, segments=None, *, strict: bool = False):
        """Run an injected annotator over segments; see :func:`diamlkit.annotate`."""
        from .annotators import annotate
        return annotate(self, annotator, segments, strict=strict)

    # Query shortcuts (see diamlkit.query / diamlkit.tabular), on the current state.

    def find_acts(self, **criteria) -> list[DialogueAct]:
        from . import query
        return query.find_acts(self.build(), taxonomy=self.taxonomy, **criteria)

    def open_acts(self, addressee: str | None = None):
        """Acts still awaiting a response (what could be annotated next)."""
        from . import query
        return query.open_acts(self.build(), self.taxonomy, addressee=addressee)

    def to_records(self, **kwargs) -> list[dict]:
        from .tabular import to_records
        return to_records(self.build(), **kwargs)

    def save(self, path: str | Path) -> None:
        from .io import save_annotation
        save_annotation(self.build(), path)

    def __str__(self) -> str:
        return format_annotation(self.build())

    def __repr__(self) -> str:
        return (f"AnnotationBuilder({self.conversation_id!r}: {len(self._segments)} segments, "
                f"{len(self._acts)} acts)")


def format_act(ann: Annotation, act: DialogueAct) -> str:
    """One act as a single indented line (as used inside :func:`format_annotation`)."""
    fdeps = [i for d in ann.functional_dependences if d.dact_id == act.id for i in d.antecedent_ids]
    fbdeps = [i for d in ann.feedback_dependences if d.dact_id == act.id for i in d.segment_ids]
    line = (f"  {act.id}  {act.sender_id} -> {', '.join(act.addressee_ids)}  "
            f"{act.dimension}/{act.function}")
    quals = [v for v in (act.qualifiers.certainty, act.qualifiers.conditionality,
                         act.qualifiers.sentiment) if v]
    if quals:
        line += " [" + ", ".join(quals) + "]"
    if len(act.segment_ids) > 1:
        line += " (segments " + ", ".join(act.segment_ids) + ")"
    if fdeps:
        line += "  responds to " + ", ".join(fdeps)
    if fbdeps:
        line += "  feedback on " + ", ".join(fbdeps)
    if act.provenance and act.provenance.status != "accepted":
        line += f"  <{act.provenance.status}>"
    return line


def format_segment(seg) -> str:
    """One segment as a single line: id, components, transcript."""
    parts = []
    for c in seg.components:
        mod = c.modality.value if isinstance(c.modality, Modality) else c.modality
        if isinstance(c.anchor, TimeSpan):
            where = f"{c.anchor.start_ms}-{c.anchor.end_ms}ms"
        else:
            where = f"chars {c.anchor.start}-{c.anchor.end}"
        parts.append(f"{c.participant_id} {mod} {where}")
    head = f"{seg.id}  " + " + ".join(parts)
    if seg.text:
        head += "  " + json.dumps(seg.text, ensure_ascii=False)
    return head


def format_annotation(ann: Annotation) -> str:
    """A compact human-readable listing of an annotation."""
    conv = ann.conversation
    lines = [f"Conversation {conv.id}" + (f" ({conv.language})" if conv.language else "")
             + " - participants: " + (", ".join(p.id for p in conv.participants) or "none")]
    for seg in ann.segments:
        lines.append(format_segment(seg))
        lines.extend(format_act(ann, a) for a in ann.dialogue_acts
                     if a.segment_ids and a.segment_ids[0] == seg.id)
    for r in ann.rhetorical_links:
        lines.append(f"{r.relatum_id} --{r.relation}--> {r.antecedent_id}")
    return "\n".join(lines)
