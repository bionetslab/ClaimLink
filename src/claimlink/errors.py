"""Warnings and exceptions raised by ClaimLink."""

import os
import warnings

_TRUTHY = {"1", "true", "yes", "on"}


def warn_if_verbose(message: str, category: type[Warning], stacklevel: int = 2) -> None:
    """Emit a warning only when CLAIMLINK_VERBOSE is truthy.

    ClaimLink is quiet by default so notebook and batch runs stay readable.
    Callers pass the stacklevel of their own warning site; the extra frame this
    helper adds is accounted for here.
    """
    if os.environ.get("CLAIMLINK_VERBOSE", "").strip().lower() in _TRUTHY:
        warnings.warn(message, category, stacklevel=stacklevel + 1)


class ClaimLockError(Exception):
    """The claim lock file is unreadable, malformed, or has an unexpected shape."""


class ClaimExportError(Exception):
    """Claims could not be exported to LaTeX."""


class ClaimUsageError(Exception):
    """A .clmdata usage file is malformed or was built from another lock."""


class ArtifactError(Exception):
    """An artifact could not be saved or would overwrite another file."""


class ClaimValueChangedWarning(UserWarning):
    """A claim's value changed since it was last registered."""


class ClaimLocationUnavailableWarning(UserWarning):
    """A claim's source location could not be fully determined."""
