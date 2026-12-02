# Concepts and Taxonomy

## The data model in one picture

```
Annotation
 |- Conversation: id, language, participants, media
 |- Functional segments    (fs1, fs2, ...)
 |     '- components: participant + modality + anchor (time span or character span)
 '- Dialogue acts          (da1, da2, ...)
       |- segment(s), sender, addressees, other participants
       |- dimension + communicative function
       |- qualifiers: certainty, conditionality, sentiment
       |- provenance: source, annotator, confidence, status
       '- relations: functional dependence (responds to), feedback dependence, rhetorical links
```

| Term | Meaning |
|---|---|
| **Functional segment** | The smallest stretch of communicative behaviour that carries one or more dialogue acts. It may combine several components, for example speech plus a nod. |
| **Component** | One modality of one participant, anchored in a media file (`TimeSpan`, in milliseconds) or in text (`CharSpan`). |
| **Dialogue act** | A communicative function performed in one dimension by a sender towards addressees. One segment can carry several acts. |
| **Dimension** | The aspect of the interaction an act is about (see below). |
| **Communicative function** | What the act does: `propositionalQuestion`, `confirm`, `thanking`, and so on. |
| **Functional dependence** | An act responds to an earlier act, for example `confirm` responds to a question. |
| **Feedback dependence** | An act gives feedback on a segment, for example `alloPositive` on what was just said. |
| **Rhetorical link** | A discourse relation between two acts (free-text relation name). |

## Dimensions

`task`, `autoFeedback`, `alloFeedback`, `turnManagement`, `timeManagement`, `discourseStructuring`,
`socialObligationsManagement`, `ownCommunicationManagement`, `partnerCommunicationManagement`, `contactManagement`.

When you add an act, the dimension defaults to the function's own dimension. General-purpose functions (questions,
informs, commissives, directives) default to `task`. You can override it with `dimension=...`. The taxonomy rejects
a function in a dimension where it is not allowed.

## Provenance and status

Each act records where it came from:

- **source:** `human`, `model`, `rule` or `import`
- **annotator:** a name, for example `shop-policy-v1`
- **confidence:** optional number
- **status:** `proposed`, `accepted` or `rejected`. Acts you add yourself are `accepted`. Acts from an injected annotator start as `proposed` and wait for review.

## Browsing the taxonomy

```powershell
diamlkit taxonomy                              # every function, as a tree
diamlkit taxonomy --dimension task
diamlkit taxonomy --search greet
```

```python
from diamlkit import Taxonomy
tax = Taxonomy.load()                   # ISO 24617-2:2012 data shipped with the package
tax.functions_for("task")
tax.is_a("confirm", "answer")           # True
tax.ancestors("confirm")
```

Functions that respond to something are marked, for example `confirm (responds to question)`. The builder uses this
to reject an `answer` to something that is not a question, and `open_acts()` uses it to tell you what is still unanswered.

> The taxonomy file was compiled from memory and is **not yet verified** against the standard.
