import dataclasses

import pytest

from diamlkit import DialogueAct, Modality
from helpers import make_annotation


def test_lookups():
    ann = make_annotation()
    assert ann.act("da2").function == "confirm"
    assert ann.segment("fs2").components[1].modality is Modality.GESTURE
    assert ann.participant("p1").id == "p1"
    assert [a.id for a in ann.acts_in_segment("fs1")] == ["da1"]
    assert [a.id for a in ann.acts_by_sender("p2")] == ["da2"]


def test_frozen_and_replace():
    ann = make_annotation()
    with pytest.raises(dataclasses.FrozenInstanceError):
        ann.act("da1").function = "inform"  # type: ignore[misc]
    changed = dataclasses.replace(ann.act("da1"), function="checkQuestion")
    assert changed.function == "checkQuestion" and ann.act("da1").function == "propositionalQuestion"


def test_equality_ignores_lookup_cache():
    a, b = make_annotation(), make_annotation()
    a.act("da1")  # populate cache on one only
    assert a == b


def test_multifunctionality():
    ann = make_annotation()
    extra = DialogueAct("da3", ("fs2",), "p2", ("p1",), "autoFeedback", "autoPositive")
    ann2 = dataclasses.replace(ann, dialogue_acts=ann.dialogue_acts + (extra,))
    assert {a.id for a in ann2.acts_in_segment("fs2")} == {"da2", "da3"}
