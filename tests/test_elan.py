import xml.etree.ElementTree as ET

import pytest

from diamlkit import (
    AnnotationBuilder, FormatError, Modality, Provenance, RhetoricalLink, load_annotation,
    save_annotation, validate,
)
from diamlkit.io import elan
from helpers import make_rich_annotation


def make_elan_annotation():
    """Exercises the profile: multimodal+discontinuous segment, packing, relations, escaping."""
    b = AnnotationBuilder("c1", [], language="nl")
    b.add_participant("A", "Anna; the \"first\"", "interviewer")
    b.add_participant("B", "Bram")
    b.add_participant("C")                                  # silent participant
    b.add_media("v", "videos/talk.mp4", "video")
    b.add_media("w", "http://example.org/side.wav", "audio")

    s1 = b.segment("A", 0, 900, media="v", text="Is it open, really?")
    s2 = b.add_segment([
        b.time_component("B", 1000, 1500, media="v"),
        b.time_component("B", 1100, 1400, modality="head-nod", media="v"),
        b.time_component("B", 1700, 1900, media="w"),       # second media file
    ], text="Yes; 100% – zéro\nsecond line")
    s3 = b.add_segment([b.time_component("A", 2000, 2200, modality=Modality.GESTURE, media="v")])
    q = b.act(s1, "propositionalQuestion", addressees=["B", "C"])
    ans = b.act(s2, "answer", responds_to=q, certainty="uncertain", conditionality="conditional",
                sentiment="a;b=c, d%", provenance=Provenance("model", "gpt", 0.75, "proposed"))
    b.act(s2, "inform")                                     # same segment + dimension: packed
    fb = b.act(s2, "autoPositive", feedback_on=[s1, s3], others="C")
    b.act([s2, s3], "turnKeep", sender="B", addressees="A")
    b.act(s3, "alloPositive", sender="B", addressees="A")   # sender is not the tier's participant
    b.rhetorical("explanation", q, ans)
    return b.build()


@pytest.fixture(scope="module")
def ann():
    return make_elan_annotation()


def test_round_trip_is_exact(ann):
    again = elan.loads(elan.dumps(ann))
    assert again == ann
    assert elan.dumps(again, date="d") == elan.dumps(ann, date="d")
    assert not [i for i in validate(again) if i.severity == "error"]


def test_structure_for_elan(ann):
    root = ET.fromstring(elan.dumps(ann))
    assert root.tag == "ANNOTATION_DOCUMENT" and root.get("FORMAT") == "3.0"
    assert [c.tag for c in root][:2] == ["HEADER", "TIME_ORDER"]
    tags = [c.tag for c in root]
    assert tags.index("TIER") < tags.index("LINGUISTIC_TYPE") < tags.index("CONSTRAINT")

    tiers = {t.get("TIER_ID"): t for t in root.findall("TIER")}
    assert {"A", "A.gesture", "B", "B.head-nod"} <= set(tiers)
    assert tiers["A"].get("PARTICIPANT") == "A" and tiers["A"].get("PARENT_REF") is None
    assert tiers["A@segment"].get("PARENT_REF") == "A"
    assert tiers["B.task"].get("PARENT_REF") == "B" and tiers["B.task.2"].get("PARENT_REF") == "B"
    assert tiers["B.task.2"].get("LINGUISTIC_TYPE_REF") == "diamlkit-act"
    for t in root.findall("TIER"):                       # parents come before children
        parent = t.get("PARENT_REF")
        if parent:
            ids = [x.get("TIER_ID") for x in root.findall("TIER")]
            assert ids.index(parent) < ids.index(t.get("TIER_ID"))

    # symbolic association: at most one child annotation per parent annotation per tier
    for t in root.findall("TIER"):
        if t.get("PARENT_REF"):
            refs = [r.get("ANNOTATION_REF") for r in t.iterfind("ANNOTATION/REF_ANNOTATION")]
            assert len(refs) == len(set(refs))

    # every alignable annotation has its own two time slots; time values in ms
    slots = {s.get("TIME_SLOT_ID"): int(s.get("TIME_VALUE")) for s in root.iterfind("TIME_ORDER/TIME_SLOT")}
    used = [a.get(k) for a in root.iter("ALIGNABLE_ANNOTATION") for k in ("TIME_SLOT_REF1", "TIME_SLOT_REF2")]
    assert len(used) == len(set(used)) == len(slots) == 10          # 5 components, own slots each
    first = tiers["A"].find("ANNOTATION/ALIGNABLE_ANNOTATION")
    assert (slots[first.get("TIME_SLOT_REF1")], slots[first.get("TIME_SLOT_REF2")]) == (0, 900)
    assert first.find("ANNOTATION_VALUE").text == "Is it open, really?"

    # ids unique across the document; media descriptors; properties
    ids = [e.get("ANNOTATION_ID") for e in root.iter() if e.get("ANNOTATION_ID")]
    assert len(ids) == len(set(ids))
    descs = root.findall("HEADER/MEDIA_DESCRIPTOR")
    assert [d.get("MEDIA_URL") for d in descs] == ["file:///videos/talk.mp4", "http://example.org/side.wav"]
    assert descs[0].get("RELATIVE_MEDIA_URL") == "./videos/talk.mp4" and descs[0].get("MIME_TYPE") == "video/mp4"
    props = {p.get("NAME"): p.text for p in root.iterfind("HEADER/PROPERTY")}
    assert props["lastUsedAnnotationId"] == str(len(ids)) and props["diamlkit:profile"] == "1"


