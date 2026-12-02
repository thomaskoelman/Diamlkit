# Interactive Session

`diamlkit annotate FILE` is a line-based session for annotating by typing. It creates `FILE` if needed
(give `--participants`), continues it otherwise, and saves after every change.

```powershell
diamlkit annotate shop.json --participants customer clerk
diamlkit annotate shop.json                                   # continue later
diamlkit annotate shop.json --annotator mymodule:MyAnnotator  # let your logic propose acts
diamlkit annotate session.eaf -o session_acts.eaf             # .eaf input is never overwritten
```

## Typing utterances

| Mode | Syntax | Anchors to |
|---|---|---|
| Text transcript | `customer: Is the blue one in stock?` | character spans in a text file kept next to the annotation (`FILE.txt`) |
| Time-aligned media | `clerk@4200-4900: Yes, we have two.` | a time span in milliseconds |

After each utterance you get an `act>` prompt. Enter acts one per line, then an empty line for the next utterance.

```
> customer: Is the blue one in stock?
fs3  customer text chars 17-42  "Is the blue one in stock?"
  act> propositionalQuestion
  da3  customer -> clerk  task/propositionalQuestion
  act>
> clerk: Yes, we have two.
  awaiting your response: da3 propositionalQuestion (-> answer, confirm, disconfirm)
  act> confirm cert=uncertain
  (linked to da3; override with re=...)
  da4  clerk -> customer  task/confirm [uncertain]  responds to da3
```

When exactly one open act fits, the response link is made for you.

## Act prompt syntax

```
<function> [dim=..] [re=da1,da2] [fb=fs1] [to=B,C] [from=A] [oth=C] [cert=..] [cond=..] [sent=..]
```

| Key | Meaning |
|---|---|
| `dim` | dimension |
| `re` | responds to (act ids) |
| `fb` | feedback on (segment ids) |
| `to` | addressees |
| `from` | sender |
| `oth` | other participants |
| `cert`, `cond`, `sent` | certainty, conditionality, sentiment |

## Commands

| Command | Does |
|---|---|
| `?` or `?term` | list or search communicative functions |
| `:help` | show help |
| `:show` | print the annotation |
| `:check` | validate |
| `:open [participant]` | acts awaiting a response |
| `:act SEG function ...` | add an act to an existing segment |
| `:text SEG new text` | change a segment's transcript |
| `:accept ID` or `:accept all` | accept proposed acts |
| `:reject ID` | reject an act |
| `:remove ID` | remove an act or segment |
| `:undo` | undo the last change |
| `:functions [dim]` | list functions |
| `:save`, `:quit` | save, or save and leave |

## With an injected annotator or segmenter

`--annotator module:Name` and `--segmenter module:Name` take a class, an instance or a function. Acts from an
annotator arrive as `proposed`. You review them with `:accept all` or `:reject da4`. With `--segmenter`, your code
decides how a turn is split into segments (the default is one segment per utterance).

> These options import and run your code. Treat them like any script you run.
