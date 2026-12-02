# Installation

diamlkit is not yet on PyPI. Install it from a clone of the repository.

```powershell
git clone https://github.com/thomaskoelman/Diamlkit.git
cd Diamlkit
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"             # "[dev]" adds pytest; use plain "." if you only want to use it
```

Check that it works:

```powershell
python -c "import diamlkit; print(diamlkit.__version__)"
diamlkit taxonomy --search greet
pytest
```

The `diamlkit` command is installed with the package. `python -m diamlkit` does the same thing.

Without installing, you can run from the repository root with `PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH = "src"`).

## Requirements

- Python 3.10 or newer
- No runtime dependencies. `pandas` is only needed if you want a DataFrame from `to_records()`.
