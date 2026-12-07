"""Intelligent research-spec import (V3).

Pipeline: Markdown AST parsing -> deterministic extraction -> optional Harness
semantic analysis -> configuration merge -> schema + semantic validation ->
field-level review -> confirmed research protocol.

The package never executes anything found in an imported document and never
invents evidence.  Every extracted value carries provenance.
"""
from __future__ import annotations

from .service import (
    cancel_job,
    confirm_job,
    create_job,
    get_job,
    list_jobs,
    patch_decisions,
    retry_semantic,
    run_job,
)

__all__ = [
    "cancel_job",
    "confirm_job",
    "create_job",
    "get_job",
    "list_jobs",
    "patch_decisions",
    "retry_semantic",
    "run_job",
]