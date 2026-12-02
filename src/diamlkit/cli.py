"""Command line interface: ``diamlkit <command>`` (or ``python -m diamlkit``).

validate   check an annotation file           show      print it readably
stats      counts and open acts               convert   json / xml / diaml / eaf
csv        flat export for spreadsheets       taxonomy  list communicative functions
new        create an empty annotation file    annotate  interactive annotation session

``annotate`` takes ``--annotator module:Name`` and ``--segmenter module:Name`` to inject your
own logic (a class, an instance, or a function); this imports and runs your code.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import mimetypes
import sys
from collections.abc import Sequence
from pathlib import Path

from . import query
from .builder import AnnotationBuilder, AnnotationError, format_annotation
from .io import FormatError, load_annotation, save_annotation
from .model import Annotation
from .repl import InteractiveSession
from .tabular import to_csv
from .taxonomy import Taxonomy, TaxonomyError, format_taxonomy
from .validate import has_errors, validate


class CLIError(Exception):
    """A user-facing error: printed as ``error: ...`` with exit status 2."""


def load_plugin(spec: str):
    """Resolve ``module:attr`` (attr may be dotted). Classes are instantiated without arguments."""
    module_name, sep, attr = spec.partition(":")
    if not sep or not module_name or not attr:
        raise CLIError(f"plug-in must be written 'module:name', got {spec!r}")
    try:
        obj = importlib.import_module(module_name)
        for part in attr.split("."):
            obj = getattr(obj, part)
    except (ImportError, AttributeError) as e:
        raise CLIError(f"cannot load plug-in {spec!r}: {e}") from e
    if inspect.isclass(obj):
        try:
            obj = obj()
        except TypeError as e:
            raise CLIError(f"cannot instantiate plug-in {spec!r} without arguments: {e}") from e
    return obj


def _load(path: str) -> Annotation:
    if not Path(path).exists():
        raise CLIError(f"no such file: {path}")
    return load_annotation(path)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------


def cmd_validate(args: argparse.Namespace) -> int:
    ann = _load(args.file)
    issues = validate(ann, for_export=args.for_export)
    for i in issues:
        print(i)
    errors = sum(i.severity == "error" for i in issues)
    warnings = len(issues) - errors
    print(f"{errors} error(s), {warnings} warning(s)")
    return 1 if has_errors(issues) or (args.strict and warnings) else 0


def cmd_show(args: argparse.Namespace) -> int:
    print(format_annotation(_load(args.file)))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    ann = _load(args.file)
    conv = ann.conversation
    print(f"conversation {conv.id}: {len(conv.participants)} participants, "
          f"{len(ann.segments)} segments, {len(ann.dialogue_acts)} acts")
    for title, counter in (("by dimension", query.count_acts(ann, "dimension")),
                           ("by function", query.count_acts(ann, "function")),
                           ("by sender", query.count_acts(ann, "sender")),
                           ("by status", query.count_acts(ann, "status")),
                           ("modalities", query.count_modalities(ann))):
        if counter:
            print(f"{title}: " + ", ".join(f"{k} {v}" for k, v in counter.most_common()))
    pending = query.open_acts(ann)
    print(f"open acts: {len(pending)}" + ("" if not pending else
          " (" + ", ".join(f"{o.act.id} {o.act.function}" for o in pending) + ")"))
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    ann = _load(args.source)
    if Path(args.dest).exists() and not args.force:
        raise CLIError(f"{args.dest} exists (use --force to overwrite)")
    save_annotation(ann, args.dest)
    print(f"wrote {args.dest}")
    return 0


def cmd_csv(args: argparse.Namespace) -> int:
    to_csv(_load(args.file), args.out, components=args.components)
    print(f"wrote {args.out}")
    return 0


def cmd_taxonomy(args: argparse.Namespace) -> int:
    try:
        tax = Taxonomy.load(args.edition)
        print(format_taxonomy(tax, dimension=args.dimension, search=args.search))
    except TaxonomyError as e:
        raise CLIError(str(e)) from e
    return 0


def _new_builder(args: argparse.Namespace, path: Path) -> AnnotationBuilder:
    b = AnnotationBuilder(args.id or path.stem, args.participants, language=args.language)
    media = args.media or []
    if not media:
        b.add_media("transcript", f"{path.stem}.txt", "text")
    for i, uri in enumerate(media, 1):
        mime = (mimetypes.guess_type(uri)[0] or "video/*").split("/")[0]
        b.add_media(f"m{i}", uri, mime if mime in ("audio", "video", "text") else "video")
    return b


def cmd_new(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if path.exists() and not args.force:
        raise CLIError(f"{path} exists (use --force to overwrite)")
    b = _new_builder(args, path)
    b.save(path)
    print(f"created {path}")
    return 0


def cmd_annotate(args: argparse.Namespace) -> int:
    src = Path(args.file)
    out = Path(args.output) if args.output else src
    if src.exists():
        if src.suffix.lower() == ".eaf" and not args.output:
            raise CLIError("reading an .eaf: choose an output file with -o (the original is never overwritten)")
        b = AnnotationBuilder.from_annotation(load_annotation(src))
    else:
        if not args.participants:
            raise CLIError(f"{src} does not exist: give --participants to start a new annotation")
        b = _new_builder(args, out)
    annotator = load_plugin(args.annotator) if args.annotator else None
    segmenter = load_plugin(args.segmenter) if args.segmenter else None
    try:
        session = InteractiveSession(
            b, path=out, media_id=args.media_id, annotator=annotator, segmenter=segmenter,
            annotator_name=args.name or getattr(annotator, "name", None))
    except AnnotationError as e:
        raise CLIError(str(e)) from e
    session.run()
    return 0


# --------------------------------------------------------------------------
# parser
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="diamlkit", description="ISO 24617-2 dialogue act annotation toolkit")
    sub = p.add_subparsers(dest="command")

    def add(name: str, func, help_: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_, description=help_)
        sp.set_defaults(func=func)
        return sp

    sp = add("validate", cmd_validate, "validate an annotation file (exit 1 on errors)")
    sp.add_argument("file")
    sp.add_argument("--for-export", action="store_true", help="also warn about acts still 'proposed'")
    sp.add_argument("--strict", action="store_true", help="treat warnings as failures")

    add("show", cmd_show, "print an annotation readably").add_argument("file")
    add("stats", cmd_stats, "counts and open acts").add_argument("file")

    sp = add("convert", cmd_convert, "convert between .json, .xml/.diaml and .eaf")
    sp.add_argument("source")
    sp.add_argument("dest")
    sp.add_argument("--force", action="store_true", help="overwrite an existing destination")

    sp = add("csv", cmd_csv, "export acts (or components) as CSV")
    sp.add_argument("file")
    sp.add_argument("out")
    sp.add_argument("--components", action="store_true", help="one row per segment component")

    sp = add("taxonomy", cmd_taxonomy, "list communicative functions")
    sp.add_argument("--edition", default="iso24617-2:2012")
    sp.add_argument("--dimension")
    sp.add_argument("--search")

    def conversation_options(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--participants", nargs="+", metavar="ID", help="participant ids (new annotations)")
        sp.add_argument("--id", help="conversation id (default: file name)")
        sp.add_argument("--language")
        sp.add_argument("--media", action="append", metavar="URI",
                        help="media file (repeatable); without any, a text transcript is used")

    sp = add("new", cmd_new, "create an empty annotation file")
    sp.add_argument("file")
    conversation_options(sp)
    sp.add_argument("--force", action="store_true")

    sp = add("annotate", cmd_annotate, "interactive annotation session")
    sp.add_argument("file", help="annotation file to continue, or to create (needs --participants)")
    conversation_options(sp)
    sp.add_argument("-o", "--output", help="save here instead of FILE (required for .eaf input)")
    sp.add_argument("--media-id", help="which media of the annotation to annotate (default: first)")
    sp.add_argument("--annotator", metavar="MODULE:NAME", help="inject annotation logic")
    sp.add_argument("--segmenter", metavar="MODULE:NAME", help="inject segmentation logic")
    sp.add_argument("--name", help="annotator name recorded in provenance of human acts")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args) or 0
    except (CLIError, FormatError, AnnotationError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
