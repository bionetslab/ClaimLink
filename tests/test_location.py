import builtins
import hashlib
import importlib.util
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

from claimlink.location import detect_location

CELL = "result = detect_location(root)\n"
HASH = hashlib.sha256(CELL.encode()).hexdigest()
DIFFERENT = "claim is declared in a different notebook cell than the executing cell"
NO_FILE = "notebook filename is not available from this frontend"
NO_CELL = "notebook cell id is not available from this frontend"


def shell(
    ns: dict | None = None,
    cell: str | None = "cell-1",
    code: str | None = CELL,
    prompt: int | None = 7,
    names: dict | None = None,
    **content: object,
) -> SimpleNamespace:
    header = {"metadata": {"cellId": cell} if cell else {}}
    if code:
        header["content"] = {"code": code, **content}
    fake = SimpleNamespace(
        user_ns=ns or {"__session__": "nb.ipynb"}, parent_header=header
    )
    if prompt is not None:
        fake.displayhook = SimpleNamespace(prompt_count=prompt)
    if names is not None:
        fake.compile = SimpleNamespace(_filename_map=names)
    return fake


def run_cell(
    monkeypatch, root: Path, fake: object, filename: str
) -> tuple[dict, list[str]]:
    if fake is None:
        monkeypatch.delattr(builtins, "get_ipython", raising=False)
    else:
        monkeypatch.setattr(builtins, "get_ipython", lambda: fake, raising=False)
    namespace = {"detect_location": detect_location, "root": root}
    code = compile(CELL, filename, "exec")
    if filename == "nul":
        code = code.replace(co_filename="\x00bad")
    exec(code, namespace)  # noqa: S102
    return namespace["result"]


INPUT = "<ipython-input-7-test>"
OTHER = "<ipython-input-7-exec>"
MARKER = {"__claimlink_cell__": {"file": "experiment.ipynb", "cell_id": "cell-marker"}}


@pytest.mark.parametrize(
    ("fake", "filename", "expected", "messages"),
    [
        (
            shell(),
            INPUT,
            {
                "file": "nb.ipynb",
                "cell_id": "cell-1",
                "execution_count": 7,
                "line": 1,
                "cell_source_hash": HASH,
            },
            [],
        ),
        (shell(prompt=None), INPUT, {"execution_count": None}, []),
        (
            shell(store_history=False),
            INPUT,
            {"execution_count": None, "cell_id": "cell-1", "cell_source_hash": HASH},
            [],
        ),
        (shell(silent=True, store_history=True), INPUT, {"execution_count": None}, []),
        (
            shell(names={INPUT: 7}),
            INPUT,
            {"cell_id": "cell-1", "execution_count": 7},
            [],
        ),
        (
            shell(names={OTHER: 7, INPUT: 8}),
            INPUT,
            {"cell_id": "cell-1", "execution_count": 7},
            [],
        ),
        (
            shell(names={INPUT: 7, OTHER: 8}),
            INPUT,
            {"cell_id": "cell-1", "execution_count": 7},
            [],
        ),
        (
            shell(names={OTHER: 7}),
            "<timed exec>",
            {"cell_id": "cell-1", "execution_count": 7},
            [],
        ),
        (
            shell(names={INPUT: 2, OTHER: 7}),
            INPUT,
            {"cell_id": None, "execution_count": None, "cell_source_hash": None},
            [DIFFERENT],
        ),
        (shell(names={INPUT: 7, OTHER: 7}), INPUT, {"cell_id": None}, [DIFFERENT]),
        (
            shell(ns={"__vsc_ipynb_file__": "vscode.ipynb"}),
            INPUT,
            {"file": "vscode.ipynb"},
            [],
        ),
        (shell(ns={"other": 1}), INPUT, {"file": None}, [NO_FILE]),
        (shell(cell=None), INPUT, {"cell_id": None}, [NO_CELL]),
        (
            shell(ns={"other": 1}, cell=None, code=None, prompt=None),
            INPUT,
            {"file": None, "cell_source_hash": None},
            [NO_FILE, NO_CELL],
        ),
        (
            shell(ns=MARKER, cell=None, names={INPUT: 7}),
            INPUT,
            {
                "file": "experiment.ipynb",
                "cell_id": "cell-marker",
                "execution_count": 7,
            },
            [],
        ),
        (
            shell(ns=MARKER, cell=None, names={INPUT: 2, OTHER: 7}),
            INPUT,
            {"file": "experiment.ipynb", "cell_id": None},
            [DIFFERENT],
        ),
        (
            None,
            INPUT,
            {"type": "script", "file": None, "line": 1},
            ["source file is not available"],
        ),
        (
            None,
            "nul",
            {"type": "script", "file": None},
            ["source file is not available"],
        ),
    ],
)
def test_notebook_location(project, monkeypatch, fake, filename, expected, messages):
    monkeypatch.delenv("JPY_SESSION_NAME", raising=False)

    location, found = run_cell(monkeypatch, project, fake, filename)

    assert {key: location[key] for key in expected} == expected
    assert found == messages


@pytest.mark.parametrize(
    ("variable", "value", "session", "expected"),
    [
        ("JPY_SESSION_NAME", "env.ipynb", None, "env.ipynb"),
        ("HOME", ".", "~/sub/../home.ipynb", "home.ipynb"),
    ],
)
def test_notebook_file_from_environment(
    project, monkeypatch, variable, value, session, expected
):
    monkeypatch.setenv(variable, str(project / value))
    fake = shell(ns={"__session__": session} if session else {"other": 1})

    location, messages = run_cell(monkeypatch, project, fake, INPUT)

    assert (location["file"], messages) == (expected, [])


DIRECT = """
def run(root):
    return detect_location(root)
"""
NESTED = """
def inner(root):
    return detect_location(root)

def run(root):
    return inner(root)
"""
CLOSURE = """
def run(root):
    def probe():
        return detect_location(root)
    return probe()
"""
SCRIPTS = {"direct": (DIRECT, 4), "nested": (NESTED, 4), "closure": (CLOSURE, 5)}


@pytest.mark.parametrize(("body", "line"), SCRIPTS.values(), ids=SCRIPTS)
@pytest.mark.parametrize("inside", [True, False], ids=["inside", "outside"])
def test_script_location(tmp_path, body, line, inside):
    script = tmp_path / "analysis.py"
    script.write_text(f"from claimlink.location import detect_location\n{body}")
    spec = importlib.util.spec_from_file_location("analysis", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path if inside else tmp_path / "elsewhere"

    location, messages = module.run(root)

    file = "analysis.py" if inside else script.resolve().as_posix()
    assert (location, messages) == ({"type": "script", "file": file, "line": line}, [])


def test_location_skips_package_frames():
    line = inspect.currentframe().f_lineno + 1
    location, messages = detect_location(Path(__file__).resolve().parents[1])

    assert location == {
        "type": "script",
        "file": "tests/test_location.py",
        "line": line,
    }
    assert messages == []
