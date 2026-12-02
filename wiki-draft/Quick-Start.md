# Quick Start

## 1. Annotate a short exchange

```python
from diamlkit import AnnotationBuilder

b = AnnotationBuilder("c1", ["A", "B"], language="en")
b.add_media("m1", "talk.mp4", "video")            # a segment needs media to anchor its time span to

s1 = b.segment("A", 0, 900, text="Is it open?")   # who, start_ms, end_ms, optional transcript
q = b.act(s1, "propositionalQuestion")            # sender, addressees and dimension are inferred
s2 = b.segment("B", 1000, 1400)
b.act(s2, "confirm", responds_to=q, certainty="uncertain")
b.act(s2, "stalling")                             # a second act on the same segment

print(b)            # readable listing
print(b.check())    # validation issues (errors and warnings)
b.undo()            # revert the last step
b.save("c1.json")   # or .xml / .diaml / .eaf
```

`print(b)` gives a listing like:

```
Conversation c1 (en) - participants: A, B
fs1  A speech 0-900ms  "Is it open?"
  da1  A -> B  task/propositionalQuestion
fs2  B speech 1000-1400ms
  da2  B -> A  task/confirm [uncertain]  responds to da1
  da3  B -> A  timeManagement/stalling
```

## 2. Try the mistake handling

```python
try:
    b.act(s2, "propositionalQuestoin")
except Exception as e:
    print(type(e).__name__, e)      # AnnotationError, with a "did you mean" hint
```

The session is unchanged after an error.

## 3. Resume later

```python
from diamlkit import load_annotation
b = AnnotationBuilder.from_annotation(load_annotation("c1.json"))
```

## 4. Look at the whole flow

[`examples/shop_flow.py`](https://github.com/thomaskoelman/Diamlkit/blob/main/examples/shop_flow.py) shows a complete run:
live annotation with an injected policy, a gesture act, review, queries and export.

```powershell
python examples\shop_flow.py
```

## 5. Use the command line

```powershell
diamlkit show c1.json
diamlkit stats c1.json
diamlkit validate c1.json
diamlkit convert c1.json c1.eaf
diamlkit csv c1.json acts.csv
```

See [Command Line](Command-Line) for all commands.
