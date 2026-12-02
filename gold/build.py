#!/usr/bin/env python3
"""Build the gold set from ``corpus.txt`` + ``annotations.txt``.

Usage::

    python gold/build.py                 # rebuild gold/data/ and gold/acts.csv
    python gold/build.py --check         # build in memory only; fail on any problem
    python gold/build.py --only 1 3      # restrict to some conversation numbers

See ``gold/README.md`` for the annotation file format.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from diamlkit import AnnotationBuilder, Provenance, Taxonomy
from diamlkit.builder import AnnotationError
from diamlkit.tabular import ACT_COLUMNS, to_records

HERE = Path(__file__).resolve().parent
HEADER = re.compile(r"^===\s*(\d+)\.\s*(.+?)\s*===\s*$")
TURN = re.compile(r"^(?P<speaker>[^\s:][^:]*?):\s+(?P<text>.+?)\s*$")
REF = re.compile(r"^u(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
PROVENANCE = Provenance("model", "llm-draft-1", None, "proposed")
QUALIFIERS = {"cert": "certainty", "cond": "conditionality", "sent": "sentiment", "dim": "dimension"}


class GoldError(ValueError):
    pass


@dataclass
class Turn:
    speaker: str
    text: str


@dataclass
class ActSpec:
    segment: int
    function: str
    re: list[str] = field(default_factory=list)
    fb: list[str] = field(default_factory=list)
    qualifiers: dict[str, str] = field(default_factory=dict)


@dataclass
class AnnTurn:
    speaker: str
    segments: list[str]
    acts: list[ActSpec] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.segments)


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def _blocks(path: Path):
    """Yield ``(number, title, lines)`` per ``=== N. Title ===`` block."""
    current = None
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if raw.strip().startswith("//") or not raw.strip():
            continue
        m = HEADER.match(raw)
        if m:
            if current:
                yield current
            current = (int(m.group(1)), m.group(2), [])
        elif current is None:
            raise GoldError(f"{path.name}:{lineno}: content before first header")
        else:
            current[2].append((lineno, raw))
    if current:
        yield current


def parse_corpus(path: Path) -> dict[int, tuple[str, list[Turn]]]:
    out: dict[int, tuple[str, list[Turn]]] = {}
    for number, title, lines in _blocks(path):
        turns = []
        for lineno, raw in lines:
            m = TURN.match(raw)
            if not m:
                raise GoldError(f"{path.name}:{lineno}: not a 'Speaker: text' line: {raw!r}")
            turns.append(Turn(m["speaker"], m["text"]))
        if number in out:
            raise GoldError(f"duplicate conversation number {number}")
        out[number] = (title, turns)
    return out


def parse_annotations(path: Path) -> dict[int, tuple[str, list[AnnTurn]]]:
    out: dict[int, tuple[str, list[AnnTurn]]] = {}
    for number, title, lines in _blocks(path):
        turns: list[AnnTurn] = []
        for lineno, raw in lines:
            where = f"{path.name}:{lineno}"
            if raw[0] in " \t":
                if not turns:
                    raise GoldError(f"{where}: act line before any turn")
                turns[-1].acts.append(_parse_act(raw.split(), turns[-1], where))
            else:
                m = TURN.match(raw)
                if not m:
                    raise GoldError(f"{where}: not a 'Speaker: text' line: {raw!r}")
                segs = [s.strip() for s in m["text"].split("|")]
                if not all(segs):
                    raise GoldError(f"{where}: empty segment")
                turns.append(AnnTurn(m["speaker"], segs))
        out[number] = (title, turns)
    return out


def _parse_act(tokens: list[str], turn: AnnTurn, where: str) -> ActSpec:
    segment, function = None, None
    spec = ActSpec(1, "")
    for tok in tokens:
        if tok.startswith("@"):
            segment = int(tok[1:])
        elif tok.startswith("re:"):
            spec.re += tok[3:].split(",")
        elif tok.startswith("fb:"):
            spec.fb += tok[3:].split(",")
        elif "=" in tok and tok.split("=", 1)[0] in QUALIFIERS:
            k, v = tok.split("=", 1)
            spec.qualifiers[QUALIFIERS[k]] = v
        elif function is None:
            function = tok
        else:
            raise GoldError(f"{where}: unexpected token {tok!r}")
    if function is None:
        raise GoldError(f"{where}: act line without a function")
    if segment is None:
        if len(turn.segments) != 1:
            raise GoldError(f"{where}: turn has several segments; prefix the act with @N")
        segment = 1
    if not 1 <= segment <= len(turn.segments):
        raise GoldError(f"{where}: segment @{segment} out of range")
    spec.segment, spec.function = segment, function
    return spec


def _act_id(ref: str, where: str) -> str:
    m = REF.match(ref)
    if not m:
        raise GoldError(f"{where}: bad reference {ref!r}")
    t, s, k = (int(g) if g else 1 for g in m.groups())
    return f"a{t}.{s}.{k}"


def _seg_id(ref: str, where: str) -> str:
    m = REF.match(ref)
    if not m or m.group(3):
        raise GoldError(f"{where}: bad segment reference {ref!r}")
    t, s = (int(g) if g else 1 for g in m.groups()[:2])
    return f"s{t}.{s}"


def build_conversation(number: int, title: str, corpus_turns: list[Turn],
                       ann_turns: list[AnnTurn], taxonomy: Taxonomy):
    """Return ``(builder, transcript)``; raises GoldError on any inconsistency."""
    name = f"{number:02d}-{slug(title)}"
    where = f"conversation {number} ({title})"
    if len(corpus_turns) != len(ann_turns):
        raise GoldError(f"{where}: {len(ann_turns)} annotated turns, corpus has {len(corpus_turns)}")
    speakers = list(dict.fromkeys(t.speaker for t in corpus_turns))
    b = AnnotationBuilder(f"gold-{name}", speakers, language="en", taxonomy=taxonomy)
    b.add_media("transcript", f"{name}.txt", "text")

    transcript = ""
    pending: list[tuple[str, ActSpec, str]] = []
    for t, (c, a) in enumerate(zip(corpus_turns, ann_turns), 1):
        w = f"{where}, turn {t}"
        if (c.speaker, c.text) != (a.speaker, a.text):
            raise GoldError(f"{w}: annotation text differs from corpus\n  corpus: {c.speaker}: {c.text}\n"
                            f"  annot.: {a.speaker}: {a.text}")
        prefix = f"{c.speaker}: "
        offset = len(transcript) + len(prefix)
        for s, seg in enumerate(a.segments, 1):
            start = c.text.index(seg, sum(len(x) + 1 for x in a.segments[:s - 1]) if s > 1 else 0)
            b.text_segment(c.speaker, offset + start, offset + start + len(seg),
                           id=f"s{t}.{s}", text=seg)
        transcript += prefix + c.text + "\n"
        per_segment: dict[int, int] = {}
        for spec in a.acts:
            k = per_segment[spec.segment] = per_segment.get(spec.segment, 0) + 1
            pending.append((f"a{t}.{spec.segment}.{k}", spec, f"{w}, @{spec.segment} {spec.function}"))
        for s in range(1, len(a.segments) + 1):
            if s not in per_segment:
                raise GoldError(f"{w}: segment {s} has no act")

    # acts are added turn by turn so antecedents always exist when referenced
    for aid, spec, w in pending:
        seg_id = f"s{aid[1:].rsplit('.', 1)[0]}"
        kw = dict(spec.qualifiers)
        try:
            b.act(seg_id, spec.function, id=aid,
                  responds_to=[_act_id(r, w) for r in spec.re],
                  feedback_on=[_seg_id(r, w) for r in spec.fb],
                  provenance=PROVENANCE, **kw)
        except AnnotationError as e:
            raise GoldError(f"{w}: {e}") from e

    # drafts are deliberately still 'proposed'; every other issue is a defect
    issues = [i for i in b.check() if i.code != "PROPOSED_ACT"]
    if issues:
        raise GoldError(f"{where}: " + "; ".join(str(i) for i in issues))
    return b, transcript


def build_all(corpus_path: Path, annotations_path: Path, only: set[int] | None = None):
    """Return ``[(name, annotation, transcript)]`` for every annotated conversation."""
    corpus = parse_corpus(corpus_path)
    annotated = parse_annotations(annotations_path)
    taxonomy = Taxonomy.load("iso24617-2-2012")
    results = []
    for number in sorted(annotated):
        if only and number not in only:
            continue
        if number not in corpus:
            raise GoldError(f"conversation {number} is annotated but missing from the corpus")
        title, turns = corpus[number]
        if annotated[number][0] != title:
            raise GoldError(f"conversation {number}: title {annotated[number][0]!r} != {title!r}")
        b, transcript = build_conversation(number, title, turns, annotated[number][1], taxonomy)
        results.append((f"{number:02d}-{slug(title)}", b.build(), transcript))
    return results


def write_outputs(results, out_dir: Path, csv_path: Path) -> None:
    from diamlkit.io import save_annotation
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, ann, transcript in results:
        save_annotation(ann, out_dir / f"{name}.json")
        (out_dir / f"{name}.txt").write_text(transcript, encoding="utf-8")
        rows += to_records(ann, flat=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ACT_COLUMNS)
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--corpus", type=Path, default=HERE / "corpus.txt")
    p.add_argument("--annotations", type=Path, default=HERE / "annotations.txt")
    p.add_argument("--out", type=Path, default=HERE / "data")
    p.add_argument("--csv", type=Path, default=HERE / "acts.csv")
    p.add_argument("--only", type=int, nargs="*", help="conversation numbers")
    p.add_argument("--check", action="store_true", help="validate only; write nothing")
    args = p.parse_args(argv)
    try:
        results = build_all(args.corpus, args.annotations, set(args.only or ()))
    except GoldError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    n_acts = sum(len(a.dialogue_acts) for _, a, _ in results)
    if not args.check:
        write_outputs(results, args.out, args.csv)
    print(f"{len(results)} conversations, {n_acts} acts" + (" (check only)" if args.check else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