def test_act_values_are_readable(ann):
    root = ET.fromstring(elan.dumps(ann))
    values = {t.get("TIER_ID"): [v.text for v in t.iterfind("ANNOTATION/REF_ANNOTATION/ANNOTATION_VALUE")]
              for t in root.findall("TIER")}
    assert values["A.task"] == ["propositionalQuestion; id=da1"]       # default addressees (B, C) omitted
    assert values["B.turnManagement"] == ["turnKeep; id=da5; seg=fs2,fs3; to=A"]   # non-default: kept
    assert values["B.task"][0].startswith("answer; id=da2; re=da1; cert=uncertain; cond=conditional; sent=a%3Bb%3Dc%2C%20d%25")
    assert values["B.task"][0].endswith("src=model; by=gpt; conf=0.75; status=proposed")
    assert values["B.task.2"] == ["inform; id=da3"]
    assert "from=B" in values["A.gesture.alloFeedback"][0]
    assert values["B@segment"] == ["fs2; n=0", "fs2; n=2; media=w"]
    assert values["B.head-nod@segment"] == ["fs2; n=1"] and values["A@segment"] == ["fs1"]


def test_text_media_and_char_spans_are_rejected():
    with pytest.raises(FormatError, match="time-aligned"):
        elan.dumps(make_rich_annotation())                 # contains a character span


def test_dangling_references_rejected(ann):
    import dataclasses as dc
    bad = dc.replace(ann, dialogue_acts=(dc.replace(ann.dialogue_acts[0], segment_ids=("ghost",)),))
    with pytest.raises(FormatError, match="unknown or missing"):
        elan.dumps(bad)


