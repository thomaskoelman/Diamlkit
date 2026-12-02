import pytest

from diamlkit import CommunicativeFunction, Dimension, Taxonomy, TaxonomyError


@pytest.fixture(scope="module")
def tax() -> Taxonomy:
    return Taxonomy.load("iso24617-2:2012")


def test_load_default(tax):
    assert Taxonomy.load().edition == tax.edition == "iso24617-2:2012"
    assert "task" in tax.dimensions and "answer" in tax.functions


def test_unknown_edition():
    with pytest.raises(TaxonomyError):
        Taxonomy.load("iso24617-2:1999")


def test_is_a(tax):
    assert tax.is_a("confirm", "answer")
    assert tax.is_a("confirm", "inform")
    assert tax.is_a("confirm", "confirm")
    assert not tax.is_a("inform", "confirm")
    assert not tax.is_a("acceptRequest", "inform")
    assert not tax.is_a("nonsense", "inform")


def test_ancestors_children(tax):
    assert tax.ancestors("confirm") == ["answer", "inform"]
    assert {f.id for f in tax.children("answer")} == {"confirm", "disconfirm"}


def test_allowed(tax):
    assert tax.allowed("inform", "task")             # general-purpose anywhere
    assert tax.allowed("inform", "autoFeedback")
    assert tax.allowed("turnTake", "turnManagement")
    assert not tax.allowed("turnTake", "task")       # dimension-specific
    assert not tax.allowed("turnTake", "nonsense")
    assert not tax.allowed("nonsense", "task")


def test_functions_for(tax):
    ids = {f.id for f in tax.functions_for("timeManagement")}
    assert {"stalling", "pausing", "inform", "question"} <= ids
    assert "turnTake" not in ids
    task_ids = {f.id for f in tax.functions_for("task")}
    assert all(tax.functions[i].dimension is None for i in task_ids)


def test_responsive_and_feedback_metadata(tax):
    assert tax.functions["answer"].responsive_to == "question"
    assert tax.functions["acceptApology"].responsive_to == "apology"
    assert tax.functions["autoNegative"].needs_feedback_target


def test_extend(tax):
    ext = tax.extend(
        dimensions=[Dimension("gazeCoordination", "Gaze coordination")],
        functions=[CommunicativeFunction("gazeSignal", "Gaze signal", dimension="gazeCoordination")],
    )
    assert ext.allowed("gazeSignal", "gazeCoordination")
    assert "gazeSignal" not in tax.functions  # original untouched


@pytest.mark.parametrize(
    "fn",
    [
        CommunicativeFunction("x", "X", parent="missing"),
        CommunicativeFunction("x", "X", dimension="missing"),
        CommunicativeFunction("x", "X", responsive_to="missing"),
    ],
)
def test_inconsistent_data_rejected(fn):
    with pytest.raises(TaxonomyError):
        Taxonomy("t", [Dimension("d", "D")], [fn])


def test_cycle_and_duplicates_rejected():
    a = CommunicativeFunction("a", "A", parent="b")
    b = CommunicativeFunction("b", "B", parent="a")
    with pytest.raises(TaxonomyError):
        Taxonomy("t", [], [a, b])
    with pytest.raises(TaxonomyError):
        Taxonomy("t", [], [CommunicativeFunction("a", "A"), CommunicativeFunction("a", "A")])


def test_malformed_dict():
    with pytest.raises(TaxonomyError):
        Taxonomy.from_dict({"edition": "t"})
