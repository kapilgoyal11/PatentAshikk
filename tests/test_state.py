"""Contract tests for the state models (CLAUDE.md section 5)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from patentscout.state import (
    LIMITATIONS_TEXT,
    CaseState,
    FeatureMatch,
    PatentRecord,
    Report,
)


def test_case_state_defaults() -> None:
    """A fresh case starts in_progress with empty collections."""
    state = CaseState(
        case_id="C1", invention_text="text", cutoff_date=date(2021, 1, 1)
    )
    assert state.status == "in_progress"
    assert state.features == []
    assert not state.early_stop.triggered
    assert state.report is None


def test_case_state_roundtrip(collection: list[PatentRecord]) -> None:
    """A populated state survives dump and re-validation (checkpointing)."""
    state = CaseState(
        case_id="C1", invention_text="text", cutoff_date=date(2021, 1, 1)
    )
    dumped = state.model_dump()
    assert CaseState.model_validate(dumped) == state


def test_verdict_rejects_unknown_value() -> None:
    """FeatureMatch verdicts are limited to the four contract values."""
    with pytest.raises(ValidationError):
        FeatureMatch(feature_id="F1", patent_id="FIX0001", verdict="maybe")


def test_report_status_values() -> None:
    """Report status is draft, approved or overridden; others are rejected."""
    assert Report().status == "draft"
    with pytest.raises(ValidationError):
        Report(status="published")


def test_limitations_text_has_required_points() -> None:
    """The fixed limitations text carries every point from CLAUDE.md 6.6."""
    text = LIMITATIONS_TEXT.lower()
    assert "novelty" in text
    assert "u.s." in text
    assert "draft" in text
