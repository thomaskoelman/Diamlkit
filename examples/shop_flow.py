"""End-to-end annotation flow: live annotation with an injected policy, review, queries, export.

Run from the repository root:

    pip install -e .          # or: PYTHONPATH=src python examples/shop_flow.py
    python examples/shop_flow.py

The "policy" below is a toy rule-based annotator. Replace it with an LLM wrapper or an
interface that asks a person; the rest of the flow stays the same.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from diamlkit import (
    ActProposal, AnnotationBuilder, AnnotatorBase, Modality, annotate, load_annotation, query,
    to_records,
)


class ShopPolicy(AnnotatorBase):
    """Proposes acts from the transcript text and from what is still awaiting a response."""

    source, name = "rule", "shop-policy-v1"        # recorded in each act's provenance

    def propose(self, ctx):
        text = (ctx.text() or "").lower().strip()
        waiting = ctx.open_acts_for(ctx.speakers()[0])   # acts this speaker may be answering
        greetings = [o.act.id for o in waiting if o.act.function == "initialGreeting"]
        if text.startswith(("hello", "hi")):
            fn = "returnGreeting" if greetings else "initialGreeting"
            return [ActProposal(fn, responds_to=greetings, confidence=0.95)]
        if text.endswith("?"):
            fn = "propositionalQuestion" if text.startswith(("is", "do", "can")) else "setQuestion"
            return [ActProposal(fn, confidence=0.8)]
        if text.startswith("yes") and waiting:
            return [ActProposal("confirm", responds_to=waiting[0].act.id, confidence=0.7)]
        if text.startswith("thank"):
            return [ActProposal("thanking", confidence=0.9)]
        return [ActProposal("inform", confidence=0.4)]


STREAM = [  # (speaker, start_ms, end_ms, transcript)
    ("customer", 0, 700, "Hello!"),
    ("clerk", 900, 1500, "Hi there."),
    ("customer", 2000, 3600, "Is the blue one in stock?"),
    ("clerk", 4200, 4900, "Yes, we have two."),
    ("customer", 5400, 6000, "Thanks."),
]


def main(out_dir: Path | None = None) -> None:
    # 1. Start with an empty conversation.
    b = AnnotationBuilder("shop-001", ["customer", "clerk"], language="en")
    b.add_media("v", "shop.mp4", "video")

    # 2. The conversation unfolds: each utterance becomes a segment, then the annotator acts on it.
    for who, start, end, text in STREAM:
        sid = b.segment(who, start, end, text=text)
        result = annotate(b, ShopPolicy(), sid)
        added = [b.build().act(a).function for a in result.added]
        print(f"{sid} {who:8} {text!r:28} -> {added}   open: "
              f"{[o.act.function for o in b.open_acts()]}")

    # 3. A non-verbal signal added by hand: the clerk nods while answering, which is
    #    positive feedback on the customer's question (a multimodal, text-less segment).
    nod = b.time_component("clerk", 4300, 4700, modality=Modality.GESTURE)
    b.act(b.add_segment([nod]), "alloPositive", sender="clerk", addressees="customer",
          feedback_on="fs3")

    # 4. Review: a human accepts the proposals, except one that is rejected.
    for act in b.build().dialogue_acts:
        b.set_status(act.id, "rejected" if act.function == "thanking" else "accepted")
    print("\n--- after review ---")
    print(b)
    print("\nissues:", [str(i) for i in b.check(for_export=True)])

    # 5. Query and export.
    ann = b.build()
    print("\nclerk's acts:", [a.function for a in query.find_acts(ann, sender="clerk")])
    print("acts per dimension:", dict(query.count_acts(ann, "dimension")))
    print("still open:", [o.act.function for o in b.open_acts()])

    folder = out_dir or Path(tempfile.mkdtemp(prefix="diamlkit-example-"))
    for name in ("shop.json", "shop.xml"):
        b.save(folder / name)
    print("round trip equal:", all(load_annotation(folder / n) == ann for n in ("shop.json", "shop.xml")))
    print(f"saved to {folder}")
    for r in to_records(ann)[:3]:
        print({k: r[k] for k in ("act_id", "sender", "function", "responds_to", "status", "text")})


if __name__ == "__main__":
    main()
