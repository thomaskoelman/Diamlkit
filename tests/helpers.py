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
