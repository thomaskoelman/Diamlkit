# Gold set (work in progress)

Fifty short English conversations (`corpus.txt`, ~1000 lines; all two-party except
no. 30, a four-person meeting) are the
raw material. **Conversations 1-6 are annotated so far** (`annotations.txt`);
44 remain.

> **Status: draft.** Every act carries provenance `model / llm-draft-1 / proposed`.
> Nothing here is gold until a human has reviewed it and set the acts to
> `accepted` (or corrected/rejected them). Treat the current files as a
> first-pass proposal for adjudication, not as a reference standard.

## Layout

| File | Content |
|---|---|
| `corpus.txt` | all conversations, `=== N. Title ===` headers, `Speaker: text` lines |
| `annotations.txt` | the human-editable annotation source (the file to edit) |
| `build.py` | validates and builds everything below from the two files above |
| `data/NN-slug.json` | one `diamlkit` annotation per conversation (generated) |
| `data/NN-slug.txt` | the transcript the character spans point into (generated) |
| `acts.csv` | all acts, one row each (generated) |

Rebuild with `python gold/build.py` (`--check` validates without writing,
`--only 3 4` restricts to some conversations). The build fails if an annotated
turn differs from the corpus, a segment has no act, or the annotation has any
validation issue other than the expected "still proposed" warning.
`tests/test_gold.py` also checks that the committed `data/` equals a fresh rebuild.

## Annotation format

```
=== 3. Job interview ===
Interviewer: Tell me about a mistake you made.
  request
Candidate: Partly. | The draft was lower than the final.
  @1 answer re:u9
  @2 inform
```

* Turn lines repeat the corpus text; `|` splits a turn into functional segments.
* Act lines are indented: `[@N] function [re:ref,..] [fb:ref,..] [cert=..] [cond=..] [sent=..] [dim=..]`.
  `@N` picks the segment (optional for one-segment turns).
* References: `uT[.S[.K]]` = act K of segment S of turn T (S, K default to 1).
  `re:` gives functional dependences (responds to acts), `fb:` feedback
  dependences (`uT[.S]` = a segment).

## Guidelines used for this first slice

1. **Segmentation.** A turn is split only where it contains separate
   communicative units (e.g. `No, | it just slows down.`). A short
   acknowledgement, answer particle or discourse-initial "Oh." is its own segment.
2. **Dimension.** Almost everything here is task/domain talk, so the function's
   own dimension (or `task` for general-purpose functions) is used. Social
   obligations (`thanking`) and feedback (`autoPositive`) are annotated only when
   they are the explicit point of the utterance.
3. **Answers.** Replies to questions are `answer` (or `confirm`/`disconfirm` for
   yes/no questions) with `re:` to the question. Indirect answers still count.
   Hedges ("About twenty-six", "sort of") get `cert=uncertain`.
4. **Advice vs. command.** Advice and recommendations are `suggest`; `instruct`
   is reserved for commands by someone with authority (the teacher's "Finish
   your homework first"). `request` is used for "Tell me ...".
5. **Complying with a request** is annotated as `acceptRequest` (implicit) plus the
   content act (`inform`), so the request does not stay open.
6. **Jokes and quips** are `inform`; irony is not modelled in this pass.
7. **Not annotated yet:** turn management, time management, own/partner
   communication management, rhetorical relations, sentiment.

## Known limitations

* The taxonomy data in `diamlkit` is from memory of ISO 24617-2:2012 and not yet
  checked against the standard (see `docs/design.md`).
* In that taxonomy `acceptRequest` etc. need a `request` antecedent, and
  `instruct` is not a `request`, so a reply to an instruction cannot use an
  `accept*` function. This is a gap to settle, not a guideline.
* Conversations are text only, so segments are character spans over `data/*.txt`.

## Reviewing and extending

* Review interactively: `diamlkit annotate gold/data/01-sourdough.txt ...` or
  load the JSON with `AnnotationBuilder.from_annotation` and use `set_status`.
  Accepting a whole draft slice is deliberately a manual decision.
* To extend: copy the next conversation from `corpus.txt` into `annotations.txt`,
  add act lines, run `python gold/build.py`.
