"""diamlkit: tools for ISO 24617-2 (DiAML) dialogue act annotation."""

from .model import (
    Annotation,
    CharSpan,
    Component,
    Conversation,
    DialogueAct,
    FeedbackDependence,
    FunctionalDependence,
    FunctionalSegment,
    Media,
    Modality,
    Participant,
    Provenance,
    Qualifiers,
    RhetoricalLink,
    TimeSpan,
)
from .taxonomy import CommunicativeFunction, Dimension, Taxonomy, TaxonomyError, format_taxonomy
from .annotators import (
    ActProposal, AnnotateResult, AnnotationContext, Annotator, AnnotatorBase, AsyncAnnotator,
    AsyncAnnotatorBase, Rejection, aannotate, annotate,
)
from .builder import AnnotationBuilder, AnnotationError, format_act, format_annotation, format_segment
from .segmenters import (
    AsyncSegmenter, AsyncSegmenterBase, ComponentProposal, ProcessResult, RawEvent, RawTurn,
    SegmentationContext, SegmentProposal, SegmentRejection, SegmentResult, Segmenter,
    SegmenterBase, SentenceSegmenter, aprocess, asegment, process, segment,
)
from .tabular import to_component_records, to_csv, to_records
from .io import FormatError, load_annotation, save_annotation
from .validate import Issue, has_errors, validate

from . import query  # noqa: E402

__version__ = "0.0.1"

__all__ = [
    "Annotation", "CharSpan", "CommunicativeFunction", "Component", "Conversation",
    "DialogueAct", "Dimension", "FeedbackDependence", "FunctionalDependence",
    "FunctionalSegment", "Media", "Modality", "Participant", "Provenance",
    "Qualifiers", "RhetoricalLink", "Taxonomy", "TaxonomyError", "TimeSpan",
    "ActProposal", "AnnotateResult", "AnnotationContext", "Annotator", "AnnotatorBase", "AsyncAnnotator", "AsyncAnnotatorBase",
    "Rejection", "aannotate", "annotate", "AsyncSegmenter", "AsyncSegmenterBase", "ComponentProposal", "ProcessResult", "RawEvent",
    "RawTurn", "SegmentationContext", "SegmentProposal", "SegmentRejection", "SegmentResult",
    "Segmenter", "SegmenterBase", "SentenceSegmenter", "aprocess", "asegment", "process",
    "segment", "to_records", "to_component_records", "to_csv", "AnnotationBuilder", "AnnotationError", "format_act", "format_annotation", "format_segment", "format_taxonomy", "Issue", "has_errors", "validate", "FormatError", "load_annotation", "save_annotation",
]
