import importlib.util
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "shop_flow.py"


def test_shop_flow_example_runs(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("shop_flow", EXAMPLE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(tmp_path)
    out = capsys.readouterr().out
    assert "fs3 customer 'Is the blue one in stock?'" in out
    assert "da5  customer -> clerk  socialObligationsManagement/thanking  <rejected>" in out
    assert "da6  clerk -> customer  alloFeedback/alloPositive  feedback on fs3" in out
    assert "issues: []" in out and "round trip equal: True" in out
    assert (tmp_path / "shop.json").exists() and (tmp_path / "shop.xml").exists()
