# ELAN

[ELAN](https://archive.mpi.nl/tla/elan) is a free tool for annotating audio and video. diamlkit reads and writes its
`.eaf` files, so you can annotate in diamlkit and review in ELAN, or the other way round.

```python
from diamlkit import load_annotation, save_annotation, AnnotationBuilder

ann = load_annotation("session.eaf")            # plain ELAN transcripts work: one segment per annotation
b = AnnotationBuilder.from_annotation(ann)
b.annotate(my_annotator)                        # see Plugging In Annotators
save_annotation(b.build(), "session_acts.eaf")  # open in ELAN, review or correct, load again
```

From the command line:

```powershell
diamlkit convert talk.json talk.eaf
diamlkit convert session.eaf session.json
diamlkit annotate session.eaf -o session_acts.eaf
```

## How an annotation looks in ELAN

- One tier per participant and modality carries the segments, for example `customer` and `clerk.gesture`.
- `<tier>@segment` tiers carry the segment ids.
- `<tier>.<dimension>` tiers carry the acts, for example `clerk.task`. The value is a compact string:

```
confirm; id=da4; re=da3; src=rule; by=shop-policy-v1; conf=0.7; status=accepted
alloPositive; id=da6; fb=fs3; src=human; status=accepted
```

`re=` is a response link and `fb=` a feedback link. A bare `confirm` typed in ELAN is a valid act and is imported with
a fresh id. Things ELAN cannot express (participant order, rhetorical links, media ids) are kept in header properties
named `diamlkit:*`.

## Importing plain ELAN files

A file that was not made by diamlkit imports as segments only. Pass `tier_participants` and `tier_modalities` (dicts keyed by tier id) to say which tier belongs to which participant and modality:
`from diamlkit.io import elan; ann = elan.load("session.eaf", tier_participants={"Tier A": "A"})`. Then annotate acts with an
annotator or interactively.

## Limits

- Time-aligned components only. Character spans raise `FormatError`.
- `""` and `None` text are not distinguished.
- **The export has not yet been validated against ELAN or the EAF schema.** Open an exported file in ELAN before relying on it, and please report any problem.
