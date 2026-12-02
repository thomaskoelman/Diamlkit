# diamlkit

diamlkit is a Python toolkit for annotating (multimodal) conversations with dialogue acts according to
**ISO 24617-2 (DiAML, Dialogue Act Markup Language)**. It has no runtime dependencies and needs Python 3.10 or newer.

> **Status: early (version 0.0.1).** The taxonomy was compiled from memory of the standard and is not yet verified
> against it. The ELAN export follows the EAF 3.0 structure but has not been checked in ELAN itself. See
> [Known Limitations](Known-Limitations).

## What it does

| You want to ... | Use | Page |
|---|---|---|
| Build an annotation step by step, in code | `AnnotationBuilder` | [Annotation Builder](Annotation-Builder) |
| Annotate by typing in a terminal | `diamlkit annotate` | [Interactive Session](Interactive-Session) |
| Inspect, validate, convert or export files | the `diamlkit` command | [Command Line](Command-Line) |
| Let your own logic (rules, an LLM, a classifier) propose acts | annotators | [Plugging In Annotators](Plugging-In-Annotators) |
| Let your own logic decide where segments begin and end | segmenters | [Plugging In Segmenters](Plugging-In-Segmenters) |
| Work with ELAN files | `.eaf` import and export | [ELAN](ELAN) |
| Ask questions of an annotation, or get a table | `query`, `to_records`, `to_csv` | [Querying and Export](Querying-and-Export) |
| Check an annotation for mistakes | `validate` | [Validation](Validation) |
| Look up dimensions and communicative functions | the taxonomy | [Concepts and Taxonomy](Concepts-and-Taxonomy) |

## Where to start

1. [Installation](Installation)
2. [Quick Start](Quick-Start), about five minutes
3. [Concepts and Taxonomy](Concepts-and-Taxonomy), if the terms (segment, act, dimension) are new to you

## Key design points

- **Stand-off annotation.** Annotations point into media (time spans) or text (character spans). They do not contain it.
- **Multimodal.** A functional segment is made of components, each with a modality (speech, gesture, gaze, ...), an anchor and a producing participant.
- **Mistakes are rejected immediately.** The builder checks every step (unknown function, wrong dimension, answer to a non-question) and leaves the session unchanged on error.
- **diamlkit does not decide what the acts are.** You inject that logic (see [Plugging In Annotators](Plugging-In-Annotators)). A human can always review the result.
- **Formats:** JSON, DiAML-style XML, ELAN `.eaf` and CSV.
