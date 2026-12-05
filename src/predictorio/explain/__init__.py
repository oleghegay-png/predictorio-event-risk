"""EXPERIMENTAL AI report-explanation layer for deterministic Predictorio reports.

Not the Research Agent, not event discovery, not independent source verification and not a
validated forecasting system. It only explains an existing engine report, never changes it,
and is imported lazily (the default CLI path never loads it). Providers may only order
fact IDs; Python requires an exact permutation of the fact registry and renders all text.
"""

from .errors import ExplainConfigError, ExplainError, ExplainProviderError
from .service import (
    DISCLAIMER,
    PROVIDERS,
    default_artifact_path,
    explain_report,
    explain_report_file,
    make_provider,
    write_artifact,
)

__all__ = [
    "DISCLAIMER",
    "PROVIDERS",
    "ExplainConfigError",
    "ExplainError",
    "ExplainProviderError",
    "default_artifact_path",
    "explain_report",
    "explain_report_file",
    "make_provider",
    "write_artifact",
]
