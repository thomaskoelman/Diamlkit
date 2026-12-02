"""ELAN (.eaf, format 3.0) import and export.

ELAN has one shared time axis, non-overlapping tiers, and dependent tiers with
limited cardinality, so annotations are mapped with a documented *profile*.
Everything ELAN cannot express (ids, participants, ordering, relations ...) is kept in
``<PROPERTY>`` entries of the header, which ELAN preserves when saving.

Profile written by :func:`dumps` (and read by :func:`loads`)
-----------------------------------------------------------
* **Component tiers**, one per (participant, modality), time-aligned. Tier id ``P`` for
  speech, ``P.modality`` otherwise; ``PARTICIPANT`` is set. Each functional-segment
  component is one annotation; the *first* component of a segment carries the segment's
  transcript as its value (other components have empty values).
* **Segment tiers** ``<tier>@segment``, symbolic association children of each component
  tier. The value ``fs2; n=1; media=v2`` gives the segment id (``n`` = component index,
  ``media`` only when it is not the first media file). This is what groups components into
  segments. Annotations without a segment child become new one-component segments, so
  annotators may add utterances directly in ELAN.
* **Act tiers** ``<tier>.<dimension>`` (``.2``, ``.3`` ... when several acts of one dimension
  hang off the same annotation), symbolic association children of the component tier of the
  act's first segment. The value is ``function; key=value; ...`` with keys ``id`` (act id),
  ``seg`` (all segment ids, if more than one), ``from`` (sender, if not the tier's
  participant), ``to`` (addressees, if not "everybody else"), ``oth``, ``re`` (responds to),
  ``fb`` (feedback on), ``cert``, ``cond``, ``sent``, and provenance ``src``, ``by``,
  ``conf``, ``status``. Values are percent-encoded; lists are comma-separated. A bare
  ``confirm`` typed by an annotator in ELAN is a valid act.

Limitations: only time-aligned components can be exported (character spans on text media
raise :class:`FormatError`); transcript text ``""`` and ``None`` are not distinguished;
dependences come back in act order; unaligned annotations and tiers outside the profile that
have a parent (time subdivision etc.) are ignored on import.

Plain ELAN files (not written by diamlkit) are imported as segments only: each top-level
time-aligned tier is a participant (``PARTICIPANT`` attribute, else the tier id) with speech
annotations, unless ``tier_participants`` / ``tier_modalities`` say otherwise.
"""

from __future__ import annotations

import mimetypes
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote

from ..model import (
    Annotation, Component, Conversation, DialogueAct, FeedbackDependence, FunctionalDependence,
    FunctionalSegment, Media, Modality, Participant, Provenance, Qualifiers, RhetoricalLink,
    TimeSpan,
)
from .errors import FormatError

LT_COMPONENT = "diamlkit-component"
LT_SEGMENT = "diamlkit-segment"
LT_ACT = "diamlkit-act"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
ET.register_namespace("xsi", XSI)

_CONSTRAINTS = [
    ("Time_Subdivision", "Time subdivision of parent annotation's time interval, no time gaps allowed within this interval"),
    ("Symbolic_Subdivision", "Symbolic subdivision of a parent annotation. Annotations refering to the same parent are ordered"),
    ("Symbolic_Association", "1-1 association with a parent annotation"),
    ("Included_In", "Time alignable annotations within the parent annotation's time interval, gaps are allowed"),
]


# --------------------------------------------------------------------------
# small value syntax
# --------------------------------------------------------------------------


def _enc(s: str) -> str:
    return quote(s, safe="")


def _dec(s: str) -> str:
    return unquote(s)


def _enc_list(items: Iterable[str]) -> str:
    return ",".join(_enc(i) for i in items)


def _dec_list(s: str) -> list[str]:
    return [_dec(x.strip()) for x in s.split(",") if x.strip()]


def _kv(first: str, **pairs: str | Iterable[str] | None) -> str:
    parts = [_enc(first)]
    for key, v in pairs.items():
        if v is None:
            continue
        if isinstance(v, str):
            parts.append(f"{key}={_enc(v)}")
        else:
            items = list(v)
            if items:
                parts.append(f"{key}={_enc_list(items)}")
    return "; ".join(parts)


