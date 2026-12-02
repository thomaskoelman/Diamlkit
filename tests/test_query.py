import csv

import pytest
from helpers import make_rich_annotation

from diamlkit import (
    AnnotationBuilder, Modality, Provenance, query, to_component_records, to_csv, to_records,
)


@pytest.fixture
def b():
    b = AnnotationBuilder("c1", ["A", "B", "C"])
    b.add_media("m1", "talk.mp4", "video")
    return b


def ids(acts):
    return [a.id for a in acts]


def test_open_acts_lifecycle(b):
    s1 = b.segment("A", 0, 900)
    q = b.act(s1, "propositionalQuestion", addressees="B")
    g = b.act(b.segment("A", 1000, 1100), "initialGreeting")
    inform = b.act(b.segment("A", 1200, 1300), "inform")
    open_ = {o.act.id: o for o in b.open_acts()}
    assert set(open_) == {q, g}                       # an inform invites nothing
    assert set(open_[q].expected) == {"answer", "confirm", "disconfirm"}
    assert open_[g].expected == ("returnGreeting",)
    assert inform not in open_

    b.act(b.segment("B", 1400, 1500), "confirm", responds_to=q)
    assert {o.act.id for o in b.open_acts()} == {g}


def test_open_acts_addressee_filter(b):
    s = b.segment("A", 0, 900)
    only_b = b.act(s, "request", addressees="B")
    both = b.act(s, "question", addressees=["B", "C"])
    assert {o.act.id for o in b.open_acts(addressee="C")} == {both}
    assert {o.act.id for o in b.open_acts(addressee="B")} == {only_b, both}
    assert {o.act.id for o in b.open_acts(addressee="A")} == set()
    assert "acceptRequest" in next(o for o in b.open_acts() if o.act.id == only_b).expected


def test_rejected_acts_do_not_count(b):
    rej = Provenance("model", status="rejected")
    q = b.act(b.segment("A", 0, 9), "question", provenance=rej)
    assert b.open_acts() == []                         # rejected question is ignored
    q2 = b.act(b.segment("A", 10, 19), "question")
    b.act(b.segment("B", 20, 29), "answer", responds_to=q2, provenance=rej)
    assert [o.act.id for o in b.open_acts()] == [q2]   # rejected answer does not close it
    assert q not in [o.act.id for o in b.open_acts()]


def test_find_acts(b):
    s_a = b.segment("A", 0, 900)
    s_b = b.add_segment([b.time_component("B", 1000, 1400),
                         b.time_component("B", 1050, 1300, modality=Modality.GESTURE)])
    q = b.act(s_a, "propositionalQuestion")
    c = b.act(s_b, "confirm", responds_to=q)
    fb = b.act(s_b, "autoPositive")
    f = lambda **kw: ids(b.find_acts(**kw))  # noqa: E731
    assert f(sender="B") == [c, fb]
    assert f(addressee="B") == [q]
    assert f(dimension="autoFeedback") == [fb]
    assert f(function="answer") == [c]                       # subtype match
    assert f(function="answer", include_subtypes=False) == []
    assert f(function="confirm", include_subtypes=False) == [c]
    assert f(segment=s_b) == [c, fb]
    assert f(modality="gesture") == [c, fb]
    assert f(modality=Modality.SPEECH, sender="A") == [q]
    assert f(sender="B", function="inform") == [c]            # confirm is_a inform
    assert f(status="accepted") == [q, c, fb]
    assert f(status="proposed") == []


def test_timeline_and_last_act(b):
    late = b.act(b.segment("A", 5000, 5100), "inform")
    early = b.act(b.segment("B", 100, 200), "inform")
    ann = b.build()
    assert ids(query.timeline(ann)) == [early, late]
    assert query.last_act(ann).id == late
    assert query.last_act(AnnotationBuilder("e", ["A"]).build()) is None
    assert query.act_time_range(ann, ann.act(early)) == (100, 200)


