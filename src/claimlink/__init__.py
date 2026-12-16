"""Lightweight scientific claim tracking and Python-to-LaTeX integration."""

from .artifacts import ArtifactRecord, artifact
from .core import claim

__all__ = ["ArtifactRecord", "artifact", "claim"]
