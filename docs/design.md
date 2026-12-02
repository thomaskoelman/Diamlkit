# diamlkit design: data model and taxonomy

Status: draft. Scope: library only (no UI). Target: ISO 24617-2:2012 first; the 2020 revision is a later overlay.

> **Verification note.** The taxonomy contents below were written from memory of ISO 24617-2 and DIT++.
> They must be checked against the standard text before the taxonomy file is considered authoritative.
> Items that are known to be uncertain are marked **[verify]**.

## 1. Principles

1. **Id references, not object references.** Objects point to each other by string id
   (`DialogueAct.segment_ids`, not `DialogueAct.segments`). Serialization to DiAML XML/JSON stays trivial and there are no cycles.
2. **Frozen dataclasses, standard library only.** Zero runtime dependencies. Semantic validation (taxonomy and relation rules)
   lives in a separate `validate` module, because types cannot express it anyway.
3. **Taxonomy is data.** Dimensions and communicative functions are loaded from a packaged data file, not hard-coded as Python
   enums. Editions (2012, later 2020) and project-specific extensions then need no code changes.
4. **Primary data and annotation are separate.** Stand-off annotation, as in the standard: annotations anchor into media and never embed it.
5. **Multimodality is first-class.** A functional segment is made of components, each with a modality, an anchor and a producing
   participant. Text-only conversations are the special case of a single speech/text component.

## 2. Package layout (planned)

```
src/diamlkit/
    model.py        # dataclasses from section 3
    taxonomy.py     # Taxonomy, Dimension, CommunicativeFunction + loader
    data/
        iso24617-2-2012.yaml   # (or .json) taxonomy data
    validate.py     # semantic validation, returns a list of Issue objects
    io/
        diaml_xml.py   # DiAML-style XML read/write
        json_io.py     # JSON read/write (not named json.py, to avoid shadowing the stdlib)
        errors.py      # FormatError
tests/
docs/design.md
```

## 3. Data model

### 3.1 Primary data

```python
@dataclass(frozen=True)
class Participant:
    id: str
    name: str | None = None
    role: str | None = None            # e.g. "speaker", "interviewer"

@dataclass(frozen=True)
class Media:
    id: str
    uri: str
    kind: Literal["audio", "video", "text"]

class Modality(str, Enum):             # open set: custom values allowed as plain str
    SPEECH = "speech"
    GESTURE = "gesture"
    GAZE = "gaze"
    FACE = "face"
    POSTURE = "posture"
    TEXT = "text"
    OTHER = "other"

@dataclass(frozen=True)
class TimeSpan:                        # integer milliseconds (matches ELAN, avoids float equality)
    media_id: str
    start_ms: int
    end_ms: int

@dataclass(frozen=True)
class CharSpan:                        # text sources
    media_id: str
    start: int
    end: int

@dataclass(frozen=True)
class Component:                       # one contiguous piece of behaviour
    anchor: TimeSpan | CharSpan
    modality: Modality | str
    participant_id: str                # who produced it

@dataclass(frozen=True)
class FunctionalSegment:               # ISO "functional segment" (markable)
    id: str
    components: tuple[Component, ...]  # discontinuous and multimodal allowed
    text: str | None = None            # optional transcript of the verbal content

@dataclass(frozen=True)
class Conversation:
    id: str
    participants: tuple[Participant, ...]
    media: tuple[Media, ...]
    language: str | None = None
```

### 3.2 Annotation

```python
@dataclass(frozen=True)
class Qualifiers:
    certainty: Literal["certain", "uncertain"] | None = None
    conditionality: Literal["conditional", "unconditional"] | None = None
    sentiment: str | None = None       # open vocabulary

@dataclass(frozen=True)
class Provenance:                      # supports later annotation assistance
    source: Literal["human", "model", "rule", "import"]
    annotator: str | None = None
    confidence: float | None = None
    status: Literal["proposed", "accepted", "rejected"] = "accepted"

@dataclass(frozen=True)
class DialogueAct:
    id: str
    segment_ids: tuple[str, ...]       # usually one; may be several
    sender_id: str
    addressee_ids: tuple[str, ...]
    dimension: str                     # taxonomy id, validated rather than enumerated
    function: str                      # taxonomy id
    other_participant_ids: tuple[str, ...] = ()
    qualifiers: Qualifiers = Qualifiers()
    provenance: Provenance | None = None

@dataclass(frozen=True)
class FunctionalDependence:            # e.g. an answer depends on a question
    dact_id: str
    antecedent_ids: tuple[str, ...]

@dataclass(frozen=True)
class FeedbackDependence:              # feedback is about earlier segments
    dact_id: str
    segment_ids: tuple[str, ...]

@dataclass(frozen=True)
class RhetoricalLink:
    relation: str                      # open vocabulary, see 4.4
    antecedent_id: str
    relatum_id: str

@dataclass(frozen=True)
class Annotation:                      # the "document"
    conversation: Conversation
    segments: tuple[FunctionalSegment, ...]
    dialogue_acts: tuple[DialogueAct, ...]
    functional_dependences: tuple[FunctionalDependence, ...] = ()
    feedback_dependences: tuple[FeedbackDependence, ...] = ()
    rhetorical_links: tuple[RhetoricalLink, ...] = ()
    taxonomy: str = "iso24617-2:2012"  # taxonomy edition the annotation uses
```