def test_relations(b):
    s1, s2 = b.segment("A", 0, 10), b.segment("B", 20, 30)
    q = b.act(s1, "question")
    a = b.act(s2, "answer", responds_to=q)
    fb = b.act(b.segment("B", 40, 50), "autoPositive", feedback_on=s1)
    ann = b.build()
    assert ids(query.responses(ann, q)) == [a]
    assert ids(query.antecedents(ann, a)) == [q]
    assert query.responses(ann, a) == [] and query.antecedents(ann, q) == []
    assert ids(query.feedback_on(ann, s1)) == [fb]
    assert ids(query.acts_of(ann, [s1, s2])) == [q, a]


def test_counts():
    ann = make_rich_annotation()
    assert query.count_acts(ann, "dimension") == {"task": 2, "autoFeedback": 1, "turnManagement": 1}
    assert query.count_acts(ann)["answer"] == 1
    assert query.count_acts(ann, "sender") == {"p1": 1, "p2": 3}
    assert query.count_acts(ann, "status") == {"accepted": 3, "proposed": 1}
    assert query.count_modalities(ann) == {"speech": 3, "head-nod": 1, "text": 1}
    with pytest.raises(ValueError):
        query.count_acts(ann, "nonsense")


def test_to_records():
    ann = make_rich_annotation()
    rows = to_records(ann)
    assert [r["act_id"] for r in rows] == ["da1", "da2", "da3", "da4"]
    da2 = rows[1]
    assert da2["function"] == "answer" and da2["responds_to"] == ["da1"]
    assert (da2["start_ms"], da2["end_ms"]) == (1000, 1900)
    assert da2["modalities"] == ["head-nod", "speech"]
    assert (da2["certainty"], da2["status"], da2["confidence"]) == ("uncertain", "proposed", 0.75)
    assert rows[2]["feedback_on"] == ["fs1", "fs3"] and rows[2]["other_participants"] == ["p3"]
    assert rows[3]["segment_ids"] == ["fs2", "fs3"] and rows[3]["start_ms"] == 1000
    assert rows[0]["text"] is None and rows[0]["status"] == "accepted"


def test_to_records_text_and_flat():
    ann = make_rich_annotation()
    by_map = to_records(ann, text={"fs1": "Hello?", "fs2": "Yes", "fs3": "ok"}, flat=True)
    assert by_map[0]["text"] == "Hello?" and by_map[3]["text"] == "Yes ok"
    assert by_map[0]["addressees"] == "p2;p3"
    by_fn = to_records(ann, text=lambda sid: {"fs1": "Hi"}.get(sid))
    assert by_fn[0]["text"] == "Hi" and by_fn[1]["text"] is None


def test_component_records_and_csv(tmp_path):
    ann = make_rich_annotation()
    comps = to_component_records(ann)
    assert len(comps) == 5
    nod = next(c for c in comps if c["modality"] == "head-nod")
    assert (nod["segment_id"], nod["start_ms"], nod["end_ms"], nod["char_start"]) == ("fs2", 1100, 1400, None)
    chars = next(c for c in comps if c["segment_id"] == "fs3")
    assert (chars["char_start"], chars["char_end"], chars["start_ms"]) == (10, 42, None)

    path = tmp_path / "acts.csv"
    to_csv(ann, path, text={"fs1": "Hello, world"})
    with path.open(newline="", encoding="utf-8") as f:
        back = list(csv.DictReader(f))
    assert len(back) == 4 and back[0]["text"] == "Hello, world"
    assert back[3]["segment_ids"] == "fs2;fs3" and back[1]["start_ms"] == "1000"
    to_csv(ann, tmp_path / "comps.csv", components=True)
    with (tmp_path / "comps.csv").open(newline="", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 5


def test_builder_to_records(b):
    b.act(b.segment("A", 0, 10), "inform")
    assert b.to_records()[0]["sender"] == "A"
