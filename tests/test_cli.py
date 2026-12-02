import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from diamlkit import AnnotationBuilder, load_annotation, save_annotation
from diamlkit.cli import load_plugin, main

SRC = Path(__file__).resolve().parent.parent / "src"


def timed(path):
    b = AnnotationBuilder("shop", ["customer", "clerk"], language="en")
    b.add_media("v", "shop.mp4", "video")
    s1 = b.segment("customer", 0, 900, text="Is it open?")
    q = b.act(s1, "propositionalQuestion")
    s2 = b.segment("clerk", 1000, 1400, text="Yes.")
    b.act(s2, "confirm", responds_to=q)
    b.act(b.segment("customer", 1500, 1600, text="Hello?"), "question")           # stays open
    save_annotation(b.build(), path)
    return path


@pytest.fixture
def f(tmp_path):
    return timed(tmp_path / "shop.json")


def test_no_command_and_missing_file(capsys, tmp_path):
    assert main([]) == 2 and "usage" in capsys.readouterr().out
    assert main(["show", str(tmp_path / "nope.json")]) == 2
    assert "no such file" in capsys.readouterr().err


def test_validate(f, tmp_path, capsys):
    assert main(["validate", str(f)]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out
    d = json.loads(f.read_text(encoding="utf-8"))
    d["dialogue_acts"][0]["function"] = "bogus"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(d), encoding="utf-8")
    assert main(["validate", str(bad)]) == 1
    assert "UNKNOWN_FUNCTION" in capsys.readouterr().out
    # warnings fail only with --strict; proposed acts only warn with --for-export
    d = json.loads(f.read_text(encoding="utf-8"))
    d["functional_dependences"] = []
    warn = tmp_path / "warn.json"
    warn.write_text(json.dumps(d), encoding="utf-8")
    assert main(["validate", str(warn)]) == 0
    assert main(["validate", str(warn), "--strict"]) == 1
    capsys.readouterr()


def test_show_and_stats(f, capsys):
    assert main(["show", str(f)]) == 0
    out = capsys.readouterr().out
    assert 'fs2  clerk speech 1000-1400ms  "Yes."' in out and "responds to da1" in out
    assert main(["stats", str(f)]) == 0
    out = capsys.readouterr().out
    assert "2 participants, 3 segments, 3 acts" in out and "by dimension: task 3" in out
    assert "open acts: 1 (da3 question)" in out


def test_convert_round_trips(f, tmp_path, capsys):
    xml, eaf, back = tmp_path / "a.xml", tmp_path / "a.eaf", tmp_path / "back.json"
    assert main(["convert", str(f), str(xml)]) == 0
    assert main(["convert", str(xml), str(eaf)]) == 0
    assert main(["convert", str(eaf), str(back)]) == 0
    assert load_annotation(back) == load_annotation(f)
    assert main(["convert", str(f), str(xml)]) == 2                      # exists
    assert "--force" in capsys.readouterr().err
    assert main(["convert", str(f), str(xml), "--force"]) == 0
    assert main(["convert", str(f), str(tmp_path / "a.txt")]) == 2
    assert "cannot infer format" in capsys.readouterr().err


def test_convert_char_spans_to_eaf_fails_cleanly(tmp_path, capsys):
    b = AnnotationBuilder("c", ["A", "B"])
    b.add_media("t", "c.txt", "text")
    b.text_segment("A", 0, 5)
    src = tmp_path / "c.json"
    b.save(src)
    assert main(["convert", str(src), str(tmp_path / "c.eaf")]) == 2
    assert "time-aligned" in capsys.readouterr().err