def test_edits_made_in_elan_are_imported(ann):
    root = ET.fromstring(elan.dumps(ann))
    tier_a = next(t for t in root.findall("TIER") if t.get("TIER_ID") == "A")
    slots = root.find("TIME_ORDER")
    for sid, t in (("tsX1", 5000), ("tsX2", 5600)):
        ET.SubElement(slots, "TIME_SLOT", {"TIME_SLOT_ID": sid, "TIME_VALUE": str(t)})
    new = ET.SubElement(ET.SubElement(tier_a, "ANNOTATION"), "ALIGNABLE_ANNOTATION", {
        "ANNOTATION_ID": "aNEW", "TIME_SLOT_REF1": "tsX1", "TIME_SLOT_REF2": "tsX2"})
    ET.SubElement(new, "ANNOTATION_VALUE").text = "Thanks."
    # the annotator types a bare act on an existing act tier, hanging off the new annotation
    act_tier = next(t for t in root.findall("TIER") if t.get("TIER_ID") == "A.task")
    r = ET.SubElement(ET.SubElement(act_tier, "ANNOTATION"), "REF_ANNOTATION",
                      {"ANNOTATION_ID": "aNEW2", "ANNOTATION_REF": "aNEW"})
    ET.SubElement(r, "ANNOTATION_VALUE").text = "inform"
    # and edits the transcript of an existing annotation
    next(tier_a.iterfind("ANNOTATION/ALIGNABLE_ANNOTATION/ANNOTATION_VALUE")).text = "Is it open?"

    edited = elan.from_element(root)
    assert len(edited.segments) == len(ann.segments) + 1 and len(edited.dialogue_acts) == len(ann.dialogue_acts) + 1
    assert edited.segment("fs1").text == "Is it open?"
    new_seg = edited.segments[-1]
    assert new_seg.id == "fs4" and new_seg.text == "Thanks." and new_seg.components[0].anchor.start_ms == 5000
    new_act = edited.dialogue_acts[-1]
    assert (new_act.id, new_act.function, new_act.segment_ids) == ("da7", "inform", ("fs4",))
    assert (new_act.sender_id, new_act.addressee_ids, new_act.dimension) == ("A", ("B", "C"), "task")
    assert [i for i in validate(edited) if i.severity == "error"] == []


PLAIN = """<?xml version="1.0" encoding="UTF-8"?>
<ANNOTATION_DOCUMENT AUTHOR="" DATE="2020-01-01T00:00:00+00:00" FORMAT="3.0" VERSION="3.0">
  <HEADER MEDIA_FILE="" TIME_UNITS="milliseconds">
    <MEDIA_DESCRIPTOR MEDIA_URL="file:///tmp/talk.wav" MIME_TYPE="audio/x-wav"/>
  </HEADER>
  <TIME_ORDER>
    <TIME_SLOT TIME_SLOT_ID="ts1" TIME_VALUE="0"/><TIME_SLOT TIME_SLOT_ID="ts2" TIME_VALUE="900"/>
    <TIME_SLOT TIME_SLOT_ID="ts3" TIME_VALUE="1000"/><TIME_SLOT TIME_SLOT_ID="ts4" TIME_VALUE="1400"/>
    <TIME_SLOT TIME_SLOT_ID="ts5" TIME_VALUE="1200"/><TIME_SLOT TIME_SLOT_ID="ts6" TIME_VALUE="1300"/>
  </TIME_ORDER>
  <TIER LINGUISTIC_TYPE_REF="default-lt" TIER_ID="spk1" PARTICIPANT="Alice">
    <ANNOTATION><ALIGNABLE_ANNOTATION ANNOTATION_ID="a1" TIME_SLOT_REF1="ts1" TIME_SLOT_REF2="ts2">
      <ANNOTATION_VALUE>Is it open?</ANNOTATION_VALUE></ALIGNABLE_ANNOTATION></ANNOTATION>
  </TIER>
  <TIER LINGUISTIC_TYPE_REF="default-lt" TIER_ID="spk2">
    <ANNOTATION><ALIGNABLE_ANNOTATION ANNOTATION_ID="a2" TIME_SLOT_REF1="ts3" TIME_SLOT_REF2="ts4">
      <ANNOTATION_VALUE>Yes.</ANNOTATION_VALUE></ALIGNABLE_ANNOTATION></ANNOTATION>
  </TIER>
  <TIER LINGUISTIC_TYPE_REF="default-lt" TIER_ID="nods" PARTICIPANT="spk2">
    <ANNOTATION><ALIGNABLE_ANNOTATION ANNOTATION_ID="a3" TIME_SLOT_REF1="ts5" TIME_SLOT_REF2="ts6">
      <ANNOTATION_VALUE>nod</ANNOTATION_VALUE></ALIGNABLE_ANNOTATION></ANNOTATION>
  </TIER>
  <TIER LINGUISTIC_TYPE_REF="notes" PARENT_REF="spk1" TIER_ID="comments">
    <ANNOTATION><REF_ANNOTATION ANNOTATION_ID="a4" ANNOTATION_REF="a1"><ANNOTATION_VALUE>ignored</ANNOTATION_VALUE></REF_ANNOTATION></ANNOTATION>
  </TIER>
  <LINGUISTIC_TYPE GRAPHIC_REFERENCES="false" LINGUISTIC_TYPE_ID="default-lt" TIME_ALIGNABLE="true"/>
  <LINGUISTIC_TYPE CONSTRAINTS="Symbolic_Association" GRAPHIC_REFERENCES="false" LINGUISTIC_TYPE_ID="notes" TIME_ALIGNABLE="false"/>
</ANNOTATION_DOCUMENT>
"""


