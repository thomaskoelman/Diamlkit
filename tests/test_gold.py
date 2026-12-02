"""The gold set under ``gold/``: corpus integrity and reproducible build."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

GOLD = Path(__file__).resolve().parent.parent / "gold"


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("gold_build", GOLD / "build.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def results(build):
    return build.build_all(GOLD / "corpus.txt", GOLD / "annotations.txt")


def test_corpus_has_fifty_conversations(build):
    corpus = build.parse_corpus(GOLD / "corpus.txt")
    assert sorted(corpus) == list(range(1, 51))
    # all are two-party except conversation 30 (a four-person budget meeting)
    sizes = {n: len({t.speaker for t in turns}) for n, (_, turns) in corpus.items()}
    assert {n for n, k in sizes.items() if k != 2} == {30}
    assert sizes[30] == 4


def test_first_slice_is_annotated(results):
    assert [name[:2] for name, _, _ in results] == ["01", "02", "03", "04", "05", "06"]
    assert sum(len(a.dialogue_acts) for _, a, _ in results) > 100


def test_every_segment_has_an_act_and_text_matches_transcript(results):
    for name, ann, transcript in results:
        acted = {sid for act in ann.dialogue_acts for sid in act.segment_ids}
        for seg in ann.segments:
            assert seg.id in acted, (name, seg.id)
            c = seg.components[0]
            assert transcript[c.anchor.start:c.anchor.end] == seg.text, (name, seg.id)


def test_all_acts_are_unreviewed_drafts(results):
    for _, ann, _ in results:
        assert {a.provenance.status for a in ann.dialogue_acts} == {"proposed"}


def test_wrong_annotation_text_is_rejected(build, tmp_path):
    bad = tmp_path / "a.txt"
    bad.write_text("=== 1. Sourdough ===\nAna: Something else.\n  inform\n", encoding="utf-8")
    with pytest.raises(build.GoldError):
        build.build_all(GOLD / "corpus.txt", bad)


def test_unknown_function_is_rejected(build, tmp_path):
    corpus = tmp_path / "c.txt"
    corpus.write_text("=== 1. T ===\nA: Hi.\nB: Hello.\n", encoding="utf-8")
    ann = tmp_path / "a.txt"
    ann.write_text("=== 1. T ===\nA: Hi.\n  nonsense\nB: Hello.\n  inform\n", encoding="utf-8")
    with pytest.raises(build.GoldError):
        build.build_all(corpus, ann)


def test_committed_outputs_match_rebuild(build, results, tmp_path):
    build.write_outputs(results, tmp_path / "data", tmp_path / "acts.csv")
    for f in sorted((tmp_path / "data").iterdir()):
        assert (GOLD / "data" / f.name).read_text(encoding="utf-8") == f.read_text(encoding="utf-8"), f.name
    assert sorted(p.name for p in (GOLD / "data").iterdir()) == sorted(p.name for p in (tmp_path / "data").iterdir())
    assert (GOLD / "acts.csv").read_text(encoding="utf-8") == (tmp_path / "acts.csv").read_text(encoding="utf-8")
    json.loads((GOLD / "data" / "01-sourdough.json").read_text(encoding="utf-8"))
