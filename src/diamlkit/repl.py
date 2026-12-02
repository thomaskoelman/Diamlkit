"""Interactive annotation session (used by ``diamlkit annotate``).

A line-based loop around an :class:`~diamlkit.builder.AnnotationBuilder`: type utterances,
and each new segment is annotated either by you (a prompt for acts) or by an injected
annotator. ``read`` and ``write`` are injectable, which also makes the session testable.

Utterances      ``customer: Is the blue one in stock?``        (text transcript mode)
                ``clerk@4200-4900: Yes, we have two.``        (time-aligned media mode)
Act prompt      ``confirm re=da3 cert=uncertain``  (keys: dim re fb to from oth cert cond sent)
Commands        ``:help`` lists them; ``?`` or ``?term`` lists/searches communicative functions.
"""

from __future__ import annotations

import asyncio
import re
import shlex
from collections.abc import Callable
from pathlib import Path

from .annotators import ActProposal, aannotate
from .builder import AnnotationBuilder, AnnotationError, format_act, format_annotation, format_segment
from .io import FormatError, save_annotation
from .model import CharSpan, Media, Provenance
from .segmenters import RawTurn, SegmentProposal, asegment
from .taxonomy import format_taxonomy

_UTTERANCE = re.compile(r"^(?P<p>[^\s:@]+)(?:@(?P<s>\d+)-(?P<e>\d+))?\s*:\s*(?P<t>.+)$")
_ACT_KEYS = {"dim", "re", "fb", "to", "from", "oth", "cert", "cond", "sent"}

HELP = """\
Type an utterance as  <participant>: <text>   (time mode: <participant>@<start>-<end>: <text> in ms)
then enter its dialogue acts at the 'act>' prompt, one per line:
    <function> [dim=..] [re=da1,da2] [fb=fs1] [to=B,C] [from=A] [oth=C] [cert=..] [cond=..] [sent=..]
and an empty line when the segment is done.  '?' lists functions, '?term' searches them.
Commands:
  :show                 print the annotation        :open [participant]  acts awaiting a response
  :check                validate                    :undo                undo the last change
  :act SEG function ... add an act to a segment     :text SEG new text   set a segment's transcript
  :accept ID|all        accept proposed acts        :reject ID           reject an act
  :remove ID            remove an act or segment    :functions [dim]     list functions
  :save                 save now                    :quit                save and leave
"""