`Annotation` additionally offers lookup helpers backed by id indexes (`act(id)`, `segment(id)`, `acts_in_segment(id)`,
`participant(id)`), built lazily and not part of equality.

### 3.3 Design decisions

- **Multifunctionality.** One segment can carry several `DialogueAct`s, each with its own dimension and function.
  A single act has exactly one dimension and one function.
- **Multimodality.** Carried by `Component.modality` and the anchors. A nod plus "mm-hm" is one segment with two components.
- **Participant per component, not per segment.** Allows collaborative completions where several participants produce parts of one
  segment. Open question: if this proves unnecessary, move `participant_id` to the segment (see section 7).
- **Time as integer milliseconds.**
- **Provenance is optional** on acts; it costs nothing now and lets suggested annotations be added later without model changes.
- **Immutability.** Edits produce new objects (`dataclasses.replace`). Mutating helpers, if needed, go on a builder, not on the model.

## 4. Taxonomy

### 4.1 Types

```python
@dataclass(frozen=True)
class Dimension:
    id: str
    label: str
    definition: str = ""

@dataclass(frozen=True)
class CommunicativeFunction:
    id: str
    label: str
    parent: str | None                 # hierarchy, e.g. "answer" -> "inform"
    dimension: str | None              # None = general-purpose (usable in any dimension)
    definition: str = ""
    examples: tuple[str, ...] = ()
    responsive_to: str | None = None   # function (family) of the expected antecedent, e.g. "question"
    needs_feedback_target: bool = False

class Taxonomy:
    edition: str
    dimensions: Mapping[str, Dimension]
    functions: Mapping[str, CommunicativeFunction]

    @classmethod
    def load(cls, edition: str = "iso24617-2:2012") -> "Taxonomy": ...
    def is_a(self, function: str, ancestor: str) -> bool: ...
    def allowed(self, function: str, dimension: str) -> bool: ...
    def functions_for(self, dimension: str) -> list[CommunicativeFunction]: ...
    def extend(self, other_data) -> "Taxonomy": ...   # project-specific additions
```

**Rule behind `allowed`:** a general-purpose function (`dimension is None`) is allowed in every dimension;
a dimension-specific function is allowed only in its own dimension.

### 4.2 Dimensions

Task, auto-feedback, allo-feedback, turn management, time management, discourse structuring, social obligations management,
own communication management, partner communication management, contact management **[verify: whether contact management is
part of ISO 24617-2:2012 or only of DIT++ / how the standard counts its dimensions]**.

### 4.3 Communicative functions (2012) **[verify all]**

General-purpose, hierarchical:

- Information seeking: `question` -> `propositionalQuestion`, `setQuestion`, `choiceQuestion`, `checkQuestion`
- Information providing: `inform` -> `agreement`, `disagreement`, `correction`, `answer` -> (`confirm`, `disconfirm`)
- Commissives: `commissive` -> `offer`, `promise`, `addressRequest` -> (`acceptRequest`, `declineRequest`),
  `addressSuggestion` -> (`acceptSuggestion`, `declineSuggestion`)
- Directives: `directive` -> `request`, `instruct`, `suggest`, `addressOffer` -> (`acceptOffer`, `declineOffer`)

Dimension-specific:

