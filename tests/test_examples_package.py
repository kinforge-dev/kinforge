"""The packaged examples: identical to ``examples/``, and usable from a bare directory."""

import filecmp
import json
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge import api, examples
from kinforge.errors import ExportError

ROOT = Path(__file__).resolve().parents[1]


def test_every_packaged_file_equals_the_repository_example():
    for name in examples.names():
        for rel in examples.files(name):
            assert filecmp.cmp(
                ROOT / "kinforge/examples" / rel, ROOT / "examples" / rel, shallow=False
            ), rel


def test_every_repository_example_is_packaged():
    repo = {p.stem for p in (ROOT / "examples").glob("*.json")}
    assert repo == set(examples.names())


@pytest.mark.parametrize("name", examples.names())
def test_each_example_copies_and_compiles_from_a_temp_directory(name, tmp_path):
    written = examples.copy(name, tmp_path / "my dir")
    assert [p.relative_to(tmp_path / "my dir").as_posix() for p in written] == list(
        examples.files(name)
    )
    model = api.compile(api.load(written[0]))
    assert model.bodies
    assert json.loads(examples.read(name)) == json.loads(written[0].read_text("utf-8"))


def test_the_component_example_brings_its_parts_folder(tmp_path):
    examples.copy("conveyor_component", tmp_path)
    assert (tmp_path / "parts/conveyor.component.json").is_file()


def test_copy_refuses_to_overwrite_and_writes_nothing(tmp_path):
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts/conveyor.component.json").write_text("keep", "utf-8")
    with pytest.raises(ExportError, match="Refusing to overwrite"):
        examples.copy("conveyor_component", tmp_path)
    assert not (tmp_path / "conveyor_component.json").exists()
    examples.copy("conveyor_component", tmp_path, force=True)
    assert (tmp_path / "conveyor_component.json").exists()


def test_unknown_name_is_a_key_error():
    with pytest.raises(KeyError, match="Unknown example"):
        examples.read("nope")


def _cli(*args, cwd):
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
    )


def test_cli_lists_copies_validates_and_refuses(tmp_path):
    listing = _cli("example", cwd=tmp_path)
    assert listing.returncode == 0
    assert [line.split()[0] for line in listing.stdout.splitlines()] == list(
        examples.names()
    )
    done = _cli("example", "conveyor_component", "--out", "work dir", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert "parts/conveyor.component.json" in done.stdout
    ok = _cli("validate", "work dir/conveyor_component.json", cwd=tmp_path)
    assert ok.returncode == 0, ok.stderr
    again = _cli("example", "conveyor_component", "--out", "work dir", cwd=tmp_path)
    assert again.returncode == 1 and "Refusing to overwrite" in again.stderr
    bad = _cli("example", "nope", cwd=tmp_path)
    assert bad.returncode == 2
