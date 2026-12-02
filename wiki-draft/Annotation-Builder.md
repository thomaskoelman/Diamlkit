# Annotation Builder

`AnnotationBuilder` is a mutable session for annotating a conversation as it unfolds. Every operation is checked
immediately. A bad call raises `AnnotationError` and leaves the session unchanged.

## Setup

```python
from diamlkit import AnnotationBuilder, Modality

b = AnnotationBuilder("shop-001", ["customer", "clerk"], language="en")
b.add_participant("manager", role="supervisor")     # more participants later
b.add_media("v", "shop.mp4", "video")               # kind: "audio", "video" or "text"
```

## Segments

```python
s1 = b.segment("customer", 0, 700, text="Hello!")                  # time-aligned speech
s2 = b.segment("clerk", 900, 1500, modality=Modality.SPEECH)       # modality and media are optional
s3 = b.text_segment("customer", 0, 12)                             # character span in a text medium
b.set_text(s1, "Hello there!")                                     # change the transcript later
```

A multimodal segment is built from components:

```python
nod = b.time_component("clerk", 4300, 4700, modality=Modality.GESTURE)
fs = b.add_segment([nod])
```

Modalities: `speech`, `gesture`, `gaze`, `face`, `posture`, `text`, `other`. Custom modalities can be plain strings.

## Acts

```python
da1 = b.act(s1, "initialGreeting")
da2 = b.act(s2, "returnGreeting", responds_to=da1)
b.act(fs, "alloPositive", sender="clerk", addressees="customer", feedback_on="fs3")
```

`act(segment, function, ...)` returns the act id. Options:

| Option | Meaning | Default |
|---|---|---|
| `sender` | who performs the act | the single producer of the segment(s) |
| `addressees` | who it is directed at | all other participants |
| `others` | other participants (overhearers) | none |
| `dimension` | dimension of the act | the function's own, or `task` |
| `responds_to` | act id(s) this responds to | none |
| `feedback_on` | segment id(s) this gives feedback on | none |
| `certainty` | `certain` or `uncertain` | none |
| `conditionality` | `conditional` or `unconditional` | none |
| `sentiment` | free string | none |
| `provenance` | a `Provenance` object | source `human` |

Other operations:

```python
b.link(da2, responds_to=da1)                 # add a dependence afterwards
b.rhetorical("Elaboration", da1, da2)        # relation, antecedent, relatum (free-text relation name)
b.remove_act("da2")
b.remove_segment("fs1", cascade=True)        # also removes its acts
b.undo()                                     # revert the last step
```

## Review

```python
b.set_status("da5", "rejected")      # "accepted" or "rejected"
b.open_acts(addressee="clerk")       # acts still waiting for a response, with fitting response functions
b.check()                            # validation issues
b.check(for_export=True)             # also warns about acts nobody has accepted yet
```

## Snapshots and saving

```python
ann = b.build()                      # immutable Annotation (also fine for a half-finished conversation)
b.save("shop.json")                  # .json, .xml/.diaml or .eaf, by file suffix
b = AnnotationBuilder.from_annotation(ann)    # resume
```

Ids are generated: `fs1`, `fs2`, ... for segments and `da1`, `da2`, ... for acts. You can pass `id=` to choose your own
(for XML output, ids must be valid XML names).