| Dimension | Functions |
|---|---|
| Auto-feedback | `autoPositive`, `autoNegative` |
| Allo-feedback | `alloPositive`, `alloNegative`, `feedbackElicitation` |
| Turn management | `turnAccept`, `turnAssign`, `turnGrab`, `turnKeep`, `turnRelease`, `turnTake` |
| Time management | `stalling`, `pausing` |
| Discourse structuring | `interactionStructuring`, `opening` |
| Social obligations management | `initialGreeting`, `returnGreeting`, `initialSelfIntroduction`, `returnSelfIntroduction`, `apology`, `acceptApology`, `thanking`, `acceptThanking`, `initialGoodbye`, `returnGoodbye` |
| Own communication management | `selfCorrection`, `selfError`, `retraction` |
| Partner communication management | `completion`, `correctMisspeaking` |
| Contact management | `contactCheck`, `contactIndication` |

Responsiveness metadata (`responsive_to`) to encode, e.g.: `answer` -> `question`; `confirm`/`disconfirm` -> `checkQuestion` or
`propositionalQuestion`; `accept*`/`decline*` -> the matching initiating function (`request`, `suggest`, `offer`);
`returnGreeting` -> `initialGreeting`; `acceptApology` -> `apology`; `acceptThanking` -> `thanking`; `returnGoodbye` -> `initialGoodbye`.
**[verify]**

### 4.4 Qualifiers and rhetorical relations

- Qualifiers: certainty, conditionality, sentiment (as in `Qualifiers`).
- Rhetorical relations come from a separate standard (ISO 24617-8, DR-Core). The vocabulary is kept open: `RhetoricalLink.relation`
  is a free string, and the taxonomy data file ships a small default list.

### 4.5 Data file format

YAML or JSON, one file per edition, shaped like:

```yaml
edition: "iso24617-2:2012"
dimensions:
  - {id: task, label: Task}
functions:
  - {id: inform, label: Inform, parent: null, dimension: null}
  - {id: answer, label: Answer, parent: inform, dimension: null, responsive_to: question}
  - {id: turnTake, label: Turn take, parent: null, dimension: turnManagement}
```

To keep the zero-dependency goal, JSON is the safer choice (stdlib `json`); YAML would need PyYAML. Decision: **JSON** unless
readability of the data file turns out to matter more.

## 5. Validation (`validate.py`)

`validate(annotation, taxonomy=None) -> list[Issue]`, where `Issue` has a severity (`error` / `warning`), a code, a message and
the offending object id. Nothing raises; callers decide what to do.

Checks, in rough priority order:

1. **Referential integrity.** Every referenced id exists: segments, participants, media, acts. Ids are unique.
2. **Taxonomy.** Function and dimension exist in the taxonomy; `allowed(function, dimension)` holds.
3. **Relations.**
   - Every function with `responsive_to` has a `FunctionalDependence` whose antecedent has a matching function (via `is_a`). Warning if missing, error if the antecedent has the wrong function.
   - Functions with `needs_feedback_target` have a `FeedbackDependence`.
4. **Participants.** Sender is not among the addressees; each component's `participant_id` exists.
5. **Anchors.** `start < end`; spans reference existing media. Overlap between segments is allowed.
6. **Provenance.** Warn on acts with status `proposed` when validating with `for_export=True`.
7. **Extras added during implementation.** Globally unique ids (ids are shared across participants, media, segments and acts, as XML ids would be);
   `SENDER_NOT_IN_SEGMENT` warning when the sender produced none of the act's segment components; `ANCHOR_KIND_MISMATCH` for time spans on
   text media and character spans on non-text media; `EDITION_MISMATCH` warning; self-dependence errors.

Issue codes: `DUPLICATE_ID`, `UNKNOWN_PARTICIPANT`, `UNKNOWN_MEDIA`, `UNKNOWN_SEGMENT`, `UNKNOWN_ACT`, `UNKNOWN_DIMENSION`, `UNKNOWN_FUNCTION`,
`FUNCTION_NOT_ALLOWED`, `EMPTY_SEGMENT`, `NO_SEGMENT`, `BAD_SPAN`, `ANCHOR_KIND_MISMATCH`, `SENDER_IS_ADDRESSEE`, `SENDER_NOT_IN_SEGMENT`,
`SELF_DEPENDENCE`, `WRONG_ANTECEDENT_FUNCTION` (errors); `MISSING_FUNCTIONAL_DEPENDENCE`, `MISSING_FEEDBACK_DEPENDENCE`, `PROPOSED_ACT`,
`EDITION_MISMATCH` (warnings, plus `SENDER_NOT_IN_SEGMENT`).

