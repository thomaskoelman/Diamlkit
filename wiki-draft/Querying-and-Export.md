# Querying and Export

All helpers work on any `Annotation`, including a half-finished one from `b.build()`.

## Query

```python
from diamlkit import query

ann = b.build()
query.find_acts(ann, sender="clerk")
query.find_acts(ann, sender="B", function="answer", modality="gesture")   # function includes subtypes
query.timeline(ann)                    # acts in time order
query.last_act(ann)
query.antecedents(ann, "da4")          # what da4 responds to
query.responses(ann, "da3")            # what responds to da3
query.feedback_on(ann, "fs3")
query.count_acts(ann, by="dimension")  # Counter; also by="function", "sender", ...
query.count_modalities(ann)
query.act_time_range(ann, act)
b.open_acts(addressee="B")             # acts B is expected to respond to
```

`find_acts` filters: `sender`, `addressee`, `dimension`, `function` (`include_subtypes=False` for an exact match),
`segment`, `modality`, `status` and `text_contains`.

An act is **open** if its function expects a response (question, request, offer, greeting, ...) and no
non-rejected act depends on it. Each open act lists the response functions that would fit.

## Tables

```python
from diamlkit import to_records, to_csv, to_component_records

rows = to_records(ann)                        # one dict per act (uses segment text if present)
rows = to_records(ann, text={"fs1": "Is it open?"})   # or supply the text yourself
# import pandas as pd; df = pd.DataFrame(rows)

to_csv(ann, "acts.csv")                       # one row per act
to_csv(ann, "components.csv", components=True)
```

Act columns:

```
conversation_id, act_id, segment_ids, sender, addressees, other_participants, dimension, function,
certainty, conditionality, sentiment, responds_to, feedback_on, start_ms, end_ms, modalities,
source, annotator, confidence, status, text
```

Lists are joined with `;` in CSV.

```
shop-001,da4,fs4,clerk,customer,,task,confirm,,,,da3,,4200,4900,speech,rule,shop-policy-v1,0.7,accepted,"Yes, we have two."
shop-001,da6,fs6,clerk,customer,,alloFeedback,alloPositive,,,,,fs3,4300,4700,gesture,human,,,accepted,
```

Command line: `diamlkit csv FILE OUT.csv [--components]` and `diamlkit stats FILE`.

## File formats

| Suffix | Format | Notes |
|---|---|---|
| `.json` | diamlkit JSON | full fidelity, easiest to read and diff |
| `.xml`, `.diaml` | DiAML-style XML | standard elements, diamlkit extensions in the `dk:` namespace |
| `.eaf` | ELAN | see [ELAN](ELAN) |
| `.csv` | flat table | export only |

```python
from diamlkit import load_annotation, save_annotation
ann = load_annotation("c1.json")
save_annotation(ann, "c1.xml")
```

Malformed input raises `FormatError`. For XML output, ids must be valid XML names (no spaces or colons, not starting
with a digit). The XML element and attribute names were written from memory of the standard and are not yet verified.
