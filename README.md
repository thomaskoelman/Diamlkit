# diamlkit

A Python toolkit for assisting the annotation of (multimodal) conversations
with dialogue acts according to ISO 24617-2 (DiAML, Dialogue Act Markup Language).

Status: early; the data model, taxonomy (ISO 24617-2:2012, unverified), validation,
JSON/XML I/O and an incremental annotation builder exist.

## Quick start

```python
from diamlkit import AnnotationBuilder

b = AnnotationBuilder("c1", ["A", "B"], language="en")
b.add_media("m1", "talk.mp4", "video")

s1 = b.segment("A", 0, 900, text="Is it open?")  # who, start_ms, end_ms, optional transcript
q = b.act(s1, "propositionalQuestion")            # sender, addressees, dimension are inferred
s2 = b.segment("B", 1000, 1400)
b.act(s2, "confirm", responds_to=q, certainty="uncertain")
b.act(s2, "stalling")                             # a second act on the same segment

print(b)          # readable listing
b.check()         # validation issues (errors and warnings)
b.undo()          # revert the last step
b.save("c1.json") # or .xml / .diaml
```

Mistakes are rejected immediately (`AnnotationError`) and leave the session unchanged,
for example an unknown function (with a "did you mean" hint), a function in the wrong
dimension, or an answer to something that is not a question. Resume later with
`AnnotationBuilder.from_annotation(load_annotation("c1.json"))`.

## Planned scope

- Data model for the DiAML abstract syntax (functional segments, dialogue acts,
  dimensions, communicative functions, qualifiers, dependence/rhetorical relations)
- Reading and writing the DiAML XML concrete syntax
- Validation of annotations
- Annotation assistance tooling

A complete runnable flow (live annotation with an injected policy, a multimodal act, review, queries, export)
is in [`examples/shop_flow.py`](examples/shop_flow.py).

## Command line

After `pip install -e .` there is a `diamlkit` command (also `python -m diamlkit`):

```
diamlkit validate FILE [--for-export] [--strict]   # exit status 1 on errors
diamlkit show FILE | stats FILE                    # readable listing / counts and open acts
diamlkit convert SRC DST                           # .json  .xml/.diaml  .eaf
diamlkit csv FILE OUT.csv [--components]
diamlkit taxonomy [--dimension D] [--search TEXT]  # which communicative functions exist
diamlkit new FILE --participants A B [--media talk.mp4]
diamlkit annotate FILE [--participants A B] [--annotator mod:Name] [--segmenter mod:Name] [-o OUT]
```

`annotate` is an interactive session. It creates `FILE` if needed (with `--participants`), continues it otherwise, and saves
after every change:

```
> customer: Is the blue one in stock?          (time-aligned media: clerk@4200-4900: Yes.)
fs3  customer text chars 17-42  "Is the blue one in stock?"
  act> propositionalQuestion
  da3  customer -> clerk  task/propositionalQuestion
  act>                                          (empty line: next utterance)
> clerk: Yes, we have two.
  awaiting your response: da3 propositionalQuestion (-> answer, confirm, disconfirm)
  act> confirm cert=uncertain
  (linked to da3; override with re=...)
  da4  clerk -> customer  task/confirm [uncertain]  responds to da3
```

Typed dialogue is kept as a text transcript next to the file (`FILE.txt`); `?` and `?term` list or search functions, `:help` shows
the other commands (`:open`, `:undo`, `:accept`, `:reject`, `:act`, `:text`, `:check` ...). With `--annotator` the injected logic
proposes acts for every utterance, and you review them (`:accept all`, `:reject da4`); with `--segmenter` it also decides how a turn is
split into segments. Both options import and run your code, which is what you want but means they are as trusted as any script you run.
An `.eaf` input is never overwritten: pass `-o`.

## Plugging in the annotation logic

diamlkit does not decide what the acts are. An *annotator* does, and you inject it: a function
`ctx -> proposals`, any object with `propose(ctx)` (sync or `async`), or a subclass of `AnnotatorBase`.

```python
from diamlkit import ActProposal, AnnotatorBase, annotate

class QuestionMark(AnnotatorBase):
    source, name = "rule", "question-mark-v1"          # recorded in each act's provenance
    def propose(self, ctx):
        if (ctx.text() or "").endswith("?"):
            return [ActProposal("propositionalQuestion", confidence=0.9)]
        waiting = ctx.open_acts_for(ctx.speakers()[0])  # acts this speaker may be answering
        return [ActProposal("answer", responds_to=waiting[0].act.id)] if waiting else []

result = annotate(b, QuestionMark())    # or: await aannotate(b, my_async_annotator)
result.added, result.rejected           # invalid proposals are reported, not raised
b.set_status("da1", "accepted")         # review step: accepted / rejected
```

Proposals default to status `proposed`; `b.check(for_export=True)` warns about acts nobody has accepted yet.

## Plugging in segmentation

Where functional segments begin and end is injected the same way: a `Segmenter` turns raw input (a typed turn,
an ASR result, gesture events ...) into `SegmentProposal`s; invalid ones are reported, not raised.

```python
from diamlkit import RawTurn, SentenceSegmenter, process

# raw turn -> one segment per sentence -> acts from your annotator, only for the new segments
process(b, SentenceSegmenter(), my_annotator, RawTurn("B", "Well. Yes, that's open!", start_ms=4200, end_ms=5300))
```

`SentenceSegmenter` is a small reference implementation; write your own with `SegmenterBase` (or a function, or an
`async def propose`) for pause-based, LLM-based or multimodal segmentation (`SegmentProposal` takes several components).

## ELAN

```python
from diamlkit import load_annotation, save_annotation, AnnotationBuilder

ann = load_annotation("session.eaf")          # plain ELAN transcripts work: one segment per annotation
b = AnnotationBuilder.from_annotation(ann)    # ... then annotate with an injected annotator
b.annotate(my_annotator)
save_annotation(b.build(), "session_acts.eaf")  # open in ELAN, review or correct, load again
```

Tiers per participant/modality carry the segments, and dependent tiers carry the acts (`confirm; id=da4; re=da3`);
a bare `confirm` typed in ELAN is a valid act. Details and limits (time-aligned components only) are in
`diamlkit/io/elan.py` and `docs/design.md`. The export follows ELAN's EAF 3.0 structure but has not been
validated against ELAN itself yet.

## Querying and exporting

```python
from diamlkit import query, to_records, to_csv

ann = b.build()                       # snapshot of a (partial) conversation
b.open_acts(addressee="B")            # acts B is expected to respond to, with fitting functions
query.find_acts(ann, sender="B", function="answer", modality="gesture")
query.timeline(ann), query.last_act(ann), query.responses(ann, "da1")
query.count_acts(ann, by="dimension")

rows = to_records(ann, text={"fs1": "Is it open?"})   # one dict per act
# import pandas as pd; pd.DataFrame(rows)
to_csv(ann, "acts.csv")               # or components=True for one row per component
```

## Gold set (in progress)

`gold/` holds a 50-conversation corpus and the start of a hand-checkable gold
annotation (conversations 1-6, currently unreviewed model drafts). See
[`gold/README.md`](gold/README.md) for the format, guidelines and build script.
