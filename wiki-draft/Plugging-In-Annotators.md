# Plugging In Annotators

diamlkit does not decide which dialogue acts a segment carries. An **annotator** does, and you inject it. That could be
a few rules, a trained classifier or an LLM call. The toolkit validates whatever the annotator proposes.

## What an annotator is

Any of these:

- a function `ctx -> proposals`
- an object with `propose(ctx)` (sync or `async`)
- a subclass of `AnnotatorBase` (or `AsyncAnnotatorBase`)

It returns a list of `ActProposal(function, ...)`.

## Example

```python
from diamlkit import ActProposal, AnnotatorBase, annotate

class QuestionMark(AnnotatorBase):
    source, name = "rule", "question-mark-v1"          # recorded in each act's provenance

    def propose(self, ctx):
        if (ctx.text() or "").endswith("?"):
            return [ActProposal("propositionalQuestion", confidence=0.9)]
        waiting = ctx.open_acts_for(ctx.speakers()[0])  # acts this speaker may be answering
        return [ActProposal("answer", responds_to=waiting[0].act.id)] if waiting else []

result = annotate(b, QuestionMark())    # async: await aannotate(b, my_async_annotator)
result.added                            # ids of acts that were added
result.rejected                         # proposals the builder refused, with reasons
```

By default `annotate` visits segments that have no acts yet. Pass segment ids as the second argument to target specific ones, or `strict=True`
to raise instead of collecting rejections. `b.annotate(annotator)` is the same call from the builder.

## The context object

| Method | Gives you |
|---|---|
| `ctx.text()` | the transcript of the target segment |
| `ctx.speakers()` | participants producing the segment |
| `ctx.recent_acts(n)` | the last `n` acts |
| `ctx.open_acts_for(participant)` | acts that participant is expected to respond to, with fitting response functions |
| `ctx.target` | the target segment id |

## What `ActProposal` takes

Only the function name is required. Optional fields: `dimension`, `sender`, `addressees`, `others`, `responds_to`,
`feedback_on`, `certainty`, `conditionality`, `sentiment`, `confidence`, `rationale` and `status` (`proposed`, the default,
or `accepted`). `responds_to` and `feedback_on` take act or segment ids; a string or a list both work.

## Review

Proposals default to status `proposed`:

```python
b.set_status("da1", "accepted")
b.set_status("da2", "rejected")
b.check(for_export=True)       # warns about acts that are still only proposed
```

## An LLM as annotator

Wrap your model call in `propose`. Return only function names from the taxonomy (`diamlkit taxonomy`). Invalid
proposals are reported in `result.rejected` and never change the annotation, so a wrong answer from a model
cannot corrupt a file. Mark `source = "model"` and a name that includes the prompt or model version.

A complete rule-based example is in
[`examples/shop_flow.py`](https://github.com/thomaskoelman/Diamlkit/blob/main/examples/shop_flow.py).
