"""DiAML-style XML serialization of :class:`~diamlkit.model.Annotation`.

UNVERIFIED: the element and attribute names for dialogue acts and relations
(``dialogueAct``, ``functionalDependence``, ``feedbackDependence``,
``rhetoricalLink`` and their attributes) follow the author's recollection of the
ISO 24617-2 concrete syntax and have not been checked against the standard.
See ``docs/design.md``.

Everything the standard does not define, namely the conversation, participants,
media, markables with multimodal components, and provenance, lives in the
extension namespace ``urn:diamlkit:1`` (prefix ``dk``), so a consumer that only
knows DiAML can ignore it.

Example::

    <diaml xmlns="http://www.iso.org/diaml/" xmlns:dk="urn:diamlkit:1"
           dk:taxonomy="iso24617-2:2012">
      <dk:conversation xml:id="c1" language="en">
        <dk:participant xml:id="p1"/> <dk:media xml:id="m1" uri="a.mp4" kind="video"/>
      </dk:conversation>
      <dk:markable xml:id="fs1">
        <dk:component participant="#p1" modality="speech" media="#m1" startMs="0" endMs="900"/>
        <dk:text>Is it open?</dk:text>
      </dk:markable>
      <dialogueAct xml:id="da1" target="#fs1" sender="#p1" addressee="#p2"
                   dimension="task" communicativeFunction="propositionalQuestion"/>
      <functionalDependence dact="#da2" functionalAntecedent="#da1"/>
    </diaml>

Parsing uses :mod:`xml.etree.ElementTree`, which is not hardened against hostile
XML (entity expansion); do not load untrusted files without ``defusedxml``.
Ids must be valid XML names without colons (letters, digits, ``_``, ``.``, ``-``;
not starting with a digit), because they are written as ``xml:id`` values.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..model import (
    Annotation, CharSpan, Component, Conversation, DialogueAct, FeedbackDependence,
    FunctionalDependence, FunctionalSegment, Media, Modality, Participant, Provenance,
    Qualifiers, RhetoricalLink, TimeSpan,
)
from .errors import FormatError

DIAML_NS = "http://www.iso.org/diaml/"
DK_NS = "urn:diamlkit:1"
XML_NS = "http://www.w3.org/XML/1998/namespace"

ET.register_namespace("", DIAML_NS)
ET.register_namespace("dk", DK_NS)

_ID = f"{{{XML_NS}}}id"
_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


def _d(tag: str) -> str:
    return f"{{{DIAML_NS}}}{tag}"


def _k(tag: str) -> str:
    return f"{{{DK_NS}}}{tag}"


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------


def _check_id(id_: str) -> str:
    if not _ID_RE.match(id_):
        raise FormatError(
            f"id {id_!r} cannot be written as xml:id (use letters, digits, '_', '.', '-'; "
            "must not start with a digit)")
    return id_


def _ref(id_: str) -> str:
    return "#" + _check_id(id_)


def _refs(ids) -> str:
    return " ".join(_ref(i) for i in ids)


def _modality_str(m: Modality | str) -> str:
    return m.value if isinstance(m, Modality) else m


def to_element(ann: Annotation) -> ET.Element:
    root = ET.Element(_d("diaml"))
    root.set(_k("taxonomy"), ann.taxonomy)

    conv = ann.conversation
    ce = ET.SubElement(root, _k("conversation"), {_ID: _check_id(conv.id)})
    if conv.language:
        ce.set("language", conv.language)
    for p in conv.participants:
        pe = ET.SubElement(ce, _k("participant"), {_ID: _check_id(p.id)})
        if p.name is not None:
            pe.set("name", p.name)
        if p.role is not None:
            pe.set("role", p.role)
    for m in conv.media:
        ET.SubElement(ce, _k("media"), {_ID: _check_id(m.id), "uri": m.uri, "kind": m.kind})

    for seg in ann.segments:
        se = ET.SubElement(root, _k("markable"), {_ID: _check_id(seg.id)})
        for c in seg.components:
            ce_ = ET.SubElement(se, _k("component"), {
                "participant": _ref(c.participant_id),
                "modality": _modality_str(c.modality),
                "media": _ref(c.anchor.media_id),
            })
            if isinstance(c.anchor, TimeSpan):
                ce_.set("startMs", str(c.anchor.start_ms))
                ce_.set("endMs", str(c.anchor.end_ms))
            else:
                ce_.set("charStart", str(c.anchor.start))
                ce_.set("charEnd", str(c.anchor.end))
        if seg.text is not None:
            ET.SubElement(se, _k("text")).text = seg.text

    for a in ann.dialogue_acts:
        ae = ET.SubElement(root, _d("dialogueAct"), {
            _ID: _check_id(a.id),
            "target": _refs(a.segment_ids),
            "sender": _ref(a.sender_id),
            "addressee": _refs(a.addressee_ids),
            "dimension": a.dimension,
            "communicativeFunction": a.function,
        })
        if a.other_participant_ids:
            ae.set("otherParticipant", _refs(a.other_participant_ids))
        q = a.qualifiers
        for name in ("certainty", "conditionality", "sentiment"):
            value = getattr(q, name)
            if value is not None:
                ae.set(name, value)
        if a.provenance is not None:
            p = a.provenance
            ae.set(_k("source"), p.source)
            ae.set(_k("status"), p.status)
            if p.annotator is not None:
                ae.set(_k("annotator"), p.annotator)
            if p.confidence is not None:
                ae.set(_k("confidence"), repr(p.confidence))

    for fd in ann.functional_dependences:
        ET.SubElement(root, _d("functionalDependence"), {
            "dact": _ref(fd.dact_id), "functionalAntecedent": _refs(fd.antecedent_ids)})
    for fb in ann.feedback_dependences:
        ET.SubElement(root, _d("feedbackDependence"), {
            "dact": _ref(fb.dact_id), "feedbackTarget": _refs(fb.segment_ids)})
    for rl in ann.rhetorical_links:
        ET.SubElement(root, _d("rhetoricalLink"), {
            "dact": _ref(rl.relatum_id), "rhetoAntecedent": _ref(rl.antecedent_id),
            "rhetoRel": rl.relation})
    return root


def dumps(ann: Annotation) -> str:
    root = to_element(ann)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode", xml_declaration=False) + "\n"


def dump(ann: Annotation, path: str | Path) -> None:
    Path(path).write_text(dumps(ann), encoding="utf-8")


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------


def _attr(e: ET.Element, name: str, where: str | None = None) -> str:
    v = e.get(name)
    if v is None:
        raise FormatError(f"{where or e.tag}: missing attribute {name!r}")
    return v


def _unref(s: str, where: str) -> str:
    if not s.startswith("#") or len(s) < 2 or any(ch.isspace() for ch in s):
        raise FormatError(f"{where}: bad reference {s!r} (expected '#id')")
    return s[1:]


def _unrefs(s: str, where: str) -> tuple[str, ...]:
    parts = s.split()
    if not parts:
        raise FormatError(f"{where}: empty reference list")
    return tuple(_unref(p, where) for p in parts)


def _int(s: str, where: str) -> int:
    try:
        return int(s)
    except ValueError:
        raise FormatError(f"{where}: expected an integer, got {s!r}") from None


def _modality(s: str) -> Modality | str:
    try:
        return Modality(s)
    except ValueError:
        return s


def from_element(root: ET.Element) -> Annotation:
    if root.tag != _d("diaml"):
        raise FormatError(f"root element must be {{{DIAML_NS}}}diaml, got {root.tag!r}")
    ce = root.find(_k("conversation"))
    if ce is None:
        raise FormatError("missing dk:conversation element")
    conv = Conversation(
        id=_attr(ce, _ID, "conversation"),
        participants=tuple(
            Participant(_attr(p, _ID, "participant"), p.get("name"), p.get("role"))
            for p in ce.findall(_k("participant"))),
        media=tuple(
            Media(_attr(m, _ID, "media"), _attr(m, "uri", "media"), _attr(m, "kind", "media"))  # type: ignore[arg-type]
            for m in ce.findall(_k("media"))),
        language=ce.get("language"),
    )

    segments = []
    for se in root.findall(_k("markable")):
        sid = _attr(se, _ID, "markable")
        where = f"markable {sid}"
        comps = []
        for c in se.findall(_k("component")):
            media = _unref(_attr(c, "media", where), where)
            if c.get("startMs") is not None:
                anchor: TimeSpan | CharSpan = TimeSpan(
                    media, _int(_attr(c, "startMs", where), where),
                    _int(_attr(c, "endMs", where), where))
            else:
                anchor = CharSpan(
                    media, _int(_attr(c, "charStart", where), where),
                    _int(_attr(c, "charEnd", where), where))
            comps.append(Component(
                anchor, _modality(_attr(c, "modality", where)),
                _unref(_attr(c, "participant", where), where)))
        te = se.find(_k("text"))
        segments.append(FunctionalSegment(sid, tuple(comps), None if te is None else (te.text or "")))

    acts = []
    for ae in root.findall(_d("dialogueAct")):
        aid = _attr(ae, _ID, "dialogueAct")
        where = f"dialogueAct {aid}"
        prov = None
        if ae.get(_k("source")) is not None:
            conf = ae.get(_k("confidence"))
            try:
                confidence = float(conf) if conf is not None else None
            except ValueError:
                raise FormatError(f"{where}: bad confidence {conf!r}") from None
            prov = Provenance(
                source=ae.get(_k("source")),  # type: ignore[arg-type]
                annotator=ae.get(_k("annotator")),
                confidence=confidence,
                status=ae.get(_k("status"), "accepted"),  # type: ignore[arg-type]
            )
        acts.append(DialogueAct(
            id=aid,
            segment_ids=_unrefs(_attr(ae, "target", where), where),
            sender_id=_unref(_attr(ae, "sender", where), where),
            addressee_ids=_unrefs(_attr(ae, "addressee", where), where),
            dimension=_attr(ae, "dimension", where),
            function=_attr(ae, "communicativeFunction", where),
            other_participant_ids=(
                _unrefs(ae.get("otherParticipant"), where) if ae.get("otherParticipant") else ()),
            qualifiers=Qualifiers(
                ae.get("certainty"), ae.get("conditionality"), ae.get("sentiment")),  # type: ignore[arg-type]
            provenance=prov,
        ))

    fdeps = tuple(
        FunctionalDependence(
            _unref(_attr(e, "dact", "functionalDependence"), "functionalDependence"),
            _unrefs(_attr(e, "functionalAntecedent", "functionalDependence"), "functionalDependence"))
        for e in root.findall(_d("functionalDependence")))
    fbdeps = tuple(
        FeedbackDependence(
            _unref(_attr(e, "dact", "feedbackDependence"), "feedbackDependence"),
            _unrefs(_attr(e, "feedbackTarget", "feedbackDependence"), "feedbackDependence"))
        for e in root.findall(_d("feedbackDependence")))
    links = tuple(
        RhetoricalLink(
            relation=_attr(e, "rhetoRel", "rhetoricalLink"),
            antecedent_id=_unref(_attr(e, "rhetoAntecedent", "rhetoricalLink"), "rhetoricalLink"),
            relatum_id=_unref(_attr(e, "dact", "rhetoricalLink"), "rhetoricalLink"))
        for e in root.findall(_d("rhetoricalLink")))

    return Annotation(
        conversation=conv,
        segments=tuple(segments),
        dialogue_acts=tuple(acts),
        functional_dependences=fdeps,
        feedback_dependences=fbdeps,
        rhetorical_links=links,
        taxonomy=root.get(_k("taxonomy"), "iso24617-2:2012"),
    )


def loads(text: str) -> Annotation:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise FormatError(f"invalid XML: {e}") from e
    return from_element(root)


def load(path: str | Path) -> Annotation:
    return loads(Path(path).read_text(encoding="utf-8"))
