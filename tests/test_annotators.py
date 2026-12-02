import asyncio

import pytest

from diamlkit import (
    ActProposal, AnnotationBuilder, AnnotationError, Annotator, AsyncAnnotator, aannotate, annotate,
)


@pytest.fixture
def b():
    b = AnnotationBuilder("c1", ["A", "B"])
    b.add_media("m1", "talk.mp4", "video")
    return b


class RulePolicy:
    """Toy policy: '?' -> question; reply to an open question addressed to the speaker."""
    source = "rule"
    name = "toy-policy"

    def __init__(self):
        self.seen = []

    def propose(self, ctx):
        self.seen.append(ctx)
        text = ctx.text() or ""
        speaker = ctx.speakers()[0]
        if text.endswith("?"):
            return [ActProposal("propositionalQuestion", confidence=0.9, rationale="ends with ?")]
        waiting = ctx.open_acts_for(speaker)
        if waiting:
            return [ActProposal("answer", responds_to=waiting[0].act.id, status="accepted")]
        return [ActProposal("inform")]


def test_protocols_are_structural():
    assert isinstance(RulePolicy(), Annotator)

    class A:
        async def propose(self, ctx): return []
    assert isinstance(A(), AsyncAnnotator)


def test_policy_runs_over_unannotated_segments_with_provenance(b):
    b.segment("A", 0, 900, text="Is it open?")
    b.segment("B", 1000, 1200, text="Yes")
    b.segment("A", 1300, 1400, text="Good.")
    policy = RulePolicy()
    res = annotate(b, policy)
    assert res.ok and res.added == ["da1", "da2", "da3"]
    ann = b.build()
    assert ann.act("da1").function == "propositionalQuestion"
    assert ann.act("da2").function == "answer"
    assert [a.id for a in ann.acts_in_segment("fs3")] == ["da3"]
    p1, p2 = ann.act("da1").provenance, ann.act("da2").provenance
    assert (p1.source, p1.annotator, p1.confidence, p1.status) == ("rule", "toy-policy", 0.9, "proposed")
    assert p2.status == "accepted"
    assert [i.code for i in b.check()] == []
    # answer was linked to the question using the context's open acts
    assert [d.antecedent_ids for d in ann.functional_dependences] == [("da1",)]


def test_context_content_and_sequential_visibility(b):
    s1 = b.segment("A", 0, 900, text="Is it open?")
    b.segment("B", 1000, 1200, text="Yes")
    policy = RulePolicy()
    annotate(b, policy)
    first, second = policy.seen
    assert first.segment_ids == (s1,) and first.open_acts == () and first.text() == "Is it open?"
    assert first.taxonomy.edition == "iso24617-2:2012"
    assert [o.act.id for o in second.open_acts] == ["da1"]            # sees the earlier act
    assert [a.id for a in second.recent_acts()] == ["da1"]
    assert second.annotation.act("da1").function == "propositionalQuestion"


def test_default_targets_skip_annotated_segments_and_explicit_targets(b):
    s1 = b.segment("A", 0, 10, text="one")
    s2 = b.segment("B", 20, 30, text="two")
    b.act(s1, "inform")
    res = annotate(b, lambda ctx: [ActProposal("inform")])
    assert res.added == ["da2"] and b.build().act("da2").segment_ids == (s2,)
    res = annotate(b, lambda ctx: [ActProposal("inform")], s1)       # explicit, even if annotated
    assert res.added == ["da3"]
    with pytest.raises(AnnotationError):
        annotate(b, lambda ctx: [], "ghost")


def test_invalid_proposals_are_collected_not_raised(b):
    s = b.segment("A", 0, 10)
    bad = [ActProposal("propositionalQestion", rationale="typo"),
           ActProposal("turnTake", dimension="task"),
           ActProposal("answer", responds_to="ghost"),
           ActProposal("inform")]
    res = annotate(b, lambda ctx: bad)
    assert res.added == ["da1"] and not res.ok
    assert [r.proposal.function for r in res.rejected] == ["propositionalQestion", "turnTake", "answer"]
    assert "did you mean" in res.rejected[0].reason and res.rejected[0].segment_id == s
    assert res.rejected[0].proposal.rationale == "typo"
    assert len(b.build().dialogue_acts) == 1
    with pytest.raises(AnnotationError):
        annotate(b, lambda ctx: [ActProposal("bogus")], s, strict=True)


def test_proposal_fields_and_preassigned_ids(b):
    s1 = b.segment("A", 0, 10)
    s2 = b.segment("B", 20, 30)
    def policy(ctx):
        if ctx.target == s1:
            return [ActProposal("question", id="q1"), ActProposal("autoPositive")]
        return [ActProposal("answer", responds_to="q1", certainty="uncertain", sentiment="warm",
                            addressees="A", others=(), segment_ids=(s2,))]
    res = annotate(b, policy)
    assert res.ok
    act = next(a for a in b.build().dialogue_acts if a.function == "answer")
    assert act.qualifiers.certainty == "uncertain" and act.qualifiers.sentiment == "warm"
    assert b.build().act("q1").function == "question"
    assert [d.antecedent_ids for d in b.build().functional_dependences] == [("q1",)]


