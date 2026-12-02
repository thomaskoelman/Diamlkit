import pytest
from helpers import make_rich_annotation

from diamlkit import (
    Annotation, AnnotationBuilder, AnnotationError, Media, Modality, Provenance,
    format_annotation, load_annotation, validate,
)


@pytest.fixture
def b():
    b = AnnotationBuilder("c1", ["A", "B"], language="en")
    b.add_media("m1", "talk.mp4", "video")
    return b


def errors(issues):
    return [i for i in issues if i.severity == "error"]


def test_incremental_flow(b):
    assert b.build().segments == () and b.build().dialogue_acts == ()
    s1 = b.segment("A", 0, 900)
    q = b.act(s1, "propositionalQuestion")
    s2 = b.segment("B", 1000, 1400)
    a = b.act(s2, "confirm", responds_to=q, certainty="uncertain")
    assert (s1, q, s2, a) == ("fs1", "da1", "fs2", "da2")
    ann = b.build()
    assert isinstance(ann, Annotation)
    act = ann.act("da2")
    assert (act.sender_id, act.addressee_ids, act.dimension) == ("B", ("A",), "task")
    assert act.qualifiers.certainty == "uncertain"
    assert b.check() == []
    assert validate(ann) == []


def test_build_is_a_snapshot(b):
    before = b.build()
    b.segment("A", 0, 10)
    assert before.segments == () and len(b.build().segments) == 1


def test_dimension_defaults_and_multifunctionality(b):
    s = b.segment("B", 1000, 1500)
    d1 = b.act(s, "inform")
    d2 = b.act(s, "autoPositive", feedback_on=[])  # dimension inferred
    d3 = b.act(s, "inform", dimension="autoFeedback")
    ann = b.build()
    assert ann.act(d1).dimension == "task"
    assert ann.act(d2).dimension == "autoFeedback"
    assert ann.act(d3).dimension == "autoFeedback"
    assert len(ann.acts_in_segment(s)) == 3


def test_multimodal_segment_and_text_segment(b):
    c1 = b.time_component("B", 1000, 1500)
    c2 = b.time_component("B", 1100, 1400, modality="head-nod")
    s = b.add_segment([c1, c2])
    assert [c.modality for c in b.build().segment(s).components] == [Modality.SPEECH, "head-nod"]
    t = AnnotationBuilder("t", ["A", "B"])
    t.add_media("txt", "chat.txt", "text")
    ts = t.text_segment("A", 0, 20)
    t.act(ts, "request")
    assert t.check() == []


def test_feedback_and_rhetorical_and_link(b):
    s1 = b.segment("A", 0, 900)
    s2 = b.segment("B", 1000, 1200)
    q = b.act(s1, "question")
    fb = b.act(s2, "autoPositive")
    assert [i.code for i in b.check()] == ["MISSING_FEEDBACK_DEPENDENCE"]
    b.link(fb, feedback_on=s1)
    ans = b.act(b.segment("B", 1300, 1500), "answer")
    assert "MISSING_FUNCTIONAL_DEPENDENCE" in [i.code for i in b.check()]
    b.link(ans, responds_to=q)
    b.rhetorical("explanation", q, ans)
    assert b.check() == []
    assert "feedback on fs1" in str(b) and "responds to da1" in str(b)


def test_undo(b):
    s = b.segment("A", 0, 100)
    b.act(s, "inform")
    b.undo()
    assert b.build().dialogue_acts == () and len(b.build().segments) == 1
    b.undo()
    assert b.build().segments == ()
    b.undo()  # media added by the fixture; constructor setup is not undoable
    assert b.build().conversation.media == ()
    with pytest.raises(AnnotationError):
        b.undo()