def _parse_kv(value: str) -> tuple[str, dict[str, str]]:
    first, *rest = value.split(";")
    pairs: dict[str, str] = {}
    for item in rest:
        key, sep, val = item.partition("=")
        if sep and key.strip():
            pairs[key.strip()] = val.strip()
    return _dec(first.strip()), pairs


def _mod(m: Modality | str) -> str:
    return m.value if isinstance(m, Modality) else m


def _modality(s: str) -> Modality | str:
    try:
        return Modality(s)
    except ValueError:
        return s


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------


@dataclass
class _Comp:
    tier: str
    ann_id: str
    start: int
    end: int
    value: str
    seg_id: str
    n: int
    ncomps: int
    media: str


def to_element(ann: Annotation, *, date: str | None = None, author: str = "") -> ET.Element:
    conv = ann.conversation
    media_all = {m.id: m for m in conv.media}
    exported_media = [m for m in conv.media if m.kind != "text"]
    default_media = exported_media[0].id if exported_media else None

    counter = 0

    def next_id() -> str:
        nonlocal counter
        counter += 1
        return f"a{counter}"

    used_tiers: set[str] = set()

    def unique(base: str) -> str:
        name, k = base, 1
        while name in used_tiers:
            k += 1
            name = f"{base}~{k}"
        used_tiers.add(name)
        return name

    # ---- component tiers and annotations ----
    comp_tier: dict[tuple[str, str], str] = {}
    tier_info: dict[str, tuple[str, str]] = {}      # component tier -> (participant, modality)
    comps: list[_Comp] = []
    first_comp: dict[str, _Comp] = {}
    for seg in ann.segments:
        if not seg.components:
            raise FormatError(f"segment {seg.id!r} has no components")
        for j, c in enumerate(seg.components):
            if not isinstance(c.anchor, TimeSpan):
                raise FormatError(
                    f"segment {seg.id!r}: ELAN export supports only time-aligned components "
                    "(character spans cannot be represented)")
            media = media_all.get(c.anchor.media_id)
            if media is None or media.kind == "text":
                raise FormatError(f"segment {seg.id!r}: no exportable media {c.anchor.media_id!r}")
            key = (c.participant_id, _mod(c.modality))
            if key not in comp_tier:
                base = key[0] if key[1] == "speech" else f"{key[0]}.{key[1]}"
                comp_tier[key] = unique(base)
                tier_info[comp_tier[key]] = key
            comp = _Comp(comp_tier[key], next_id(), c.anchor.start_ms, c.anchor.end_ms,
                         (seg.text or "") if j == 0 else "", seg.id, j, len(seg.components),
                         c.anchor.media_id)
            comps.append(comp)
            first_comp.setdefault(seg.id, comp)
    seg_tier = {t: unique(f"{t}@segment") for t in tier_info}

    # ---- act tiers ----
    fdeps: dict[str, list[str]] = {}
    for d in ann.functional_dependences:
        fdeps.setdefault(d.dact_id, []).extend(d.antecedent_ids)
    fbdeps: dict[str, list[str]] = {}
    for d in ann.feedback_dependences:
        fbdeps.setdefault(d.dact_id, []).extend(d.segment_ids)
    pids = [p.id for p in conv.participants]

    @dataclass
    class _ActTier:
        tier: str
        parent: str
        dimension: str
        used: set
        anns: list

    act_tiers: list[_ActTier] = []
    for act in ann.dialogue_acts:
        if not act.segment_ids or act.segment_ids[0] not in first_comp:
            raise FormatError(f"act {act.id!r} refers to an unknown or missing segment")
        parent = first_comp[act.segment_ids[0]]
        slot = next((t for t in act_tiers if t.parent == parent.tier
                     and t.dimension == act.dimension and parent.ann_id not in t.used), None)
        if slot is None:
            n_same = sum(1 for t in act_tiers if t.parent == parent.tier and t.dimension == act.dimension)
            base = f"{parent.tier}.{act.dimension}" + (f".{n_same + 1}" if n_same else "")
            slot = _ActTier(unique(base), parent.tier, act.dimension, set(), [])
            act_tiers.append(slot)
        slot.used.add(parent.ann_id)
        default_to = [p for p in pids if p != act.sender_id]
        p = act.provenance
        q = act.qualifiers
        value = _kv(
            act.function, id=act.id,
            seg=list(act.segment_ids) if len(act.segment_ids) > 1 else None,
            **{"from": act.sender_id if act.sender_id != tier_info[parent.tier][0] else None},
            to=list(act.addressee_ids) if list(act.addressee_ids) != default_to else None,
            oth=list(act.other_participant_ids), re=fdeps.get(act.id, []), fb=fbdeps.get(act.id, []),
            cert=q.certainty, cond=q.conditionality, sent=q.sentiment,
            src=p.source if p else None, by=p.annotator if p else None,
            conf=repr(p.confidence) if p and p.confidence is not None else None,
            status=p.status if p else None)
        slot.anns.append((next_id(), parent, value))

    seg_ann_id = {c.ann_id: next_id() for c in comps}   # allocate every id before the header

    # ---- time slots ----
    boundaries = []
    for i, c in enumerate(comps):
        boundaries.append((c.start, 2 * i, i, "s"))
        boundaries.append((c.end, 2 * i + 1, i, "e"))
    boundaries.sort()
    slot_of: dict[tuple[int, str], str] = {}
    slots = []
    for k, (t, _, i, which) in enumerate(boundaries, 1):
        slot_of[(i, which)] = f"ts{k}"
        slots.append((f"ts{k}", t))
    comp_index = {id(c): i for i, c in enumerate(comps)}

    # ---- document ----
    root = ET.Element("ANNOTATION_DOCUMENT", {
        "AUTHOR": author,
        "DATE": date or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "FORMAT": "3.0", "VERSION": "3.0",
        f"{{{XSI}}}noNamespaceSchemaLocation": "http://www.mpi.nl/tools/elan/EAFv3.0.xsd",
    })
    header = ET.SubElement(root, "HEADER", {"MEDIA_FILE": "", "TIME_UNITS": "milliseconds"})
    for m in exported_media:
        absolute = "://" in m.uri
        attrs = {"MEDIA_URL": m.uri if absolute else "file:///" + m.uri.lstrip("/"),
                 "MIME_TYPE": mimetypes.guess_type(m.uri)[0] or f"{m.kind}/*"}
        if not absolute and not m.uri.startswith("/"):
            attrs["RELATIVE_MEDIA_URL"] = "./" + m.uri
        ET.SubElement(header, "MEDIA_DESCRIPTOR", attrs)

    def prop(name: str, value: str) -> None:
        ET.SubElement(header, "PROPERTY", {"NAME": name}).text = value

    prop("lastUsedAnnotationId", str(counter))
    prop("diamlkit:profile", "1")
    prop("diamlkit:conversation", conv.id)
    if conv.language:
        prop("diamlkit:language", conv.language)
    prop("diamlkit:taxonomy", ann.taxonomy)
    prop("diamlkit:participants", _enc_list(pids))
    for p_ in conv.participants:
        prop(f"diamlkit:participant:{p_.id}", _kv("", name=p_.name, role=p_.role))
    for i, m in enumerate(exported_media):
        prop(f"diamlkit:media:{i}", _kv(m.id, kind=m.kind, uri=m.uri))
    prop("diamlkit:segments", _enc_list(s.id for s in ann.segments))
    prop("diamlkit:acts", _enc_list(a.id for a in ann.dialogue_acts))
    for i, r in enumerate(ann.rhetorical_links):
        prop(f"diamlkit:rhetorical:{i}", _kv(r.relation, ante=r.antecedent_id, relatum=r.relatum_id))
    for t, (pid, mod) in tier_info.items():
        prop(f"diamlkit:tier:{t}", _kv("", participant=pid, modality=mod))
    for at in act_tiers:
        prop(f"diamlkit:tier:{at.tier}", _kv("", dimension=at.dimension))

    order = ET.SubElement(root, "TIME_ORDER")
    for sid, t in slots:
        ET.SubElement(order, "TIME_SLOT", {"TIME_SLOT_ID": sid, "TIME_VALUE": str(t)})

    for t, (pid, _mod_) in tier_info.items():
        tier_el = ET.SubElement(root, "TIER", {"LINGUISTIC_TYPE_REF": LT_COMPONENT,
                                               "PARTICIPANT": pid, "TIER_ID": t})
        mine = sorted((c for c in comps if c.tier == t), key=lambda c: (c.start, c.end))
        for c in mine:
            i = comp_index[id(c)]
            a = ET.SubElement(ET.SubElement(tier_el, "ANNOTATION"), "ALIGNABLE_ANNOTATION", {
                "ANNOTATION_ID": c.ann_id, "TIME_SLOT_REF1": slot_of[(i, "s")],
                "TIME_SLOT_REF2": slot_of[(i, "e")]})
            ET.SubElement(a, "ANNOTATION_VALUE").text = c.value
        seg_el = ET.SubElement(root, "TIER", {"LINGUISTIC_TYPE_REF": LT_SEGMENT,
                                              "PARENT_REF": t, "TIER_ID": seg_tier[t]})
        for c in mine:
            r = ET.SubElement(ET.SubElement(seg_el, "ANNOTATION"), "REF_ANNOTATION", {
                "ANNOTATION_ID": seg_ann_id[c.ann_id], "ANNOTATION_REF": c.ann_id})
            ET.SubElement(r, "ANNOTATION_VALUE").text = _kv(
                c.seg_id, n=str(c.n) if c.ncomps > 1 else None,
                media=c.media if c.media != default_media else None)
        for at in (x for x in act_tiers if x.parent == t):
            act_el = ET.SubElement(root, "TIER", {"LINGUISTIC_TYPE_REF": LT_ACT,
                                                  "PARENT_REF": t, "TIER_ID": at.tier})
            for ann_id, parent, value in sorted(at.anns, key=lambda x: (x[1].start, x[1].end)):
                r = ET.SubElement(ET.SubElement(act_el, "ANNOTATION"), "REF_ANNOTATION", {
                    "ANNOTATION_ID": ann_id, "ANNOTATION_REF": parent.ann_id})
                ET.SubElement(r, "ANNOTATION_VALUE").text = value

    ET.SubElement(root, "LINGUISTIC_TYPE", {
        "GRAPHIC_REFERENCES": "false", "LINGUISTIC_TYPE_ID": LT_COMPONENT, "TIME_ALIGNABLE": "true"})
    for lt in (LT_SEGMENT, LT_ACT):
        ET.SubElement(root, "LINGUISTIC_TYPE", {
            "CONSTRAINTS": "Symbolic_Association", "GRAPHIC_REFERENCES": "false",
            "LINGUISTIC_TYPE_ID": lt, "TIME_ALIGNABLE": "false"})
    for stereotype, description in _CONSTRAINTS:
        ET.SubElement(root, "CONSTRAINT", {"DESCRIPTION": description, "STEREOTYPE": stereotype})
    return root