def test_explicit_provenance_wins(b):
    from diamlkit import Provenance
    b.segment("A", 0, 10)
    annotate(b, lambda ctx: [ActProposal("inform", provenance=Provenance("human", "tk"))])
    p = b.build().act("da1").provenance
    assert (p.source, p.annotator, p.status) == ("human", "tk", "accepted")


def test_default_provenance_for_plain_function(b):
    b.segment("A", 0, 10)
    annotate(b, lambda ctx: [ActProposal("inform", confidence=0.4)])
    p = b.build().act("da1").provenance
    assert (p.source, p.annotator, p.confidence, p.status) == ("model", None, 0.4, "proposed")


def test_bad_annotators(b):
    b.segment("A", 0, 10)
    with pytest.raises(TypeError, match="propose"):
        annotate(b, 42)
    with pytest.raises(TypeError, match="ActProposal"):
        annotate(b, lambda ctx: ["inform"])
    with pytest.raises(TypeError, match="sequence"):
        annotate(b, lambda ctx: "inform")
    assert b.build().dialogue_acts == ()


def test_annotator_exceptions_propagate_and_keep_earlier_work(b):
    b.segment("A", 0, 10)
    b.segment("B", 20, 30)
    def flaky(ctx):
        if ctx.target == "fs2":
            raise RuntimeError("model down")
        return [ActProposal("inform")]
    with pytest.raises(RuntimeError):
        annotate(b, flaky)
    assert [a.id for a in b.build().dialogue_acts] == ["da1"]
    b.undo()
    assert b.build().dialogue_acts == ()


def test_async_annotators(b):
    b.segment("A", 0, 900, text="Is it open?")
    b.segment("B", 1000, 1200, text="Yes")

    class LLMish:
        name = "llmish"
        async def propose(self, ctx):
            await asyncio.sleep(0)
            return [ActProposal("question" if (ctx.text() or "").endswith("?") else "inform")]

    with pytest.raises(TypeError, match="aannotate"):
        annotate(b, LLMish())
    assert b.build().dialogue_acts == ()
    res = asyncio.run(aannotate(b, LLMish()))
    assert res.added == ["da1", "da2"]
    # sync annotators work under aannotate too
    b.segment("A", 2000, 2100)
    assert asyncio.run(aannotate(b, lambda ctx: [ActProposal("inform")])).added == ["da3"]


def test_builder_annotate_and_review_flow(b):
    s = b.segment("A", 0, 900, text="Is it open?")
    res = b.annotate(RulePolicy(), s)
    aid = res.added[0]
    assert [i.code for i in b.check(for_export=True)] == ["PROPOSED_ACT"]
    b.set_status(aid, "accepted")
    assert b.check(for_export=True) == []
    p = b.build().act(aid).provenance
    assert (p.source, p.annotator, p.confidence, p.status) == ("rule", "toy-policy", 0.9, "accepted")
    b.set_status(aid, "rejected")
    assert b.open_acts() == []                      # rejected acts are ignored
    b.undo()
    assert b.build().act(aid).provenance.status == "accepted"
    with pytest.raises(AnnotationError):
        b.set_status(aid, "maybe")
    with pytest.raises(AnnotationError):
        b.set_status("ghost", "accepted")


def test_set_status_on_act_without_provenance(b):
    s = b.segment("A", 0, 10)
    a = b.act(s, "inform")
    b.set_status(a, "rejected")
    p = b.build().act(a).provenance
    assert (p.source, p.status) == ("human", "rejected")


def test_base_classes():
    from diamlkit import AnnotatorBase, AsyncAnnotatorBase

    with pytest.raises(TypeError):
        AnnotatorBase()                      # abstract

    class Gold(AnnotatorBase):
        source = "human"
        name = "gold"
        def propose(self, ctx):
            return [ActProposal("inform", status="accepted")]

    class AGold(AsyncAnnotatorBase):
        name = "agold"
        async def propose(self, ctx):
            return [ActProposal("inform")]

    assert isinstance(Gold(), Annotator) and isinstance(AGold(), AsyncAnnotator)
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("m", "x.wav", "audio")
    b.segment("A", 0, 10)
    b.segment("B", 20, 30)
    annotate(b, Gold(), "fs1")
    asyncio.run(aannotate(b, AGold(), "fs2"))
    p1, p2 = b.build().act("da1").provenance, b.build().act("da2").provenance
    assert (p1.source, p1.annotator, p1.status) == ("human", "gold", "accepted")
    assert (p2.source, p2.annotator, p2.status) == ("model", "agold", "proposed")
