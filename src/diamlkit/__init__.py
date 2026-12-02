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
from .taxonomy import CommunicativeFunction, Dimension, Taxonomy, TaxonomyError
from .builder import AnnotationBuilder, AnnotationError, format_annotation
from .io import FormatError, load_annotation, save_annotation
from .validate import Issue, has_errors, validate

__version__ = "0.0.1"

__all__ = [
    "Annotation", "CharSpan", "CommunicativeFunction", "Component", "Conversation",
    "DialogueAct", "Dimension", "FeedbackDependence", "FunctionalDependence",
    "FunctionalSegment", "Media", "Modality", "Participant", "Provenance",
    "Qualifiers", "RhetoricalLink", "Taxonomy", "TaxonomyError", "TimeSpan",
    "AnnotationBuilder", "AnnotationError", "format_annotation", "Issue", "has_errors", "validate", "FormatError", "load_annotation", "save_annotation",
]