## 5b. Incremental builder (`builder.py`)

`AnnotationBuilder` is a mutable session for annotating as a conversation unfolds: `add_participant`, `add_media`, `segment` / `text_segment` /
`add_segment`, `act`, `link`, `rhetorical`, `remove_act`, `remove_segment`, `undo`, `check`, `build`, `save`, and `from_annotation` to resume.
Ids are generated (`fs1`, `da1`, ...). Defaults: sender = the single producer of the segment(s); addressees = all other participants;
dimension = the function's own dimension, or `task` for general-purpose functions. Operations are checked eagerly (unknown ids,
taxonomy, antecedent function) and raise `AnnotationError` without changing state; softer problems (missing dependences) show up in `check()`.
The constructor's setup (initial participants/media) is not undoable.

## 5c. Queries and tabular export (`query.py`, `tabular.py`)

Read-only helpers over any `Annotation` (also a partial one from `builder.build()`): `find_acts` (sender, addressee, dimension, function with
subtypes, segment, modality, status), `timeline`, `last_act`, `act_time_range`, `antecedents`, `responses`, `feedback_on`, `open_acts`, `count_acts`,
`count_modalities`. `open_acts` uses the taxonomy's `responsive_to` data: an act is open if its function is a response target (question, request,
offer, greeting, ...) and no non-rejected act depends on it; each result lists the fitting response functions. `to_records` / `to_component_records` /
`to_csv` give flat views for pandas and CSV. Annotations are stand-off and store no transcript text, so `to_records` accepts transcript text from the
caller (`text=` mapping or callable). Whether segments should carry their own text is an open question (section 7).

## 5d. Pluggable annotation logic (`annotators.py`)

