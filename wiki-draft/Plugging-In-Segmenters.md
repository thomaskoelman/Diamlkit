# Plugging In Segmenters

Where functional segments begin and end is also injected. A **segmenter** turns raw input (a typed turn, an ASR result,
gesture events) into `SegmentProposal`s. Invalid ones are reported, not raised.

```python
from diamlkit import RawTurn, SentenceSegmenter, process

# raw turn -> one segment per sentence -> acts from your annotator, only for the new segments
process(b, SentenceSegmenter(), my_annotator,
        RawTurn("B", "Well. Yes, that's open!", start_ms=4200, end_ms=5300))
```

| Function | Does |
|---|---|
| `segment(b, segmenter, raw)` / `asegment` | add the proposed segments |
| `process(b, segmenter, annotator, raw)` / `aprocess` | segment, then annotate exactly the new segments |

## Writing your own

Subclass `SegmenterBase`, or write a function or an `async def propose(ctx)`. It receives a `SegmentationContext`
(annotation snapshot, your raw input, participants, media) and returns `SegmentProposal`s. Each proposal is made of
`ComponentProposal`s (time span or character span, modality, participant), so multimodal and discontinuous segments
are possible: pause-based, LLM-based, or fusing speech with gesture events.

`RawTurn` and `RawEvent` are optional conveniences for the raw input.

## About `SentenceSegmenter`

It is a deliberately simple reference implementation. It divides the time span in proportion to character positions.
Replace it with a segmenter that uses word timings when you have them.

Segments carry no provenance in the data model, so segmenter output is not marked as proposed.
