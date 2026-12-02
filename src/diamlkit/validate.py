"""Semantic validation of annotations (see ``docs/design.md`` section 5).

``validate`` never raises on bad annotations; it returns a list of ``Issue``s and
the caller decides what to do with them.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from .model import Annotation, CharSpan, TimeSpan
from .taxonomy import Taxonomy

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Issue:
    severity: Severity
    code: str
    message: str
    object_id: str | None = None

    def __str__(self) -> str:
        where = f" [{self.object_id}]" if self.object_id else ""
        return f"{self.severity.upper()} {self.code}{where}: {self.message}"


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)


def validate(
    annotation: Annotation,
    taxonomy: Taxonomy | None = None,
    *,
    for_export: bool = False,
) -> list[Issue]:
    """Validate ``annotation`` and return all issues found.

    ``taxonomy`` defaults to the packaged edition named by ``annotation.taxonomy``.
    With ``for_export=True``, acts whose provenance status is ``proposed`` are
    reported as warnings (they should be reviewed before export).
    """
    if taxonomy is None:
        taxonomy = Taxonomy.load(annotation.taxonomy)
    v = _Validator(annotation, taxonomy, for_export)
    v.run()
    return v.issues


class _Validator:
    def __init__(self, ann: Annotation, tax: Taxonomy, for_export: bool) -> None:
        self.ann = ann
        self.tax = tax
        self.for_export = for_export
        self.issues: list[Issue] = []
        self.participants = {p.id for p in ann.conversation.participants}
        self.media = {m.id: m for m in ann.conversation.media}
        self.segments = {s.id for s in ann.segments}
        self.acts = {a.id: a for a in ann.dialogue_acts}

    def err(self, code: str, message: str, object_id: str | None = None) -> None:
        self.issues.append(Issue("error", code, message, object_id))

    def warn(self, code: str, message: str, object_id: str | None = None) -> None:
        self.issues.append(Issue("warning", code, message, object_id))

    def run(self) -> None:
        if self.ann.taxonomy != self.tax.edition:
            self.warn(
                "EDITION_MISMATCH",
                f"annotation declares taxonomy {self.ann.taxonomy!r} but validated "
                f"against {self.tax.edition!r}",
            )
        self.check_unique_ids()
        self.check_segments()
        self.check_acts()
        self.check_relations()

    # -- 1. referential integrity, ids -----------------------------------

    def check_unique_ids(self) -> None:
        ids = [p.id for p in self.ann.conversation.participants]
        ids += [m.id for m in self.ann.conversation.media]
        ids += [s.id for s in self.ann.segments]
        ids += [a.id for a in self.ann.dialogue_acts]
        for id_, n in Counter(ids).items():
            if n > 1:
                self.err("DUPLICATE_ID", f"id used {n} times", id_)

    def check_ref(self, kind: str, ref: str, known, owner: str, code: str) -> None:
        if ref not in known:
            self.err(code, f"unknown {kind} {ref!r}", owner)

    # -- 5. anchors (and component participants) -------------------------

    def check_segments(self) -> None:
        for seg in self.ann.segments:
            if not seg.components:
                self.err("EMPTY_SEGMENT", "segment has no components", seg.id)
            for comp in seg.components:
                self.check_ref("participant", comp.participant_id, self.participants,
                               seg.id, "UNKNOWN_PARTICIPANT")
                self.check_anchor(seg.id, comp.anchor)

    def check_anchor(self, owner: str, anchor) -> None:
        media = self.media.get(anchor.media_id)
        if media is None:
            self.err("UNKNOWN_MEDIA", f"unknown media {anchor.media_id!r}", owner)
        if isinstance(anchor, TimeSpan):
            start, end = anchor.start_ms, anchor.end_ms
            if media is not None and media.kind == "text":
                self.err("ANCHOR_KIND_MISMATCH", "time span on a text medium", owner)
        elif isinstance(anchor, CharSpan):
            start, end = anchor.start, anchor.end
            if media is not None and media.kind != "text":
                self.err("ANCHOR_KIND_MISMATCH", "character span on a non-text medium", owner)
        else:  # pragma: no cover - defensive
            self.err("UNKNOWN_ANCHOR", f"unsupported anchor type {type(anchor).__name__}", owner)
            return
        if start < 0 or start >= end:
            self.err("BAD_SPAN", f"invalid span [{start}, {end})", owner)

    # -- 1, 2, 4. dialogue acts ------------------------------------------

    def check_acts(self) -> None:
        tax = self.tax
        segs_by_id = {s.id: s for s in self.ann.segments}
        for act in self.ann.dialogue_acts:
            if not act.segment_ids:
                self.err("NO_SEGMENT", "act has no functional segment", act.id)
            for sid in act.segment_ids:
                self.check_ref("segment", sid, self.segments, act.id, "UNKNOWN_SEGMENT")
            self.check_ref("sender", act.sender_id, self.participants, act.id, "UNKNOWN_PARTICIPANT")
            for pid in (*act.addressee_ids, *act.other_participant_ids):
                self.check_ref("participant", pid, self.participants, act.id, "UNKNOWN_PARTICIPANT")

            if act.sender_id in act.addressee_ids:
                self.err("SENDER_IS_ADDRESSEE", "sender is also listed as addressee", act.id)

            producers = {
                c.participant_id
                for sid in act.segment_ids if sid in segs_by_id
                for c in segs_by_id[sid].components
            }
            if producers and act.sender_id not in producers:
                self.warn("SENDER_NOT_IN_SEGMENT",
                          "sender produced none of the components of the act's segments", act.id)

            # taxonomy
            dim_ok = act.dimension in tax.dimensions
            fn_ok = act.function in tax.functions
            if not dim_ok:
                self.err("UNKNOWN_DIMENSION", f"unknown dimension {act.dimension!r}", act.id)
            if not fn_ok:
                self.err("UNKNOWN_FUNCTION", f"unknown function {act.function!r}", act.id)
            if dim_ok and fn_ok and not tax.allowed(act.function, act.dimension):
                self.err("FUNCTION_NOT_ALLOWED",
                         f"function {act.function!r} is not allowed in dimension {act.dimension!r}",
                         act.id)

            if (self.for_export and act.provenance is not None
                    and act.provenance.status == "proposed"):
                self.warn("PROPOSED_ACT", "act is still only proposed", act.id)

    # -- 1, 3. relations ---------------------------------------------------

    def check_relations(self) -> None:
        tax = self.tax
        fdeps: dict[str, list[str]] = {}
        for dep in self.ann.functional_dependences:
            self.check_ref("act", dep.dact_id, self.acts, dep.dact_id, "UNKNOWN_ACT")
            for aid in dep.antecedent_ids:
                self.check_ref("antecedent act", aid, self.acts, dep.dact_id, "UNKNOWN_ACT")
                if aid == dep.dact_id:
                    self.err("SELF_DEPENDENCE", "act depends on itself", dep.dact_id)
            fdeps.setdefault(dep.dact_id, []).extend(dep.antecedent_ids)

        fbdeps: dict[str, list[str]] = {}
        for dep in self.ann.feedback_dependences:
            self.check_ref("act", dep.dact_id, self.acts, dep.dact_id, "UNKNOWN_ACT")
            for sid in dep.segment_ids:
                self.check_ref("segment", sid, self.segments, dep.dact_id, "UNKNOWN_SEGMENT")
            fbdeps.setdefault(dep.dact_id, []).extend(dep.segment_ids)

        for link in self.ann.rhetorical_links:
            for aid in (link.antecedent_id, link.relatum_id):
                self.check_ref("act", aid, self.acts, link.relation, "UNKNOWN_ACT")

        for act in self.ann.dialogue_acts:
            fn = tax.functions.get(act.function)
            if fn is None:
                continue  # already reported
            if fn.responsive_to is not None:
                antecedents = fdeps.get(act.id)
                if not antecedents:
                    self.warn("MISSING_FUNCTIONAL_DEPENDENCE",
                              f"{fn.id!r} responds to a {fn.responsive_to!r} but has no "
                              "functional dependence", act.id)
                else:
                    for aid in antecedents:
                        ante = self.acts.get(aid)
                        if ante is not None and not tax.is_a(ante.function, fn.responsive_to):
                            self.err("WRONG_ANTECEDENT_FUNCTION",
                                     f"antecedent {aid!r} has function {ante.function!r}, "
                                     f"expected a {fn.responsive_to!r}", act.id)
            if fn.needs_feedback_target and not fbdeps.get(act.id):
                self.warn("MISSING_FEEDBACK_DEPENDENCE",
                          f"{fn.id!r} is a feedback function but has no feedback dependence",
                          act.id)