def test_plain_elan_file_import():
    ann = elan.loads(PLAIN, conversation_id="plain",
                     tier_modalities={"nods": "gesture"})
    assert ann.conversation.id == "plain" and ann.dialogue_acts == ()
    assert [p.id for p in ann.conversation.participants] == ["Alice", "spk2"]
    assert [m.kind for m in ann.conversation.media] == ["audio"]
    assert ann.conversation.media[0].uri == "file:///tmp/talk.wav" and ann.conversation.media[0].id == "m1"
    # one segment per annotation, ordered by start time; dependent foreign tiers are ignored
    assert [(s.id, s.text) for s in ann.segments] == [("fs1", "Is it open?"), ("fs2", "Yes."), ("fs3", "nod")]
    nod = ann.segment("fs3").components[0]
    assert (nod.participant_id, nod.modality, nod.anchor.start_ms) == ("spk2", "gesture", 1200)
    assert ann.segment("fs2").components[0].modality is Modality.SPEECH
    # ... which makes it ready for annotators
    b = AnnotationBuilder.from_annotation(ann)
    b.act("fs1", "propositionalQuestion")
    assert b.check() == []


def test_plain_import_without_media_and_unaligned_annotations():
    bare = PLAIN.replace('<MEDIA_DESCRIPTOR MEDIA_URL="file:///tmp/talk.wav" MIME_TYPE="audio/x-wav"/>', "")
    ann = elan.loads(bare)
    assert [m.id for m in ann.conversation.media] == ["media"]
    unaligned = PLAIN.replace(' TIME_VALUE="900"', "")
    with pytest.raises(FormatError, match="not time-aligned"):
        elan.loads(unaligned)
    with pytest.raises(FormatError, match="not an ELAN"):
        elan.loads("<foo/>")
    with pytest.raises(FormatError, match="invalid XML"):
        elan.loads("<ANNOTATION_DOCUMENT")


def test_files_and_suffix(tmp_path, ann):
    save_annotation(ann, tmp_path / "x.eaf")
    assert load_annotation(tmp_path / "x.eaf") == ann
    elan.dump(ann, tmp_path / "y.eaf", author="me", date="2026-01-01T00:00:00+00:00")
    text = (tmp_path / "y.eaf").read_text(encoding="utf-8")
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>') and 'AUTHOR="me"' in text
    assert elan.load(tmp_path / "y.eaf") == ann
    assert elan.load(tmp_path / "y.eaf").conversation.id == "c1"      # stored id beats the file name


def test_works_together_with_other_xml_writers_in_one_process(ann):
    from diamlkit.io import diaml_xml
    assert diaml_xml.loads(diaml_xml.dumps(ann)) == ann
    assert elan.loads(elan.dumps(ann)) == ann
    assert "<ANNOTATION_DOCUMENT" in elan.dumps(ann) and "<diaml" not in elan.dumps(ann)
