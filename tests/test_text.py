import dataclasses as dc

import pytest
from helpers import make_rich_annotation

from diamlkit import (
    AnnotationBuilder, AnnotationError, format_annotation, load_annotation, query, save_annotation,
    to_csv, to_records,
)
from diamlkit.io import diaml_xml, json_io


def with_texts(ann, texts):
    segs = tuple(dc.replace(s, text=texts.get(s.id, s.text)) for s in ann.segments)
    return dc.replace(ann, segments=segs)


NASTY = 'Zoë said: "a < b & c > d"\n\tand a second line   with  spaces'


@pytest.mark.parametrize("mod", [json_io, diaml_xml])
def test_text_round_trips(mod):
    ann = with_texts(make_rich_annotation(), {"fs1": "Is it open?", "fs2": NASTY, "fs3": ""})
    again = mod.loads(mod.dumps(ann))
    assert again == ann
    assert again.segment("fs1").text == "Is it open?"
    assert again.segment("fs2").text == NASTY
    assert again.segment("fs3").text == ""          # empty is not None


@pytest.mark.parametrize("mod", [json_io, diaml_xml])
def test_missing_text_stays_none(mod):
    again = mod.loads(mod.dumps(make_rich_annotation()))
    assert all(s.text is None for s in again.segments)


def test_json_rejects_non_string_text():
    ann = with_texts(make_rich_annotation(), {"fs1": "x"})
    d = json_io.to_dict(ann)
    d["segments"][0]["text"] = 5
    with pytest.raises(Exception, match="text"):
        json_io.from_dict(d)


def test_builder_text_flow_and_undo():
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("m1", "a.wav", "audio")
    s1 = b.segment("A", 0, 900, text="Is it open?")
    s2 = b.segment("B", 1000, 1200)
    assert b.build().segment(s2).text is None
    b.set_text(s2, "Yes")
    b.act(s1, "propositionalQuestion")
    b.act(s2, "confirm", responds_to="da1")
    assert 'fs1  A speech 0-900ms  "Is it open?"' in str(b).splitlines()
    assert 'fs2  B speech 1000-1200ms  "Yes"' in str(b)
    b.undo(); b.undo()                      # acts
    b.undo()                                # set_text
    assert b.build().segment(s2).text is None
    b.set_text(s1, None)
    assert b.build().segment(s1).text is None
    with pytest.raises(AnnotationError):
        b.set_text("nope", "x")


def test_text_segment_and_add_segment_text():
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("t", "chat.txt", "text")
    s = b.text_segment("A", 0, 12, text="hello there")
    m = b.add_segment([b.char_component("B", 13, 20)], text="hi")
    assert [b.build().segment(i).text for i in (s, m)] == ["hello there", "hi"]


def test_records_use_segment_text_with_override():
    ann = with_texts(make_rich_annotation(), {"fs1": "Hello?", "fs2": "Yes", "fs3": "ok"})
    rows = to_records(ann)
    assert rows[0]["text"] == "Hello?" and rows[3]["text"] == "Yes ok"      # da4 = fs2 + fs3
    over = to_records(ann, text={"fs1": "OVERRIDE"})
    assert over[0]["text"] == "OVERRIDE" and over[1]["text"] == "Yes"        # falls back per segment
    assert to_records(make_rich_annotation())[0]["text"] is None


def test_csv_with_segment_text(tmp_path):
    import csv
    ann = with_texts(make_rich_annotation(), {"fs1": "Hello, \"world\"\nnext"})
    to_csv(ann, tmp_path / "a.csv")
    with (tmp_path / "a.csv").open(newline="", encoding="utf-8") as f:
        assert list(csv.DictReader(f))[0]["text"] == 'Hello, "world"\nnext'


def test_query_by_text():
    ann = with_texts(make_rich_annotation(), {"fs1": "Is the shop OPEN today?", "fs2": "Yes"})
    assert query.act_text(ann, ann.act("da1")) == "Is the shop OPEN today?"
    assert query.act_text(ann, ann.act("da4")) == "Yes"                      # fs3 has no text
    assert query.act_text(make_rich_annotation(), ann.act("da1")) is None
    assert [a.id for a in query.find_acts(ann, text_contains="open")] == ["da1"]
    assert [a.id for a in query.find_acts(ann, text_contains="yes", sender="p2")] == ["da2", "da3", "da4"]
    assert query.find_acts(ann, text_contains="zzz") == []


def test_files_keep_text(tmp_path):
    ann = with_texts(make_rich_annotation(), {"fs1": "hi"})
    for name in ("a.json", "a.xml"):
        save_annotation(ann, tmp_path / name)
        assert load_annotation(tmp_path / name).segment("fs1").text == "hi"
    assert format_annotation(ann).count('"hi"') == 1
