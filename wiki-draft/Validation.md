# Validation

```python
from diamlkit import validate, has_errors

issues = validate(ann)                      # or b.check()
issues = validate(ann, for_export=True)     # stricter: also flags acts that are still only proposed
for i in issues:
    print(i)
if has_errors(issues):
    ...
```

```powershell
diamlkit validate FILE [--for-export] [--strict]
```

Exit status is 1 on errors (and on warnings with `--strict`).

## Checks

**Errors**

| Code | Meaning |
|---|---|
| `DUPLICATE_ID` | an id is used more than once |
| `EMPTY_SEGMENT` | a segment has no components |
| `UNKNOWN_MEDIA` | an anchor points to media that does not exist |
| `ANCHOR_KIND_MISMATCH` | time span on a text medium, or character span on audio/video |
| `BAD_SPAN` | start is not before end |
| `NO_SEGMENT` | an act has no functional segment |
| `SENDER_IS_ADDRESSEE` | the sender is also listed as addressee |
| `UNKNOWN_DIMENSION`, `UNKNOWN_FUNCTION` | not in the taxonomy |
| `FUNCTION_NOT_ALLOWED` | the function is not allowed in that dimension |
| `SELF_DEPENDENCE` | an act depends on itself |
| `WRONG_ANTECEDENT_FUNCTION` | for example an answer to something that is not a question |

**Warnings**

| Code | Meaning |
|---|---|
| `SENDER_NOT_IN_SEGMENT` | the sender produced none of the segment's components |
| `MISSING_FUNCTIONAL_DEPENDENCE` | a responsive function (such as `answer`) has no antecedent |
| `MISSING_FEEDBACK_DEPENDENCE` | a feedback act has no feedback target |
| `PROPOSED_ACT` | an act is still only proposed (with `for_export=True`) |

Each issue has a severity, a code, a message and the id of the object concerned.

The builder already prevents most errors while you annotate. Validation matters most for files that came from elsewhere
(hand-edited JSON, ELAN round trips, other tools).
