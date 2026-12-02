# Command Line

After `pip install -e .` the `diamlkit` command is available (also `python -m diamlkit`).

| Command | What it does |
|---|---|
| `diamlkit validate FILE [--for-export] [--strict]` | Check an annotation. Exit status 1 on errors, or on warnings too with `--strict`. |
| `diamlkit show FILE` | Print a readable listing. |
| `diamlkit stats FILE` | Counts by dimension, function, sender, status and modality, plus open acts. |
| `diamlkit convert SRC DST` | Convert between `.json`, `.xml`/`.diaml` and `.eaf`. |
| `diamlkit csv FILE OUT.csv [--components]` | Flat export for spreadsheets. `--components` writes one row per component. |
| `diamlkit taxonomy [--dimension D] [--search TEXT]` | List communicative functions. |
| `diamlkit new FILE --participants A B [--media talk.mp4]` | Create an empty annotation file. |
| `diamlkit annotate FILE ...` | Interactive annotation session. See [Interactive Session](Interactive-Session). |

Errors print `error: ...` and exit with status 2.

## Examples

```powershell
diamlkit new talk.json --participants A B --media talk.mp4
diamlkit annotate talk.json                 # type utterances and acts
diamlkit show talk.json
diamlkit stats talk.json
```

```
conversation shop-001: 2 participants, 6 segments, 6 acts
by dimension: socialObligationsManagement 3, task 2, alloFeedback 1
by function: initialGreeting 1, returnGreeting 1, propositionalQuestion 1, confirm 1, thanking 1, alloPositive 1
by sender: customer 3, clerk 3
by status: accepted 5, rejected 1
modalities: speech 5, gesture 1
open acts: 0
```

```powershell
diamlkit validate talk.json --for-export --strict   # use in CI or before sharing
diamlkit convert talk.json talk.eaf                 # open in ELAN
diamlkit convert session.eaf session.json
diamlkit csv talk.json acts.csv
diamlkit taxonomy --search question
```