def dumps(ann: Annotation, *, date: str | None = None, author: str = "") -> str:
    root = to_element(ann, date=date, author=author)
    ET.indent(root, space="    ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def dump(ann: Annotation, path: str | Path, *, date: str | None = None, author: str = "") -> None:
    Path(path).write_text(dumps(ann, date=date, author=author), encoding="utf-8")


# --------------------------------------------------------------------------
# import
# --------------------------------------------------------------------------


@dataclass
class _InAnn:
    tier: str
    ann_id: str
    start: int
    end: int
    value: str
    doc_index: int


def _value(el: ET.Element) -> str:
    v = el.find("ANNOTATION_VALUE")
    return (v.text or "") if v is not None else ""


def from_element(
    root: ET.Element,
    *,
    conversation_id: str | None = None,
    tier_participants: Mapping[str, str] | None = None,
    tier_modalities: Mapping[str, str] | None = None,
) -> Annotation:
    if root.tag != "ANNOTATION_DOCUMENT":
        raise FormatError(f"not an ELAN document (root element {root.tag!r})")
    header = root.find("HEADER")
    props: dict[str, str] = {}
    descriptors: list[ET.Element] = []
    if header is not None:
        for p in header.findall("PROPERTY"):
            props[p.get("NAME", "")] = p.text or ""
        descriptors = header.findall("MEDIA_DESCRIPTOR")

    slots: dict[str, int | None] = {}
    for s in root.iterfind("TIME_ORDER/TIME_SLOT"):
        v = s.get("TIME_VALUE")
        try:
            slots[s.get("TIME_SLOT_ID", "")] = int(v) if v is not None else None
        except ValueError:
            raise FormatError(f"bad TIME_VALUE {v!r}") from None

    # ---- media ----
    media: list[Media] = []
    for i, d in enumerate(descriptors):
        info = props.get(f"diamlkit:media:{i}")
        if info is not None:
            mid, kv = _parse_kv(info)
            media.append(Media(mid, _dec(kv["uri"]) if "uri" in kv else d.get("MEDIA_URL", ""),
                               _dec(kv.get("kind", "video"))))  # type: ignore[arg-type]
        else:
            mime = d.get("MIME_TYPE", "")
            kind = "audio" if mime.startswith("audio") else "video"
            media.append(Media(f"m{i + 1}", d.get("MEDIA_URL", ""), kind))  # type: ignore[arg-type]
    if not media:
        media.append(Media("media", "", "video"))
    default_media = media[0].id

    # ---- tiers ----
    lt_ids = {lt.get("LINGUISTIC_TYPE_ID", "") for lt in root.findall("LINGUISTIC_TYPE")}
    tier_els = root.findall("TIER")
    tier_by_id = {t.get("TIER_ID", ""): t for t in tier_els}
    comp_tiers: list[str] = []
    seg_children: dict[str, dict[str, str]] = {}   # parent tier -> {parent ann id: value}
    act_tier_ids: list[str] = []
    for t in tier_els:
        tid = t.get("TIER_ID", "")
        parent = t.get("PARENT_REF")
        lt = t.get("LINGUISTIC_TYPE_REF")
        if parent is None:
            comp_tiers.append(tid)
        elif lt == LT_SEGMENT and parent in tier_by_id:
            seg_children[parent] = {
                r.get("ANNOTATION_REF", ""): _value(r) for r in t.iterfind("ANNOTATION/REF_ANNOTATION")}
        elif lt == LT_ACT and parent in tier_by_id:
            act_tier_ids.append(tid)
        # other dependent tiers are outside the profile and ignored
    del lt_ids

    def tier_meta(tid: str) -> tuple[str, str]:
        info = props.get(f"diamlkit:tier:{tid}")
        kv = _parse_kv(info)[1] if info is not None else {}
        el = tier_by_id[tid]
        participant = (kv.get("participant") and _dec(kv["participant"])
                       or (tier_participants or {}).get(tid) or el.get("PARTICIPANT") or tid)
        modality = (kv.get("modality") and _dec(kv["modality"])
                    or (tier_modalities or {}).get(tid) or "speech")
        return participant, modality

    # ---- component annotations ----
    comps: dict[str, _InAnn] = {}           # ann id -> annotation
    doc_index = 0
    for tid in comp_tiers:
        for a in tier_by_id[tid].iterfind("ANNOTATION/ALIGNABLE_ANNOTATION"):
            ref1, ref2 = a.get("TIME_SLOT_REF1", ""), a.get("TIME_SLOT_REF2", "")
            start, end = slots.get(ref1), slots.get(ref2)
            aid = a.get("ANNOTATION_ID", "")
            if start is None or end is None:
                raise FormatError(f"annotation {aid!r} on tier {tid!r} is not time-aligned")
            comps[aid] = _InAnn(tid, aid, start, end, _value(a), doc_index)
            doc_index += 1

    # ---- group into segments ----
    used_ids: set[str] = set()
    groups: dict[str, list[tuple[int, _InAnn, str]]] = {}   # seg id -> (n, ann, media)
    unlinked: list[_InAnn] = []
    for c in comps.values():
        raw = seg_children.get(c.tier, {}).get(c.ann_id)
        if raw is None or not raw.strip():
            unlinked.append(c)
            continue
        sid, kv = _parse_kv(raw)
        try:
            n = int(kv.get("n", "0"))
        except ValueError:
            raise FormatError(f"bad component index in {raw!r}") from None
        groups.setdefault(sid, []).append((n, c, _dec(kv["media"]) if "media" in kv else default_media))
        used_ids.add(sid)
    for p in props.get("diamlkit:segments", "").split(","):
        used_ids.add(_dec(p))

    def fresh(prefix: str) -> str:
        k = 1
        while f"{prefix}{k}" in used_ids:
            k += 1
        used_ids.add(f"{prefix}{k}")
        return f"{prefix}{k}"

    for c in sorted(unlinked, key=lambda x: (x.start, x.doc_index)):
        groups[fresh("fs")] = [(0, c, default_media)]

    segments: dict[str, FunctionalSegment] = {}
    ann_to_seg: dict[str, str] = {}
    for sid, members in groups.items():
        members.sort(key=lambda m: (m[0], m[1].start, m[1].doc_index))
        components = []
        for _, c, mid in members:
            pid, mod = tier_meta(c.tier)
            components.append(Component(TimeSpan(mid, c.start, c.end), _modality(mod), pid))
            ann_to_seg[c.ann_id] = sid
        text = members[0][1].value
        segments[sid] = FunctionalSegment(sid, tuple(components), text or None)
    wanted = [_dec(x) for x in props.get("diamlkit:segments", "").split(",") if x]
    start_of = {sid: min(m[1].start for m in ms) for sid, ms in groups.items()}
    first_doc = {sid: min(m[1].doc_index for m in ms) for sid, ms in groups.items()}
    ordered = [s for s in wanted if s in segments]
    ordered += sorted((s for s in segments if s not in set(ordered)),
                      key=lambda s: (start_of[s], first_doc[s]))
    seg_list = tuple(segments[s] for s in ordered)

    # ---- participants ----
    pids: list[str] = []
    if "diamlkit:participants" in props:
        pids = _dec_list(props["diamlkit:participants"])
    for tid in comp_tiers:
        pid = tier_meta(tid)[0]
        if pid not in pids:
            pids.append(pid)
    participants = []
    for pid in pids:
        info = props.get(f"diamlkit:participant:{pid}")
        kv = _parse_kv(info)[1] if info is not None else {}
        participants.append(Participant(pid, _dec(kv["name"]) if "name" in kv else None,
                                        _dec(kv["role"]) if "role" in kv else None))

    # ---- acts ----
    taxonomy_name = props.get("diamlkit:taxonomy", "iso24617-2:2012")
    taxonomy = None
    raw_acts: list[tuple[int, int, str, str, str, dict[str, str]]] = []
    for ti, tid in enumerate(act_tier_ids):
        el = tier_by_id[tid]
        parent_tid = el.get("PARENT_REF", "")
        info = props.get(f"diamlkit:tier:{tid}")
        dim = _dec(_parse_kv(info)[1]["dimension"]) if info and "dimension" in _parse_kv(info)[1] else None
        if dim is None and tid.startswith(parent_tid + "."):
            dim = tid[len(parent_tid) + 1:].split(".")[0]
        for r in el.iterfind("ANNOTATION/REF_ANNOTATION"):
            parent_ann = comps.get(r.get("ANNOTATION_REF", ""))
            if parent_ann is None:
                raise FormatError(f"act annotation on {tid!r} refers to an unknown annotation")
            function, kv = _parse_kv(_value(r))
            if not function:
                continue
            raw_acts.append((parent_ann.start, parent_ann.doc_index * 1000 + ti, tid, dim or "", function, {
                **kv, "_parent": parent_ann.ann_id}))
        used_ids.update(_dec(x) for r in el.iterfind("ANNOTATION/REF_ANNOTATION")
                        for x in [_parse_kv(_value(r))[1].get("id", "")] if x)
    wanted_acts = [_dec(x) for x in props.get("diamlkit:acts", "").split(",") if x]
    used_ids.update(wanted_acts)

    acts: dict[str, DialogueAct] = {}
    fdeps: dict[str, tuple[str, ...]] = {}
    fbdeps: dict[str, tuple[str, ...]] = {}
    for start, _, tid, dim, function, kv in sorted(raw_acts, key=lambda x: (x[0], x[1])):
        parent_ann = comps[kv["_parent"]]
        seg_id = ann_to_seg[parent_ann.ann_id]
        sender = _dec(kv["from"]) if "from" in kv else tier_meta(parent_ann.tier)[0]
        if not dim:
            if taxonomy is None:
                from ..taxonomy import Taxonomy
                try:
                    taxonomy = Taxonomy.load(taxonomy_name)
                except Exception:  # unknown edition: fall back to the default
                    taxonomy = Taxonomy.load()
            fn = taxonomy.functions.get(function)
            dim = (fn.dimension if fn and fn.dimension else "task")
        aid = _dec(kv["id"]) if "id" in kv else fresh("da")
        prov = None
        if any(k in kv for k in ("src", "by", "conf", "status")):
            try:
                conf = float(kv["conf"]) if "conf" in kv else None
            except ValueError:
                raise FormatError(f"act {aid!r}: bad confidence {kv['conf']!r}") from None
            prov = Provenance(_dec(kv.get("src", "import")), _dec(kv["by"]) if "by" in kv else None,
                              conf, _dec(kv.get("status", "accepted")))  # type: ignore[arg-type]
        acts[aid] = DialogueAct(
            id=aid,
            segment_ids=tuple(_dec_list(kv["seg"])) if "seg" in kv else (seg_id,),
            sender_id=sender,
            addressee_ids=(tuple(_dec_list(kv["to"])) if "to" in kv
                           else tuple(p for p in pids if p != sender)),
            dimension=dim, function=function,
            other_participant_ids=tuple(_dec_list(kv["oth"])) if "oth" in kv else (),
            qualifiers=Qualifiers(_dec(kv["cert"]) if "cert" in kv else None,  # type: ignore[arg-type]
                                  _dec(kv["cond"]) if "cond" in kv else None,  # type: ignore[arg-type]
                                  _dec(kv["sent"]) if "sent" in kv else None),
            provenance=prov)
        if "re" in kv:
            fdeps[aid] = tuple(_dec_list(kv["re"]))
        if "fb" in kv:
            fbdeps[aid] = tuple(_dec_list(kv["fb"]))
    ordered_acts = [a for a in wanted_acts if a in acts] + [a for a in acts if a not in set(wanted_acts)]

    links = []
    i = 0
    while f"diamlkit:rhetorical:{i}" in props:
        rel, kv = _parse_kv(props[f"diamlkit:rhetorical:{i}"])
        links.append(RhetoricalLink(rel, _dec(kv.get("ante", "")), _dec(kv.get("relatum", ""))))
        i += 1

    conv = Conversation(
        id=props.get("diamlkit:conversation") or conversation_id or "conversation",
        participants=tuple(participants), media=tuple(media),
        language=props.get("diamlkit:language") or None)
    return Annotation(
        conversation=conv,
        segments=seg_list,
        dialogue_acts=tuple(acts[a] for a in ordered_acts),
        functional_dependences=tuple(FunctionalDependence(a, fdeps[a]) for a in ordered_acts if a in fdeps),
        feedback_dependences=tuple(FeedbackDependence(a, fbdeps[a]) for a in ordered_acts if a in fbdeps),
        rhetorical_links=tuple(links),
        taxonomy=taxonomy_name,
    )


def loads(text: str, **options) -> Annotation:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise FormatError(f"invalid XML: {e}") from e
    return from_element(root, **options)


def load(path: str | Path, **options) -> Annotation:
    options.setdefault("conversation_id", Path(path).stem)
    return loads(Path(path).read_text(encoding="utf-8"), **options)
