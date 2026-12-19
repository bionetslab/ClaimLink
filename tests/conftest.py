from collections.abc import Callable
from pathlib import Path

import pytest

from claimlink import storage


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLAIMLINK_ROOT", raising=False)
    return tmp_path


@pytest.fixture
def write_lock(project: Path) -> Callable[..., str]:
    def write(
        claims: dict[str, object] | None = None,
        artifacts: dict[str, str] | None = None,
    ) -> str:
        registry = {
            "schema_version": 1,
            "claims": {
                name: {"name": name, "value": value}
                for name, value in (claims or {}).items()
            },
            "artifacts": {
                name: {
                    "name": name,
                    "path": path,
                    "description": None,
                    "file": {"sha256": "", "size": 0},
                }
                for name, path in (artifacts or {}).items()
            },
        }
        storage.save(storage.lock_path(project), registry)
        return storage.fingerprint(registry)

    return write
