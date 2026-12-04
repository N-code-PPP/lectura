"""Offline Stage-2 exporters and shared resolution core for Lectura."""

from lectura.exporters.core import (
    ClinicalConflict,
    ConflictCitation,
    ExportDataset,
    ResolvedCloze,
    ResolvedComparison,
    ResolvedLecture,
    ResolvedLocalization,
    ResolvedProtocol,
    ResolvedVignette,
    SourceLink,
    build_export_dataset,
    detect_clinical_conflicts,
    format_source_link,
)

__all__ = [
    "ClinicalConflict",
    "ConflictCitation",
    "ExportDataset",
    "ResolvedCloze",
    "ResolvedComparison",
    "ResolvedLecture",
    "ResolvedLocalization",
    "ResolvedProtocol",
    "ResolvedVignette",
    "SourceLink",
    "build_export_dataset",
    "detect_clinical_conflicts",
    "format_source_link",
]
