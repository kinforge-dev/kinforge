"""The committed notebooks: no outputs, runnable code, a Colab badge, an install cell."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = sorted((ROOT / "notebooks").glob("*.ipynb"))
BADGE = "https://colab.research.google.com/github/kinforge-dev/kinforge/blob/master/notebooks/"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_three_notebooks_exist():
    assert [p.name for p in NOTEBOOKS] == [
        "01_quickstart.ipynb",
        "02_urdf_roundtrip.ipynb",
        "03_review.ipynb",
    ]


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_no_outputs_or_execution_counts_are_committed(path):
    for cell in load(path)["cells"]:
        if cell["cell_type"] == "code":
            assert cell["outputs"] == [], f"{path.name}: {cell['id']} has outputs"
            assert cell["execution_count"] is None, f"{path.name}: {cell['id']}"


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_each_notebook_has_a_colab_badge_and_an_install_cell(path):
    cells = load(path)["cells"]
    first = "".join(cells[0]["source"])
    assert (
        f"[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)]({BADGE}{path.name})"
        in first
    )
    install = [c for c in cells if c["id"] == "install"]
    assert len(install) == 1 and "pip" in "".join(install[0]["source"])
    assert "git+https://github.com/kinforge-dev/kinforge.git" in "".join(
        install[0]["source"]
    )


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_code_cells_parse_and_cell_ids_are_unique(path):
    cells = load(path)["cells"]
    ids = [c["id"] for c in cells]
    assert len(ids) == len(set(ids))
    for cell in cells:
        if cell["cell_type"] == "code":
            source = "".join(cell["source"])
            # a cell may use IPython magics through get_ipython(); it must still be Python
            ast.parse(source, filename=f"{path.name}:{cell['id']}")


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_links_in_prose_are_absolute_so_they_work_in_colab(path):
    for cell in load(path)["cells"]:
        if cell["cell_type"] == "markdown":
            for target in re.findall(r"\]\(([^)]+)\)", "".join(cell["source"])):
                assert target.startswith("https://"), (path.name, cell["id"], target)


def test_the_quickstart_forges_a_builtin_bracket_and_reads_it_back():
    cells = {c["id"]: c for c in load(NOTEBOOKS[0])["cells"]}
    run = "".join(cells["forge"]["source"])
    assert '"forge", "--builtin", "bracket"' in run
    assert "placeholder" not in run.lower()
    readback = "".join(cells["forge-readback"]["source"])
    assert "read_urdf" in readback and "inertial" in readback
    text = "".join("".join(c["source"]) for c in cells.values())
    assert "Coming next" not in text and "Placeholder" not in text


def test_the_notebooks_extra_adds_no_core_dependency():
    tomllib = pytest.importorskip("tomllib")  # Python 3.11 and later

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    assert "notebooks" in project["optional-dependencies"]
    core = {re.split(r"[<>=!~\[ ]", d, maxsplit=1)[0] for d in project["dependencies"]}
    assert not core & {
        "viser",
        "nbclient",
        "ipykernel",
        "xacro",
        "yourdfpy",
        "nbformat",
    }