The decision "which dialogue acts does this segment carry?" is injected, not built in. An annotator is an object with `propose(context)` (structural
`Annotator` / `AsyncAnnotator` protocols; optional `AnnotatorBase` / `AsyncAnnotatorBase` abstract classes) or a plain callable. It receives an
immutable `AnnotationContext` (annotation snapshot, target segment, taxonomy, open acts, helpers for text, speakers and recent acts) and returns
`ActProposal`s. `annotate` / `aannotate` call it once per target segment (default: segments without acts), apply each proposal through the builder
(so all validation applies), attach provenance (`source` and `name` attributes of the annotator, the proposal's confidence and status) and return an
`AnnotateResult` with the added act ids and the `Rejection`s (reason included) of proposals the builder refused; `strict=True` raises instead.
Proposals default to status `proposed`; review is `builder.set_status(act, "accepted" | "rejected")`. Annotator exceptions propagate. Segmentation
(who creates the segments) stays with the caller; a `Segmenter` plug-in could follow the same pattern.

## 5e. Pluggable segmentation (`segmenters.py`)

Mirror of 5d for the question "where are the functional segments?". A segmenter (object with `propose(context)`, sync or async, `SegmenterBase`
subclass, or function) gets a `SegmentationContext` (annotation snapshot, the caller's untouched `raw` input, participants, media) and returns
`SegmentProposal`s made of `ComponentProposal`s (time span or character span, modality, participant), so multimodal and discontinuous segments are
expressible. `segment` / `asegment` add valid proposals through the builder and report `SegmentRejection`s; `process` / `aprocess` chain segmentation
and annotation and annotate exactly the new segments. `RawTurn` / `RawEvent` are optional conveniences; `SentenceSegmenter` is a deliberately simple
reference implementation (time spans are divided in proportion to character positions, which a segmenter with word timings should replace).
Segments carry no provenance in the model, so segmenter output is not marked as proposed.

## 5f. Command line and interactive session (`cli.py`, `repl.py`)

`diamlkit` (console script, also `python -m diamlkit`) offers `validate`, `show`, `stats`, `convert`, `csv`, `taxonomy`, `new` and `annotate`; errors exit with
status 2 and `error: ...` on stderr, `validate` exits 1 on errors (or warnings with `--strict`). `annotate` runs `InteractiveSession`: a line loop over an
`AnnotationBuilder` with injectable `read`/`write`. Utterances are `participant: text` (text transcript mode: char spans over a sidecar `FILE.txt`, to which the
text is appended) or `participant@start-end: text` (media mode). Segmentation is a segmenter plug-in (default: one segment per utterance) and annotation is either an
injected annotator (acts arrive as `proposed`, reviewed with `:accept` / `:reject`) or the human prompt (`function key=value ...`, provenance `human`, `re=` linked
automatically when exactly one open act fits). `--annotator` / `--segmenter` take `module:name` (class, instance or function) and execute that code. The file is saved
only when the annotation changed; an `.eaf` input needs `-o` and is never overwritten. Limits: line-based, no editing of transcript text in the sidecar when undoing,
async plug-ins run through `asyncio.run` per call.

## 6. I/O

Implemented in `diamlkit.io`: `json_io` and `diaml_xml` each offer `dumps`/`loads`/`dump`/`load`, and `load_annotation`/`save_annotation`
choose the format from the file suffix (`.json`, `.xml`, `.diaml`). Malformed input raises `FormatError`. Round trips
(JSON <-> model <-> XML) are covered by tests.

**XML layout.** Root `<diaml xmlns="http://www.iso.org/diaml/">` with `dialogueAct` (attributes `xml:id`, `target`, `sender`, `addressee`,
`otherParticipant`, `dimension`, `communicativeFunction`, `certainty`, `conditionality`, `sentiment`; references are `#id`, space-separated for lists),
`functionalDependence` (`dact`, `functionalAntecedent`), `feedbackDependence` (`dact`, `feedbackTarget`) and `rhetoricalLink`
(`dact` = relatum, `rhetoAntecedent`, `rhetoRel`). Everything the standard does not define lives in the extension namespace
`urn:diamlkit:1` (prefix `dk`): `dk:conversation` (participants, media), `dk:markable`/`dk:component` (multimodal anchors) and provenance attributes.

**UNVERIFIED:** the DiAML element/attribute names are from memory of the standard and must be checked against a reference (see section 7).
Known limitations: ids must be valid XML names (no spaces or colons, not starting with a digit) for XML output; a pure-standard DiAML
file without `dk:conversation` and `dk:markable` is not loadable; parsing uses `xml.etree` and is not hardened against hostile XML.

**ELAN (`io/elan.py`, `.eaf`).** Implemented with a documented profile (full description in the module docstring): component tiers per
(participant, modality) with the segment transcript on each segment's first component, `<tier>@segment` symbolic-association tiers that carry segment
ids, and `<tier>.<dimension>` act tiers (symbolic association, `.2`, `.3` when several acts of one dimension share a parent annotation) whose values are
`function; id=..; re=..; ...`. What ELAN cannot express (participants, ordering, rhetorical links, media ids) lives in header `PROPERTY` entries.
Round trips are exact; annotations added in ELAN (new utterances, bare act labels) are imported with fresh ids; plain ELAN files import as
segments only (`tier_participants` / `tier_modalities` options). Limitations: time-aligned components only (character spans raise `FormatError`);
`""` and `None` text are not distinguished; dependences return in act order. **Not yet verified against ELAN itself or the EAF XSD** (the schema could
not be fetched here): open an exported file in ELAN before relying on it. TextGrid and WebVTT/SRT converters come later.

## 7. Open questions

1. **Participant per component vs per segment.** Currently per component (supports collaborative completions).
2. **Exact DiAML XML layout**: implemented from memory (section 6); check against the standard or reference DiAML files and fix names/attributes. Also decide how to import pure-standard DiAML documents that lack the `dk:` primary-data parts.
3. **Taxonomy data file format.** JSON proposed (section 4.5).
4. **2020 overlay.** Mechanism for editions that differ in a few functions; likely `Taxonomy.load("iso24617-2:2020")` building on 2012 data.
5. ~~Transcript text~~ (resolved): `FunctionalSegment.text` is an optional transcript of the segment's verbal content. It is a convenience copy (stand-off principle still holds: the media remains the primary data), stored in JSON (`text`) and XML (`dk:text` child of `dk:markable`), settable via `builder.segment(..., text=)` / `builder.set_text`, used by `to_records`, `query.act_text` and `find_acts(text_contains=)`.
6. **Segmentation conventions** for non-verbal components (when does a gesture start/end a functional segment?). Probably a
   documentation and annotator-guideline matter more than a code matter.

## 8. Milestones

1. `model.py` + `taxonomy.py` + JSON taxonomy data for 2012, with tests.
2. `validate.py`.
3. (done) JSON I/O and DiAML-style XML I/O with round-trip tests.
4. (done) ELAN import/export (section 6), pluggable segmentation (5e), CLI and interactive session (5f).
5. Annotation assistance (pre-segmentation, suggestions, agreement metrics).
