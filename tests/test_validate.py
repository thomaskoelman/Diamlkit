import dataclasses as dc

import pytest
from helpers import make_annotation

from diamlkit import (
    CharSpan, Component, DialogueAct, FeedbackDependence, FunctionalDependence,
    FunctionalSegment, Media, Modality, Provenance, RhetoricalLink, TimeSpan,
)
from diamlkit.validate import has_errors, validate


def codes(issues):
    return sorted(i.code for i in issues)


def with_act(ann, **changes):
    """Replace fields of act da2 (the confirm)."""
    acts = tuple(dc.replace(a, **changes) if a.id == "da2" else a for a in ann.dialogue_acts)
    return dc.replace(ann, dialogue_acts=acts)


def test_valid_annotation_has_no_issues():
    assert validate(make_annotation()) == []


def test_duplicate_ids():
    ann = make_annotation()
    dup = dc.replace(ann, segments=ann.segments + (ann.segments[0],))
    assert "DUPLICATE_ID" in codes(validate(dup))
    # ids are global: a segment reusing a participant id is also a clash
    clash = dc.replace(ann, segments=(dc.replace(ann.segments[0], id="p1"), ann.segments[1]))
    assert "DUPLICATE_ID" in codes(validate(clash))


def test_unknown_references():
    ann = make_annotation()
    bad = with_act(ann, segment_ids=("nope",), sender_id="ghost", addressee_ids=("p1", "ghost2"))
    c = codes(validate(bad))
    assert c.count("UNKNOWN_SEGMENT") == 1
    assert c.count("UNKNOWN_PARTICIPANT") == 2


def test_no_segment_and_empty_segment():
    ann = make_annotation()
    assert "NO_SEGMENT" in codes(validate(with_act(ann, segment_ids=())))
    empty = dc.replace(ann, segments=(FunctionalSegment("fs1", ()), ann.segments[1]))
    assert "EMPTY_SEGMENT" in codes(validate(empty))


def test_sender_is_addressee_and_not_in_segment():
    ann = make_annotation()
    issues = validate(with_act(ann, addressee_ids=("p2",)))
    assert "SENDER_IS_ADDRESSEE" in codes(issues)
    issues = validate(with_act(ann, sender_id="p1", addressee_ids=("p2",)))
    assert [i.code for i in issues if i.severity == "warning"] == ["SENDER_NOT_IN_SEGMENT"]


def test_taxonomy_checks():
    ann = make_annotation()
    assert "UNKNOWN_FUNCTION" in codes(validate(with_act(ann, function="bogus")))
    assert "UNKNOWN_DIMENSION" in codes(validate(with_act(ann, dimension="bogus")))
    issues = validate(with_act(ann, dimension="task", function="turnTake"))
    assert "FUNCTION_NOT_ALLOWED" in codes(issues)


def test_anchor_checks():
    ann = make_annotation()
    seg = ann.segments[0]

    def with_anchor(anchor):
        s = dc.replace(seg, components=(Component(anchor, Modality.SPEECH, "p1"),))
        return dc.replace(ann, segments=(s, ann.segments[1]))

    assert "BAD_SPAN" in codes(validate(with_anchor(TimeSpan("m1", 500, 500))))
    assert "BAD_SPAN" in codes(validate(with_anchor(TimeSpan("m1", -5, 10))))
    assert "UNKNOWN_MEDIA" in codes(validate(with_anchor(TimeSpan("zzz", 0, 10))))
    assert "ANCHOR_KIND_MISMATCH" in codes(validate(with_anchor(CharSpan("m1", 0, 10))))
    text = dc.replace(ann.conversation, media=(Media("m1", "t.txt", "text"),))
    bad = dc.replace(with_anchor(TimeSpan("m1", 0, 10)), conversation=text)
    assert "ANCHOR_KIND_MISMATCH" in codes(validate(bad))


def test_component_participant_must_exist():
    ann = make_annotation()
    seg = dc.replace(ann.segments[0], components=(Component(TimeSpan("m1", 0, 10), "speech", "ghost"),))
    assert "UNKNOWN_PARTICIPANT" in codes(validate(dc.replace(ann, segments=(seg, ann.segments[1]))))


def test_missing_functional_dependence_is_warning():
    ann = dc.replace(make_annotation(), functional_dependences=())
    issues = validate(ann)
    assert [(i.severity, i.code) for i in issues] == [("warning", "MISSING_FUNCTIONAL_DEPENDENCE")]
    assert not has_errors(issues)


def test_wrong_antecedent_function():
    ann = make_annotation()
    wrong = with_act(ann, function="answer")  # fine: answer -> question
    assert validate(wrong) == []
    # make da1 an inform; the confirm/answer now has a non-question antecedent
    acts = tuple(dc.replace(a, function="inform") if a.id == "da1" else a for a in ann.dialogue_acts)
    issues = validate(dc.replace(ann, dialogue_acts=acts))
    assert [i.code for i in issues] == ["WRONG_ANTECEDENT_FUNCTION"]
    assert has_errors(issues)


def test_dependence_references_and_self_dependence():
    ann = make_annotation()
    deps = (FunctionalDependence("da2", ("da1", "ghost")), FunctionalDependence("da1", ("da1",)))
    c = codes(validate(dc.replace(ann, functional_dependences=deps)))
    assert "UNKNOWN_ACT" in c and "SELF_DEPENDENCE" in c


def test_feedback_dependence():
    ann = make_annotation()
    fb = DialogueAct("da3", ("fs2",), "p2", ("p1",), "autoFeedback", "autoPositive")
    ann = dc.replace(ann, dialogue_acts=ann.dialogue_acts + (fb,))
    issues = validate(ann)
    assert codes(issues) == ["MISSING_FEEDBACK_DEPENDENCE"]
    ok = dc.replace(ann, feedback_dependences=(FeedbackDependence("da3", ("fs1",)),))
    assert validate(ok) == []
    bad = dc.replace(ann, feedback_dependences=(FeedbackDependence("da3", ("ghost",)),))
    assert "UNKNOWN_SEGMENT" in codes(validate(bad))


def test_rhetorical_link_references():
    ann = dc.replace(make_annotation(), rhetorical_links=(RhetoricalLink("elaboration", "da1", "ghost"),))
    assert codes(validate(ann)) == ["UNKNOWN_ACT"]


@pytest.mark.parametrize("for_export,expected", [(False, []), (True, ["PROPOSED_ACT"])])
def test_proposed_acts_only_flagged_for_export(for_export, expected):
    ann = with_act(make_annotation(), provenance=Provenance("model", confidence=0.4, status="proposed"))
    assert codes(validate(ann, for_export=for_export)) == expected


def test_edition_mismatch_warning():
    ann = dc.replace(make_annotation(), taxonomy="custom")
    issues = validate(ann, taxonomy=__import__("diamlkit").Taxonomy.load())
    assert codes(issues) == ["EDITION_MISMATCH"]


def test_issue_str():
    issue = validate(with_act(make_annotation(), function="bogus"))[0]
    assert str(issue).startswith("ERROR UNKNOWN_FUNCTION [da2]")