def test_csv(f, tmp_path, capsys):
    out = tmp_path / "acts.csv"
    assert main(["csv", str(f), str(out)]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("conversation_id,act_id") and len(lines) == 4 and "Is it open?" in lines[1]
    comps = tmp_path / "comps.csv"
    assert main(["csv", str(f), str(comps), "--components"]) == 0
    assert len(comps.read_text(encoding="utf-8").splitlines()) == 4


def test_taxonomy(capsys):
    assert main(["taxonomy", "--dimension", "turnManagement"]) == 0
    out = capsys.readouterr().out
    assert "turnManagement: turnAccept" in out and "propositionalQuestion" in out
    assert main(["taxonomy", "--search", "greet"]) == 0
    assert capsys.readouterr().out.strip().startswith("socialObligationsManagement: initialGreeting")
    assert main(["taxonomy", "--dimension", "bogus"]) == 2
    assert "unknown dimension" in capsys.readouterr().err
    assert main(["taxonomy", "--edition", "nope"]) == 2


def test_new(tmp_path, capsys):
    path = tmp_path / "n.json"
    assert main(["new", str(path), "--participants", "A", "B", "--language", "nl"]) == 0
    ann = load_annotation(path)
    assert [p.id for p in ann.conversation.participants] == ["A", "B"] and ann.conversation.media[0].kind == "text"
    assert ann.conversation.id == "n" and ann.conversation.language == "nl"
    assert main(["new", str(path), "--participants", "A"]) == 2                   # exists
    capsys.readouterr()
    other = tmp_path / "m.json"
    assert main(["new", str(other), "--participants", "A", "--media", "v.mp4", "--media", "a.wav", "--id", "x"]) == 0
    ann = load_annotation(other)
    assert [(m.id, m.kind) for m in ann.conversation.media] == [("m1", "video"), ("m2", "audio")]


def test_annotate_new_session_from_stdin(tmp_path, monkeypatch, capsys):
    path = tmp_path / "live.json"
    monkeypatch.setattr(sys, "stdin", io.StringIO(
        "A: Is it open?\nquestion\n\nB: Yes.\nanswer\n\n:quit\n"))
    assert main(["annotate", str(path), "--participants", "A", "B", "--name", "tk"]) == 0
    ann = load_annotation(path)
    assert [a.function for a in ann.dialogue_acts] == ["question", "answer"]
    assert ann.functional_dependences[0].antecedent_ids == ("da1",)
    assert (tmp_path / "live.txt").exists()
    # continue the same file in a second session
    monkeypatch.setattr(sys, "stdin", io.StringIO("A: Thanks.\nthanking\n\n"))
    assert main(["annotate", str(path)]) == 0
    assert len(load_annotation(path).dialogue_acts) == 3


def test_annotate_errors(tmp_path, capsys):
    assert main(["annotate", str(tmp_path / "missing.json")]) == 2
    assert "--participants" in capsys.readouterr().err
    f = timed(tmp_path / "t.json")
    eaf = tmp_path / "t.eaf"
    main(["convert", str(f), str(eaf)])
    capsys.readouterr()
    assert main(["annotate", str(eaf)]) == 2
    assert "-o" in capsys.readouterr().err
    assert main(["annotate", str(f), "--annotator", "nocolon"]) == 2
    assert main(["annotate", str(f), "--annotator", "no_such_module_xyz:Thing"]) == 2
    assert main(["annotate", str(f), "--media-id", "ghost"]) == 2
    assert "unknown media" in capsys.readouterr().err


def test_annotate_eaf_with_output_and_plugins(tmp_path, monkeypatch, capsys):
    f = timed(tmp_path / "t.json")
    eaf = tmp_path / "t.eaf"
    main(["convert", str(f), str(eaf)])
    (tmp_path / "myplug.py").write_text(
        "from diamlkit import ActProposal\n"
        "class Rule:\n"
        "    name = 'rule-1'\n"
        "    def propose(self, ctx):\n"
        "        return [ActProposal('inform')]\n"
        "def seg(ctx):\n"
        "    from diamlkit import SegmentProposal\n"
        "    t = ctx.raw\n"
        "    return [SegmentProposal.speech(t.participant, t.start_ms, t.end_ms, t.text)]\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    out = tmp_path / "result.eaf"
    monkeypatch.setattr(sys, "stdin", io.StringIO("clerk@2000-2500: Anything else?\n:accept all\n"))
    assert main(["annotate", str(eaf), "-o", str(out), "--annotator", "myplug:Rule", "--segmenter", "myplug:seg"]) == 0
    ann = load_annotation(out)
    assert ann.dialogue_acts[-1].function == "inform" and ann.dialogue_acts[-1].provenance.annotator == "rule-1"
    assert ann.dialogue_acts[-1].provenance.status == "accepted"
    assert load_annotation(eaf) == load_annotation(f) and len(ann.dialogue_acts) == 4     # original untouched


def test_load_plugin():
    assert load_plugin("diamlkit:SentenceSegmenter").name == "sentence-splitter"      # class -> instance
    assert callable(load_plugin("diamlkit:segment"))                                  # function as is
    with pytest.raises(Exception, match="module:name"):
        load_plugin("diamlkit")
    with pytest.raises(Exception, match="cannot load"):
        load_plugin("diamlkit:Nope")


def test_python_dash_m_runs():
    r = subprocess.run([sys.executable, "-m", "diamlkit", "taxonomy", "--search", "greet"],
                       capture_output=True, text=True, env={"PYTHONPATH": str(SRC), "PATH": ""}, timeout=60)
    assert r.returncode == 0 and "initialGreeting" in r.stdout
