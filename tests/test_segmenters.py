import asyncio

import pytest

from diamlkit import (
    ActProposal, AnnotationBuilder, AnnotationError, AsyncSegmenter, ComponentProposal,
    Modality, RawTurn, SegmentProposal, Segmenter, SegmenterBase, SentenceSegmenter,
    aprocess, asegment, process, segment,
)


@pytest.fixture
def b():
    b = AnnotationBuilder("c1", ["A", "B"])
    b.add_media("m1", "talk.mp4", "video")
    return b


def test_proposal_validation():
    with pytest.raises(ValueError):
        SegmentProposal(())
    with pytest.raises(ValueError):
        ComponentProposal("A")                                  # no span
    with pytest.raises(ValueError):
        ComponentProposal("A", start_ms=0)                      # half a span
    with pytest.raises(ValueError):
        ComponentProposal("A", start_ms=0, end_ms=1, char_start=0, char_end=1)   # both
    p = SegmentProposal.speech("A", 0, 10, "hi")
    assert p.components[0].modality is Modality.SPEECH and p.text == "hi"
    assert SegmentProposal.chars("A", 0, 5).components[0].char_end == 5


def test_segment_adds_valid_and_reports_invalid(b):
    class Mixed(SegmenterBase):
        name = "mixed"
        def propose(self, ctx):
            assert ctx.raw == "raw!" and ctx.participants == ("A", "B")
            return [SegmentProposal.speech("A", 0, 900, "one"),
                    SegmentProposal.speech("ghost", 0, 10),             # unknown participant
                    SegmentProposal.speech("A", 50, 50),                # empty span
                    SegmentProposal.speech("A", 0, 10, media="nope"),   # unknown media
                    SegmentProposal(                                    # multimodal, preset id
                        (ComponentProposal("B", start_ms=1000, end_ms=1500),
                         ComponentProposal("B", "gesture", start_ms=1100, end_ms=1400)),
                        text="two", id="mine")]
    res = segment(b, Mixed(), "raw!")
    assert res.added == ["fs1", "mine"] and not res.ok
    assert len(res.rejected) == 3 and "ghost" in res.rejected[0].reason
    ann = b.build()
    assert [s.text for s in ann.segments] == ["one", "two"]
    assert [c.modality for c in ann.segment("mine").components] == [Modality.SPEECH, Modality.GESTURE]
    with pytest.raises(AnnotationError):
        segment(b, lambda ctx: [SegmentProposal.speech("ghost", 0, 10)], strict=True)


def test_function_and_protocol_segmenters(b):
    res = segment(b, lambda ctx: [SegmentProposal.speech("A", 0, 10)])
    assert res.added == ["fs1"]

    class Duck:
        def propose(self, ctx): return []
    assert isinstance(Duck(), Segmenter)
    assert segment(b, Duck()).ok


def test_bad_segmenters(b):
    with pytest.raises(TypeError, match="propose"):
        segment(b, 3)
    with pytest.raises(TypeError, match="SegmentProposal"):
        segment(b, lambda ctx: ["x"])
    with pytest.raises(TypeError, match="sequence"):
        segment(b, lambda ctx: "x")
    assert b.build().segments == ()


def test_async_segmenter(b):
    class Slow:
        async def propose(self, ctx):
            await asyncio.sleep(0)
            return [SegmentProposal.speech("A", 0, 10, "hi")]
    assert isinstance(Slow(), AsyncSegmenter)
    with pytest.raises(TypeError, match="asegment"):
        segment(b, Slow())
    assert b.build().segments == ()
    assert asyncio.run(asegment(b, Slow())).added == ["fs1"]
    assert asyncio.run(asegment(b, lambda ctx: [SegmentProposal.speech("B", 20, 30)])).added == ["fs2"]


def test_sentence_segmenter_by_time(b):
    turn = RawTurn("B", "Well. Yes, that's open! But only until five?", start_ms=1000, end_ms=2000)
    res = segment(b, SentenceSegmenter(), turn)
    assert res.ok and len(res.added) == 3
    segs = b.build().segments
    assert [s.text for s in segs] == ["Well.", "Yes, that's open!", "But only until five?"]
    spans = [(s.components[0].anchor.start_ms, s.components[0].anchor.end_ms) for s in segs]
    assert spans[0][0] == 1000 and spans[-1][1] == 2000
    assert all(a[1] <= b_[0] + 1 for a, b_ in zip(spans, spans[1:], strict=False)) and all(s < e for s, e in spans)


def test_sentence_segmenter_by_chars():
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("t", "chat.txt", "text")
    turn = RawTurn("A", "  Hi there.  How are you?", char_offset=100)
    segment(b, SentenceSegmenter(), turn)
    segs = b.build().segments
    assert [(s.text, s.components[0].anchor.start, s.components[0].anchor.end) for s in segs] == [
        ("Hi there.", 102, 111), ("How are you?", 113, 125)]
    with pytest.raises(TypeError):
        segment(b, SentenceSegmenter(), "not a turn")
    with pytest.raises(ValueError):
        segment(b, SentenceSegmenter(), RawTurn("A", "x"))


class Labeller:
    source, name = "rule", "labeller"
    def propose(self, ctx):
        text = ctx.text() or ""
        return [ActProposal("propositionalQuestion" if text.endswith("?") else "inform")]


def test_process_annotates_only_new_segments(b):
    old = b.segment("A", 0, 10, text="old")                    # stays unannotated
    res = process(b, SentenceSegmenter(), Labeller(),
                  RawTurn("B", "Is it open? Yes.", start_ms=100, end_ms=500))
    assert res.ok and len(res.segments.added) == 2 and len(res.annotations.added) == 2
    ann = b.build()
    assert [a.function for a in ann.dialogue_acts] == ["propositionalQuestion", "inform"]
    assert ann.acts_in_segment(old) == ()
    # without an annotator it only segments
    res = process(b, SentenceSegmenter(), None, RawTurn("A", "Ok.", start_ms=600, end_ms=700))
    assert len(res.segments.added) == 1 and res.annotations.added == []


def test_aprocess(b):
    class ASeg:
        async def propose(self, ctx): return [SegmentProposal.speech("A", 0, 10, "Fine.")]
    class AAnn:
        async def propose(self, ctx): return [ActProposal("inform")]
    res = asyncio.run(aprocess(b, ASeg(), AAnn()))
    assert res.ok and b.build().dialogue_acts[0].segment_ids == ("fs1",)
