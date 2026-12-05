"""Exception types for the experimental report-explanation layer."""

from __future__ import annotations


class ExplainError(Exception):
    """Base class. Explanation failures never affect the deterministic engine result."""


class ExplainConfigError(ExplainError):
    """Missing or unusable configuration (credentials, model id, SDK support)."""


class ExplainProviderError(ExplainError):
    """The provider call failed or returned an unusable interaction."""
