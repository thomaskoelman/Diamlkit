import json

import pytest

from diamlkit import (
    ActProposal, AnnotationBuilder, SentenceSegmenter, load_annotation, validate,
)
from diamlkit.repl import InteractiveSession


def scripted(lines):
    it = iter(lines)

    def read(prompt):
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None
    return read


def run(builder, lines, path=None, **kw):
    out = []
    s = InteractiveSession(builder, path=path, read=scripted(lines), write=out.append, **kw)
    s.run()
    return s, "\n".join(out)


@pytest.fixture
def b():
    return AnnotationBuilder("shop", ["customer", "clerk"])


def test_human_flow_text_mode(tmp_path, b):
    path = tmp_path / "shop.json"
    s, out = run(b, [
        "customer: Hello!", "initialGreeting", "",
        "clerk: Hi there.", "returnGreeting", "",
        "customer: Is it open?", "propositionalQuestion", "",
        "clerk: Yes.", "confirm cert=uncertain", "stalling", "",
        ":quit"], path=path, annotator_name="tk")
    ann = load_annotation(path)
    assert [a.function for a in ann.dialogue_acts] == [
        "initialGreeting", "returnGreeting", "propositionalQuestion", "confirm", "stalling"]
    assert [d.antecedent_ids for d in ann.functional_dependences] == [("da1",), ("da3",)]   # auto-linked
    assert "(linked to da1" in out and "awaiting your response: da1 initialGreeting" in out
    assert ann.act("da4").qualifiers.certainty == "uncertain"
    p = ann.act("da1").provenance
    assert (p.source, p.annotator, p.status) == ("human", "tk", "accepted")
    assert [i for i in validate(ann) if i.severity == "error"] == []
    # transcript sidecar and char spans agree
    text = (tmp_path / "shop.txt").read_text(encoding="utf-8")
    assert text == "Hello!\nHi there.\nIs it open?\nYes.\n"
    for seg in ann.segments:
        a = seg.components[0].anchor
        assert text[a.start:a.end] == seg.text
    assert ann.conversation.media[0].kind == "text" and s.mode == "text"


def test_input_errors_do_not_break_the_session(tmp_path, b):
    s, out = run(b, [
        "nonsense", "ghost: hi", "customer@0-10: hi",           # bad line / participant / '@' in text mode
        "customer: Is it open?", "bogus", "inform foo", "inform dim=nope", "turnTake dim=task",
        "inform", "", ":nothing", ":act fs9 inform", ":act", ":text", ":accept", ":reject nope", ":remove zz",
    ], path=tmp_path / "x.json")
    for expected in ("expected '<participant>: <text>'", "unknown participant 'ghost'",
                     "leave out '@start-end'", "unknown communicative function 'bogus'",
                     "bad option 'foo'", "unknown dimension 'nope'", "not allowed in dimension",
                     "unknown command ':nothing'", "unknown segment 'fs9'", "usage:", "unknown act or segment 'zz'"):
        assert expected in out, expected
    assert len(b.build().dialogue_acts) == 1


def test_time_mode(tmp_path):
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("v", "talk.mp4", "video")
    s, out = run(b, ["A: no times", "A@100-200: Is it open?", "question", "", "B@300-400: Yes.", "confirm", ""],
                 path=tmp_path / "t.json")
    assert s.mode == "time" and "time mode: write" in out
    ann = b.build()
    assert [(x.components[0].anchor.start_ms, x.components[0].anchor.end_ms) for x in ann.segments] == [(100, 200), (300, 400)]
    assert ann.dialogue_acts[1].function == "confirm"
    assert not (tmp_path / "talk.txt").exists()                  # no transcript sidecar in time mode


def test_commands(tmp_path, b):
    path = tmp_path / "c.json"
    s, out = run(b, [
        "customer: Is it open?", "question", "",
        "clerk: Yes", "", ":open", ":open customer", ":open clerk",
        ":act fs2 answer re=da1", ":text fs2 Yes, it is", ":check", ":show",
        ":functions task", ":functions", "?greet", ":help",
        ":undo", ":remove fs2", ":show", ":save", ":quit"], path=path)
    assert "da1  customer -> clerk  question  (fitting: answer, confirm, disconfirm)" in out
    assert "nothing is awaiting a response" in out               # for customer
    assert 'fs2  clerk text chars 15-18  "Yes, it is"' not in out   # transcript text != span, only text field changes
    assert '"Yes, it is"' in out and "no issues" in out
    assert "returnGreeting" in out and "Commands:" in out and f"saved to {path}" in out
    assert [x.id for x in b.build().segments] == ["fs1"]         # fs2 removed (with its act)
    assert len(load_annotation(path).segments) == 1


def test_annotator_plugin_and_review(tmp_path, b):
    class Policy:
        name = "policy"
        def propose(self, ctx):
            t = ctx.text() or ""
            return [ActProposal("propositionalQuestion" if t.endswith("?") else "inform"),
                    ActProposal("nonsense")]
    path = tmp_path / "p.json"
    s, out = run(b, ["customer: Is it open?", "clerk: Yes.", ":accept da1", ":reject da2", ":accept all", ":quit"],
                 path=path, annotator=Policy())
    assert "rejected 'nonsense'" in out and "<proposed>" in out
    ann = load_annotation(path)
    assert [(a.id, a.provenance.status) for a in ann.dialogue_acts] == [("da1", "accepted"), ("da2", "rejected")]
    assert ann.act("da1").provenance.annotator == "policy"
    assert "accepted: nothing to do" in out


def test_segmenter_plugin_splits_turns(tmp_path, b):
    s, out = run(b, ["clerk: Well. Yes, it is open!", "stalling", "", "answer", ""],
                 path=tmp_path / "s.json", segmenter=SentenceSegmenter())
    ann = b.build()
    assert [x.text for x in ann.segments] == ["Well.", "Yes, it is open!"]
    assert [a.function for a in ann.dialogue_acts] == ["stalling", "answer"]
    a = ann.segments[1].components[0].anchor
    assert (tmp_path / "s.txt").read_text(encoding="utf-8")[a.start:a.end] == "Yes, it is open!"


def test_only_changed_sessions_are_saved(tmp_path, b):
    path = tmp_path / "never.json"
    run(b, [":show", ":quit"], path=path)
    assert not path.exists()                                    # nothing changed: nothing written
    run(b, ["customer: hi", ""], path=path)                     # EOF still saves the change
    assert path.exists() and json.loads(path.read_text(encoding="utf-8"))["segments"]


def test_save_failure_is_reported_not_fatal(tmp_path, b):
    path = tmp_path / "bad.eaf"                                 # char spans cannot be written to ELAN
    s, out = run(b, ["customer: hi", "", ":quit"], path=path)
    assert "could not save" in out and len(b.build().segments) == 1


def test_bad_media_and_session_without_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    b = AnnotationBuilder("c", ["A", "B"])
    with pytest.raises(Exception, match="unknown media"):
        InteractiveSession(b, media_id="ghost")
    s, out = run(b, ["A: hello", "inform", "", ":save"])
    assert len(b.build().dialogue_acts) == 1 and "saved to" not in out
    run(b, ["A: second line", ""])
    assert list(tmp_path.iterdir()) == []                        # nothing written anywhere
    spans = [s.components[0].anchor for s in b.build().segments]
    assert [(a.start, a.end) for a in spans] == [(0, 5), (5, 16)]   # offsets still advance
