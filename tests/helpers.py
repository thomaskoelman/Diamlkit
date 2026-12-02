from diamlkit import (
    Annotation, Component, Conversation, DialogueAct, FunctionalDependence,
    FunctionalSegment, Media, Modality, Participant, TimeSpan,
)


def make_annotation() -> Annotation:
    conv = Conversation(
        id="c1",
        participants=(Participant("p1"), Participant("p2")),
        media=(Media("m1", "video.mp4", "video"),),
    )
    s1 = FunctionalSegment("fs1", (Component(TimeSpan("m1", 0, 1000), Modality.SPEECH, "p1"),))
    s2 = FunctionalSegment(
        "fs2",
        (
            Component(TimeSpan("m1", 1200, 1500), Modality.SPEECH, "p2"),
            Component(TimeSpan("m1", 1250, 1400), Modality.GESTURE, "p2"),
        ),
    )
    q = DialogueAct("da1", ("fs1",), "p1", ("p2",), "task", "propositionalQuestion")
    a = DialogueAct("da2", ("fs2",), "p2", ("p1",), "task", "confirm")
    return Annotation(conv, (s1, s2), (q, a), (FunctionalDependence("da2", ("da1",)),))


def make_rich_annotation():
    """Exercises every feature of the model (for round-trip tests)."""
    from diamlkit import (
        CharSpan, FeedbackDependence, Provenance, Qualifiers, RhetoricalLink,
    )

    conv = Conversation(
        id="c1",
        language="nl",
        participants=(Participant("p1", "Anna", "interviewer"), Participant("p2", "Bram"),
                      Participant("p3")),
        media=(Media("m1", "talk.mp4", "video"), Media("t1", "talk.txt", "text")),
    )
    segs = (
        FunctionalSegment("fs1", (Component(TimeSpan("m1", 0, 900), Modality.SPEECH, "p1"),)),
        FunctionalSegment("fs2", (
            Component(TimeSpan("m1", 1000, 1500), Modality.SPEECH, "p2"),
            Component(TimeSpan("m1", 1100, 1400), "head-nod", "p2"),     # custom modality
            Component(TimeSpan("m1", 1700, 1900), Modality.SPEECH, "p2"),  # discontinuous
        )),
        FunctionalSegment("fs3", (Component(CharSpan("t1", 10, 42), Modality.TEXT, "p3"),)),
    )
    acts = (
        DialogueAct("da1", ("fs1",), "p1", ("p2", "p3"), "task", "propositionalQuestion"),
        DialogueAct("da2", ("fs2",), "p2", ("p1",), "task", "answer",
                    qualifiers=Qualifiers(certainty="uncertain", conditionality="conditional",
                                          sentiment="hesitant"),
                    provenance=Provenance("model", "gpt", 0.75, "proposed")),
        DialogueAct("da3", ("fs2",), "p2", ("p1",), "autoFeedback", "autoPositive",
                    other_participant_ids=("p3",), provenance=Provenance("human", "tk")),
        DialogueAct("da4", ("fs2", "fs3"), "p2", ("p1",), "turnManagement", "turnKeep"),
    )
    return Annotation(
        conv, segs, acts,
        functional_dependences=(FunctionalDependence("da2", ("da1",)),),
        feedback_dependences=(FeedbackDependence("da3", ("fs1", "fs3")),),
        rhetorical_links=(RhetoricalLink("explanation", "da1", "da2"),),
    )
