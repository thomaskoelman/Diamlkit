import dataclasses as dc
import json

import pytest
from helpers import make_annotation, make_rich_annotation

from diamlkit import (
    FormatError, Modality, load_annotation, save_annotation, validate,
)
from diamlkit.io import diaml_xml, json_io

FORMATS = [("json", json_io), ("xml", diaml_xml)]


@pytest.mark.parametrize("make", [make_annotation, make_rich_annotation])
@pytest.mark.parametrize("name,mod", FORMATS)
def test_round_trip(name, mod, make):
    ann = make()
    again = mod.loads(mod.dumps(ann))
    assert again == ann
    assert mod.dumps(again) == mod.dumps(ann)  # stable output


def test_rich_annotation_is_valid_and_survives_round_trip():
    assert not [i for i in validate(make_rich_annotation()) if i.severity == "error"]
    for _, mod in FORMATS:
        again = mod.loads(mod.dumps(make_rich_annotation()))
        assert not [i for i in validate(again) if i.severity == "error"]


def test_json_to_xml_to_json():
    ann = make_rich_annotation()
    assert json_io.loads(json_io.dumps(diaml_xml.loads(diaml_xml.dumps(ann)))) == ann


def test_modality_types_preserved():
    ann = diaml_xml.loads(diaml_xml.dumps(make_rich_annotation()))
    mods = [c.modality for c in ann.segment("fs2").components]
    assert mods[0] is Modality.SPEECH and mods[1] == "head-nod"
    assert not isinstance(mods[1], Modality)


def test_json_shape():
    d = json.loads(json_io.dumps(make_rich_annotation()))
    assert d["format"] == "diamlkit-json" and d["version"] == 1
    act = d["dialogue_acts"][1]
    assert act["qualifiers"] == {"certainty": "uncertain", "conditionality": "conditional",
                                 "sentiment": "hesitant"}
    assert act["provenance"]["status"] == "proposed"
    assert "other_participant_ids" not in d["dialogue_acts"][0]  # empty omitted
    assert d["segments"][2]["components"][0]["anchor"]["type"] == "char"


def test_xml_shape():
    xml = diaml_xml.dumps(make_rich_annotation())
    assert 'communicativeFunction="propositionalQuestion"' in xml
    assert 'target="#fs2 #fs3"' in xml
    assert 'addressee="#p2 #p3"' in xml
    assert '<functionalDependence dact="#da2" functionalAntecedent="#da1"' in xml
    assert 'rhetoRel="explanation"' in xml and 'rhetoAntecedent="#da1"' in xml
    assert 'xml:id="da1"' in xml
    assert "dk:conversation" in xml


@pytest.mark.parametrize("name,mod", FORMATS)
def test_files_and_suffix_dispatch(tmp_path, name, mod):
    ann = make_rich_annotation()
    for suffix in ([".json"] if name == "json" else [".xml", ".diaml"]):
        path = tmp_path / f"a{suffix}"
        save_annotation(ann, path)
        assert load_annotation(path) == ann
    mod.dump(ann, tmp_path / "direct")
    assert mod.load(tmp_path / "direct") == ann


def test_unknown_suffix(tmp_path):
    with pytest.raises(FormatError):
        save_annotation(make_annotation(), tmp_path / "a.txt")
    with pytest.raises(FormatError):
        load_annotation(tmp_path / "a.txt")


# -- JSON errors ------------------------------------------------------------


def good_json() -> dict:
    return json.loads(json_io.dumps(make_annotation()))


def test_json_errors():
    with pytest.raises(FormatError, match="invalid JSON"):
        json_io.loads("{nope")
    with pytest.raises(FormatError, match="top level"):
        json_io.loads("[]")
    d = good_json(); d["format"] = "other"
    with pytest.raises(FormatError, match="not a"):
        json_io.from_dict(d)
    d = good_json(); d["version"] = 99
    with pytest.raises(FormatError, match="version"):
        json_io.from_dict(d)
    d = good_json(); del d["dialogue_acts"][0]["function"]
    with pytest.raises(FormatError, match="function"):
        json_io.from_dict(d)
    d = good_json(); d["segments"][0]["components"][0]["anchor"]["type"] = "weird"
    with pytest.raises(FormatError, match="anchor type"):
        json_io.from_dict(d)
    d = good_json(); d["segments"][0]["components"][0]["anchor"]["start_ms"] = "0"
    with pytest.raises(FormatError, match="integer"):
        json_io.from_dict(d)
    d = good_json(); d["segments"] = {"not": "a list"}
    with pytest.raises(FormatError, match="list"):
        json_io.from_dict(d)


# -- XML errors -------------------------------------------------------------


def test_xml_errors():
    with pytest.raises(FormatError, match="invalid XML"):
        diaml_xml.loads("<diaml")
    with pytest.raises(FormatError, match="root element"):
        diaml_xml.loads("<foo/>")
    ns = 'xmlns="http://www.iso.org/diaml/"'
    with pytest.raises(FormatError, match="conversation"):
        diaml_xml.loads(f"<diaml {ns}/>")

    good = diaml_xml.dumps(make_annotation())
    with pytest.raises(FormatError, match="bad reference"):
        diaml_xml.loads(good.replace('sender="#p1"', 'sender="p1"', 1))
    with pytest.raises(FormatError, match="missing attribute"):
        diaml_xml.loads(good.replace(' dimension="task"', "", 1))
    with pytest.raises(FormatError, match="integer"):
        diaml_xml.loads(good.replace('startMs="0"', 'startMs="zero"', 1))


@pytest.mark.parametrize("bad_id", ["has space", "1starts-with-digit", "a:b", ""])
def test_xml_rejects_unwritable_ids(bad_id):
    ann = make_annotation()
    seg = dc.replace(ann.segments[0], id=bad_id)
    ann = dc.replace(ann, segments=(seg, ann.segments[1]))
    with pytest.raises(FormatError):
        diaml_xml.dumps(ann)
    json_io.loads(json_io.dumps(ann))  # JSON has no such restriction


def test_special_characters_round_trip():
    ann = make_annotation()
    p = dc.replace(ann.conversation.participants[0], name='Zoë <"&"> O\'Neil')
    conv = dc.replace(ann.conversation, participants=(p, ann.conversation.participants[1]))
    ann = dc.replace(ann, conversation=conv)
    assert diaml_xml.loads(diaml_xml.dumps(ann)) == ann
    assert json_io.loads(json_io.dumps(ann)) == ann