def test_rejected_operations_change_nothing(b):
    s = b.segment("A", 0, 900)
    q = b.act(s, "inform")
    before = b.build()
    bad_calls = [
        lambda: b.act("nope", "inform"),
        lambda: b.act(s, "propositionalQestion"),
        lambda: b.act(s, "turnTake", dimension="task"),
        lambda: b.act(s, "inform", dimension="bogus"),
        lambda: b.act(s, "inform", sender="ghost"),
        lambda: b.act(s, "inform", addressees=["A"]),
        lambda: b.act(s, "inform", certainty="maybe"),
        lambda: b.act(s, "answer", responds_to=q),          # q is an inform, not a question
        lambda: b.act(s, "answer", responds_to="ghost"),
        lambda: b.act(s, "inform", feedback_on="ghost"),
        lambda: b.act(s, "inform", id="fs1"),               # id clash
        lambda: b.segment("ghost", 0, 10),
        lambda: b.segment("A", 10, 10),
        lambda: b.segment("A", 0, 10, media="ghost"),
        lambda: b.add_segment([]),
        lambda: b.rhetorical("x", "da1", "ghost"),
        lambda: b.add_participant("A"),
        lambda: b.add_media("m2", "x", "film"),
    ]
    for call in bad_calls:
        with pytest.raises(AnnotationError):
            call()
    assert b.build() == before
    with pytest.raises(AnnotationError, match="did you mean.*propositionalQuestion"):
        b.act(s, "propositionalQestion")


def test_sender_and_media_inference_errors():
    b = AnnotationBuilder("c", ["A", "B"])
    with pytest.raises(AnnotationError, match="media"):
        b.segment("A", 0, 10)                     # no media at all
    b.add_media("m1", "a.mp4", "video")
    b.add_media("m2", "b.mp4", "video")
    with pytest.raises(AnnotationError, match="several"):
        b.segment("A", 0, 10)                     # ambiguous media
    s = b.add_segment([b.time_component("A", 0, 10, media="m1"),
                       b.time_component("B", 0, 10, media="m1")])
    with pytest.raises(AnnotationError, match="sender"):
        b.act(s, "inform")                        # two producers
    assert b.act(s, "inform", sender="A") == "da1"


def test_remove_act_cleans_relations(b):
    s1, s2 = b.segment("A", 0, 100), b.segment("B", 200, 300)
    q = b.act(s1, "question")
    a = b.act(s2, "answer", responds_to=q)
    b.rhetorical("elaboration", q, a)
    b.remove_act(q)
    ann = b.build()
    assert [x.id for x in ann.dialogue_acts] == [a]
    assert ann.functional_dependences == () and ann.rhetorical_links == ()


def test_remove_segment(b):
    s1, s2 = b.segment("A", 0, 100), b.segment("B", 200, 300)
    multi = b.act([s1, s2], "inform", sender="A", addressees="B")
    only = b.act(s2, "autoPositive", feedback_on=s1)
    with pytest.raises(AnnotationError, match="cascade"):
        b.remove_segment(s2)
    b.remove_segment(s2, cascade=True)
    ann = b.build()
    assert ann.act(multi).segment_ids == (s1,)
    assert [x.id for x in ann.dialogue_acts] == [multi]
    assert ann.feedback_dependences == ()
    assert [s.id for s in ann.segments] == [s1]
    assert not errors(b.check())


def test_from_annotation_continues_session():
    ann = make_rich_annotation()
    b = AnnotationBuilder.from_annotation(ann)
    assert b.build() == ann
    s = b.segment("p1", 2000, 2100, media="m1")
    assert s == "fs4"
    assert b.act(s, "inform") == "da5"
    assert len(b.build().dialogue_acts) == 5


def test_provenance_and_save(tmp_path, b):
    s = b.segment("A", 0, 100)
    b.act(s, "inform", provenance=Provenance("model", confidence=0.5, status="proposed"))
    assert any(i.code == "PROPOSED_ACT" for i in b.check(for_export=True))
    assert "<proposed>" in str(b)
    for name in ("x.json", "x.xml"):
        b.save(tmp_path / name)
        assert load_annotation(tmp_path / name) == b.build()


def test_show_output(b):
    s1 = b.segment("A", 0, 900)
    b.act(s1, "propositionalQuestion")
    s2 = b.add_segment([b.time_component("B", 1000, 1400),
                        b.time_component("B", 1050, 1300, modality=Modality.GESTURE)])
    b.act(s2, "confirm", responds_to="da1")
    out = str(b).splitlines()
    assert out[0] == "Conversation c1 (en) - participants: A, B"
    assert out[1] == "fs1  A speech 0-900ms"
    assert out[2] == "  da1  A -> B  task/propositionalQuestion"
    assert out[3] == "fs2  B speech 1000-1400ms + B gesture 1050-1300ms"
    assert out[4] == "  da2  B -> A  task/confirm  responds to da1"
    assert format_annotation(b.build()) == str(b)


def test_media_object_argument():
    b = AnnotationBuilder("c", ["A", "B"], media=[Media("m1", "a.wav", "audio")])
    assert b.segment("A", 0, 10) == "fs1"