class InteractiveSession:
    def __init__(
        self,
        builder: AnnotationBuilder,
        *,
        path: str | Path | None = None,
        media_id: str | None = None,
        annotator=None,
        segmenter=None,
        annotator_name: str | None = None,
        read: Callable[[str], str] = input,
        write: Callable[[str], None] = print,
    ) -> None:
        self.b = builder
        self.path = Path(path) if path else None
        self.annotator = annotator
        self.segmenter = segmenter
        self.annotator_name = annotator_name
        self.read = read
        self.write = write
        self._media = self._pick_media(media_id)
        self.mode = "text" if self._media.kind == "text" else "time"
        self._saved = builder.build()
        self._quit = False

    # ------------------------------------------------------------ setup

    def _pick_media(self, media_id: str | None) -> Media:
        media = self.b.build().conversation.media
        if media_id is not None:
            found = next((m for m in media if m.id == media_id), None)
            if found is None:
                raise AnnotationError(f"unknown media {media_id!r}")
            return found
        if media:
            return media[0]
        stem = self.path.stem if self.path else "transcript"
        self.b.add_media("transcript", f"{stem}.txt", "text")
        return self.b.build().conversation.media[-1]

    def _sidecar(self) -> Path | None:
        if self._media.kind != "text" or not self._media.uri or "://" in self._media.uri:
            return None
        uri = Path(self._media.uri)
        if uri.is_absolute():
            return uri
        if self.path is None:          # an unsaved session never writes files
            return None
        return self.path.parent / uri

    def _offset(self) -> int:
        side = self._sidecar()
        if side is not None and side.exists():
            return len(side.read_text(encoding="utf-8"))
        ends = [c.anchor.end for s in self.b.build().segments for c in s.components
                if isinstance(c.anchor, CharSpan) and c.anchor.media_id == self._media.id]
        return max(ends, default=0)

    def _append_transcript(self, text: str) -> None:
        side = self._sidecar()
        if side is None:
            return
        side.parent.mkdir(parents=True, exist_ok=True)
        with side.open("a", encoding="utf-8") as f:
            f.write(text + "\n")

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            save_annotation(self.b.build(), self.path)
            self._saved = self.b.build()
        except (FormatError, OSError) as e:
            self.write(f"could not save to {self.path}: {e}")

    def _save_if_changed(self) -> None:
        if self.b.build() != self._saved:
            self._save()

    # -------------------------------------------------------------- loop

    def run(self) -> None:
        self.write(f"Annotating conversation {self.b.conversation_id!r} "
                   f"({self.mode} mode, participants: "
                   f"{', '.join(p.id for p in self.b.build().conversation.participants) or 'none'}). "
                   ":help for help.")
        try:
            while not self._quit:
                try:
                    line = self.read("> ")
                except EOFError:
                    break
                self.handle(line)
                self._save_if_changed()
        except KeyboardInterrupt:
            self.write("")
        finally:
            self._save_if_changed()

    def handle(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            if line.startswith(":"):
                self._command(line[1:])
            elif line.startswith("?"):
                self._functions(line[1:].strip())
            else:
                self._utterance(line)
        except AnnotationError as e:
            self.write(f"error: {e}")

    # ---------------------------------------------------------- utterances

    def _utterance(self, line: str) -> None:
        m = _UTTERANCE.match(line)
        if not m:
            self.write("expected '<participant>: <text>' (or ':help')")
            return
        who, text = m["p"], m["t"].strip()
        known = [p.id for p in self.b.build().conversation.participants]
        if who not in known:
            raise AnnotationError(f"unknown participant {who!r} (known: {', '.join(known)})")
        if self.mode == "text":
            if m["s"] is not None:
                raise AnnotationError("this session annotates a text transcript: leave out '@start-end'")
            offset = self._offset()
            raw = RawTurn(who, text, char_offset=offset, media=self._media.id)
        else:
            if m["s"] is None:
                raise AnnotationError("time mode: write '<participant>@<start_ms>-<end_ms>: <text>'")
            raw = RawTurn(who, text, int(m["s"]), int(m["e"]), media=self._media.id)

        segmenter = self.segmenter or self._whole_utterance
        result = asyncio.run(asegment(self.b, segmenter, raw))
        for rej in result.rejected:
            self.write(f"segment rejected: {rej.reason}")
        if not result.added:
            return
        if self.mode == "text":
            self._append_transcript(text)
        ann = self.b.build()
        for sid in result.added:
            self.write(format_segment(ann.segment(sid)))
            if self.annotator is not None:
                self._auto_annotate(sid)
            else:
                self._human_annotate(sid)

    @staticmethod
    def _whole_utterance(ctx) -> list[SegmentProposal]:
        t = ctx.raw
        if t.char_offset is not None:
            return [SegmentProposal.chars(t.participant, t.char_offset, t.char_offset + len(t.text),
                                          t.text, media=t.media)]
        return [SegmentProposal.speech(t.participant, t.start_ms, t.end_ms, t.text, media=t.media)]

    def _auto_annotate(self, sid: str) -> None:
        result = asyncio.run(aannotate(self.b, self.annotator, [sid]))
        ann = self.b.build()
        for aid in result.added:
            self.write(format_act(ann, ann.act(aid)))
        for rej in result.rejected:
            self.write(f"  rejected {rej.proposal.function!r}: {rej.reason}")
        if result.added:
            self.write("  (proposed acts: ':accept all' or ':reject <id>')")

    # ------------------------------------------------------ human annotation

    def _human_annotate(self, sid: str) -> None:
        speaker = self.b.build().segment(sid).components[0].participant_id
        waiting = self.b.open_acts(addressee=speaker)
        if waiting:
            self.write("  awaiting your response: " + "; ".join(
                f"{o.act.id} {o.act.function} (-> {', '.join(o.expected[:3])})" for o in waiting))
        while True:
            line = self.read("  act> ").strip()
            if not line:
                return
            if line.startswith(":"):
                self.handle(line)
            elif line.startswith("?"):
                self._functions(line[1:].strip())
            else:
                try:
                    self._add_act(sid, shlex.split(line))
                except (AnnotationError, ValueError) as e:
                    self.write(f"  error: {e}")

    def _add_act(self, sid: str, tokens: list[str]) -> None:
        if not tokens:
            raise AnnotationError("expected a function name")
        if sid not in {s.id for s in self.b.build().segments}:
            raise AnnotationError(f"unknown segment {sid!r}")
        function, kv = tokens[0], {}
        for tok in tokens[1:]:
            key, sep, val = tok.partition("=")
            if not sep or key not in _ACT_KEYS:
                raise AnnotationError(f"bad option {tok!r} (use key=value with keys: {', '.join(sorted(_ACT_KEYS))})")
            kv[key] = val
        lst = lambda k: [x for x in kv[k].split(",") if x] if k in kv else None  # noqa: E731
        ann = self.b.build()
        sender = kv.get("from") or ann.segment(sid).components[0].participant_id
        responds = lst("re")
        fn = self.b.taxonomy.functions.get(function)
        if responds is None and fn is not None and fn.responsive_to:
            candidates = [o for o in self.b.open_acts(addressee=sender)
                          if self.b.taxonomy.is_a(o.act.function, fn.responsive_to)]
            if len(candidates) == 1:
                responds = [candidates[0].act.id]
                self.write(f"  (linked to {responds[0]}; override with re=...)")
            elif len(candidates) > 1:
                self.write("  (several candidates to respond to: "
                           + ", ".join(o.act.id for o in candidates) + "; use re=...)")
        aid = self.b.act(
            sid, function, sender=kv.get("from"), addressees=lst("to"), dimension=kv.get("dim"),
            others=lst("oth") or (), responds_to=responds or (), feedback_on=lst("fb") or (),
            certainty=kv.get("cert"), conditionality=kv.get("cond"), sentiment=kv.get("sent"),
            provenance=Provenance("human", self.annotator_name, None, "accepted"))
        ann = self.b.build()
        self.write(format_act(ann, ann.act(aid)))

    # ------------------------------------------------------------- commands

    def _command(self, text: str) -> None:
        parts = text.split(None, 1)
        name, rest = (parts[0].lower(), parts[1].strip() if len(parts) > 1 else "") if parts else ("", "")
        if name in ("q", "quit", "exit"):
            self._quit = True
        elif name in ("h", "help"):
            self.write(HELP)
        elif name == "show":
            self.write(format_annotation(self.b.build()))
        elif name == "check":
            issues = self.b.check(for_export=True)
            self.write("\n".join(str(i) for i in issues) if issues else "no issues")
        elif name == "undo":
            self.b.undo()
            self.write("undone")
        elif name == "open":
            self._open(rest or None)
        elif name == "accept":
            self._set_status(rest, "accepted")
        elif name == "reject":
            self._set_status(rest, "rejected")
        elif name == "remove":
            self._remove(rest)
        elif name == "act":
            seg, _, tail = rest.partition(" ")
            if not seg or not tail.strip():
                raise AnnotationError("usage: :act <segment> <function> [key=value ...]")
            self._add_act(seg, shlex.split(tail))
        elif name == "text":
            seg, _, tail = rest.partition(" ")
            if not seg:
                raise AnnotationError("usage: :text <segment> <new text>")
            self.b.set_text(seg, tail.strip() or None)
        elif name in ("f", "functions"):
            self._functions(rest)
        elif name == "save":
            self._save()
            if self.path:
                self.write(f"saved to {self.path}")
        else:
            self.write(f"unknown command ':{name}' (:help)")

    def _open(self, participant: str | None) -> None:
        found = self.b.open_acts(addressee=participant)
        if not found:
            self.write("nothing is awaiting a response")
        for o in found:
            self.write(f"{o.act.id}  {o.act.sender_id} -> {', '.join(o.act.addressee_ids)}  "
                       f"{o.act.function}  (fitting: {', '.join(o.expected)})")

    def _set_status(self, target: str, status: str) -> None:
        if not target:
            raise AnnotationError(f"usage: :{'accept' if status == 'accepted' else 'reject'} <act id>"
                                  + (" | all" if status == "accepted" else ""))
        if target == "all" and status == "accepted":
            ids = [a.id for a in self.b.build().dialogue_acts
                   if a.provenance and a.provenance.status == "proposed"]
        else:
            ids = [target]
        for aid in ids:
            self.b.set_status(aid, status)
        self.write(f"{status}: {', '.join(ids) if ids else 'nothing to do'}")

    def _remove(self, target: str) -> None:
        ann = self.b.build()
        if any(a.id == target for a in ann.dialogue_acts):
            self.b.remove_act(target)
        elif any(s.id == target for s in ann.segments):
            self.b.remove_segment(target, cascade=True)
        else:
            raise AnnotationError(f"unknown act or segment {target!r}")
        self.write(f"removed {target}")

    def _functions(self, arg: str) -> None:
        tax = self.b.taxonomy
        if arg in tax.dimensions:
            self.write(format_taxonomy(tax, dimension=arg))
        else:
            self.write(format_taxonomy(tax, search=arg or None))


__all__ = ["HELP", "InteractiveSession"]
_ = ActProposal  # re-exported for plug-in authors importing from here
