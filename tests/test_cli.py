"""Tests for CLI module."""

import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.lint import RULES


class TestCLI:
    """Tests for CLI functionality."""

    def test_build_sdf_v0(self, tmp_path):
        """Test building SDF from v0 JSON."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "0.1",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base"],
                            "joints": [],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                        }
                    ],
                }
            )
        )

        result = main(
            ["build", str(input_file), "--out", str(output_file), "--format", "sdf"]
        )
        assert result == 0
        assert output_file.exists()
        content = output_file.read_text()
        assert '<model name="robot1">' in content

    def test_build_sdf_v1(self, tmp_path):
        """Test building SDF from v1 JSON."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "1.0",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base"],
                            "joints": [],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                        }
                    ],
                }
            )
        )

        result = main(
            ["build", str(input_file), "--out", str(output_file), "--format", "sdf"]
        )
        assert result == 0
        assert output_file.exists()

    def test_build_urdf(self, tmp_path):
        """Test building URDF from JSON."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.urdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "0.1",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base"],
                            "joints": [],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                        }
                    ],
                }
            )
        )

        result = main(
            ["build", str(input_file), "--out", str(output_file), "--format", "urdf"]
        )
        assert result == 0
        assert output_file.exists()
        content = output_file.read_text()
        assert '<robot name="output">' in content

    def test_build_auto_format_from_extension(self, tmp_path):
        """Test that format is auto-detected from file extension."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "0.1",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base"],
                            "joints": [],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                        }
                    ],
                }
            )
        )

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 0
        assert output_file.exists()

    def test_build_with_initial_joints(self, tmp_path):
        """Test building with initial joint states."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "1.0",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            },
                            {
                                "name": "link1",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            },
                        ],
                        "joints": [
                            {
                                "name": "j1",
                                "type": "revolute",
                                "parent": "base",
                                "child": "link1",
                                "axis": [0.0, 0.0, 1.0],
                                "limits": {"lower": -1.57, "upper": 1.57},
                            }
                        ],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base", "link1"],
                            "joints": ["j1"],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                            "initial_joints": {"j1": 0.5},
                        }
                    ],
                }
            )
        )

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 0
        assert output_file.exists()

        sidecar = tmp_path / "output.robot1.joint_states.json"
        assert sidecar.exists()
        sidecar_data = json.loads(sidecar.read_text())
        assert sidecar_data == {"j1": 0.5}

    def test_build_invalid_format(self, tmp_path):
        """Test that invalid format raises error."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.xyz"

        input_file.write_text(
            json.dumps(
                {
                    "version": "0.1",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [
                        {
                            "name": "robot",
                            "root": "base",
                            "bodies": ["base"],
                            "joints": [],
                        }
                    ],
                    "instances": [
                        {
                            "name": "robot1",
                            "assembly": "robot",
                            "namespace": None,
                            "pose": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                        }
                    ],
                }
            )
        )

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 1

    def test_build_invalid_input_file(self, tmp_path):
        """Test that invalid input file raises error."""
        input_file = tmp_path / "nonexistent.json"
        output_file = tmp_path / "output.sdf"

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 1

    def test_build_invalid_json(self, tmp_path):
        """Test that invalid JSON raises error."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text("invalid json")

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 1

    def test_build_no_instances_raises_error(self, tmp_path):
        """Test that building with no instances raises error (exporter requires instances)."""
        input_file = tmp_path / "input.json"
        output_file = tmp_path / "output.sdf"

        input_file.write_text(
            json.dumps(
                {
                    "version": "0.1",
                    "model": {
                        "bodies": [
                            {
                                "name": "base",
                                "mass": 1.0,
                                "visual": {"type": "box", "size": [1.0, 1.0, 1.0]},
                            }
                        ],
                        "joints": [],
                        "frames": [],
                    },
                    "assemblies": [],
                    "instances": [],
                }
            )
        )

        result = main(["build", str(input_file), "--out", str(output_file)])
        assert result == 1  # Should fail because exporter requires instances


# --- subprocess tests: real stdout, stderr and exit status -------------------

REPO = Path(__file__).resolve().parent.parent
DUAL_ARM = REPO / "examples" / "dual_arm.json"
DEFAULT_RULES = sum(rule.default_enabled for rule in RULES.values())


def run_cli(*args, env=None, cwd=None):
    full_env = {**os.environ, "SHELL": "/bin/bash"}
    full_env.pop("KINFORGE_DEBUG", None)
    full_env.update(env or {})
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", *args],
        capture_output=True,
        text=True,
        env=full_env,
        cwd=cwd,
    )


def bad_endpoint_doc(tmp_path):
    doc = json.loads(DUAL_ARM.read_text())
    doc["model"]["joints"][0]["child"] = "absent"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(doc))
    return path


class TestBuildSubprocess:
    def test_build_out_writes_file_logs_to_stderr(self, tmp_path):
        out = tmp_path / "c.sdf"
        r = run_cli("build", str(DUAL_ARM), "--out", str(out))
        assert r.returncode == 0
        assert r.stdout == ""
        assert f"Wrote {out}" in r.stderr
        assert out.exists()

    def test_build_malformed_json(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        r = run_cli("build", str(bad), "--out", str(tmp_path / "x.sdf"))
        assert r.returncode == 1
        assert r.stdout == ""
        assert "KF101" in r.stderr
        assert not (tmp_path / "x.sdf").exists()

    def test_build_without_arguments_is_usage_error(self):
        r = run_cli("build")
        assert r.returncode == 2
        assert "usage:" in r.stderr


class TestValidateSubprocess:
    def test_valid_file_writes_nothing(self, tmp_path):
        r = run_cli("validate", str(DUAL_ARM), cwd=tmp_path)
        assert r.returncode == 0
        assert "is valid" in r.stdout
        assert list(tmp_path.iterdir()) == []

    def test_valid_file_json(self):
        r = run_cli("validate", str(DUAL_ARM), "--format", "json")
        assert r.returncode == 0
        assert json.loads(r.stdout) == []

    def test_invalid_endpoint_json_is_machine_readable(self, tmp_path):
        r = run_cli("validate", str(bad_endpoint_doc(tmp_path)), "--format", "json")
        assert r.returncode == 1
        records = json.loads(r.stdout)
        assert records[0]["code"] == "KF201"
        assert records[0]["pointer"] == "/model/joints/0/child"

    def test_invalid_endpoint_text(self, tmp_path):
        r = run_cli("validate", str(bad_endpoint_doc(tmp_path)))
        assert r.returncode == 1
        assert r.stdout == ""
        assert "KF201 /model/joints/0/child" in r.stderr

    def test_malformed_json_reports_parse_failure(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        r = run_cli("validate", str(bad), "--format", "json")
        assert r.returncode == 1
        assert json.loads(r.stdout)[0]["code"] == "KF101"

    def test_non_diagnostic_value_error_is_internal_error(self, monkeypatch, capsys):
        import kinforge.cli as cli

        def boom(path):
            raise ValueError("legacy")

        monkeypatch.setattr(cli, "_compile_file", boom)
        assert main(["validate", "x.json", "--format", "json"]) == 3
        out, err = capsys.readouterr()
        assert out == ""
        assert err.startswith("internal error: ValueError: legacy")
        assert "Traceback" not in err


class TestCompletionSubprocess:
    def test_bash(self):
        r = run_cli("completion", "--shell", "bash")
        assert r.returncode == 0
        assert 'eval "$(register-python-argcomplete kinforge)"' in r.stdout
        assert "bashcompinit" not in r.stdout
        assert r.stderr == ""

    def test_zsh(self):
        r = run_cli("completion", "--shell", "zsh")
        assert r.returncode == 0
        assert "bashcompinit" in r.stdout
        assert "register-python-argcomplete kinforge" in r.stdout
        assert "~/.zshrc" in r.stdout

    def test_auto_detects_zsh(self):
        r = run_cli("completion", env={"SHELL": "/usr/bin/zsh"})
        assert r.returncode == 0
        assert "bashcompinit" in r.stdout

    def test_auto_unknown_shell_falls_back_to_bash(self):
        r = run_cli("completion", env={"SHELL": "/usr/bin/fish"})
        assert r.returncode == 0
        assert "~/.bashrc" in r.stdout

    def test_argcomplete_absent_prints_install_hint(self):
        code = (
            "import sys; sys.modules['argcomplete'] = None\n"
            "from kinforge.cli import main\n"
            "raise SystemExit(main(['completion', '--shell', 'bash']))"
        )
        r = subprocess.run(  # nosec B603
            [sys.executable, "-c", code], capture_output=True, text=True
        )
        assert r.returncode == 0
        assert "pip install" in r.stdout and "kinforge[completion]" in r.stdout
        assert "Traceback" not in r.stderr


class TestInternalErrors:
    CODE = (
        "import sys, kinforge.cli as c\n"
        "def boom(path): raise RuntimeError('kaboom')\n"
        "c._compile_file = boom\n"
        "raise SystemExit(c.main(sys.argv[1:]))"
    )

    def run(self, *args, env=None):
        full_env = {k: v for k, v in os.environ.items() if k != "KINFORGE_DEBUG"}
        full_env.update(env or {})
        return subprocess.run(  # nosec B603
            [sys.executable, "-c", self.CODE, *args],
            capture_output=True,
            text=True,
            env=full_env,
        )

    def test_single_line_by_default(self):
        r = self.run("validate", "x.json")
        assert r.returncode == 3
        assert r.stdout == ""
        assert len(r.stderr.strip().splitlines()) == 1
        assert "RuntimeError: kaboom" in r.stderr

    @pytest.mark.parametrize("how", ["flag", "after", "env"])
    def test_debug_shows_traceback(self, how):
        args = {
            "flag": ["--debug", "validate", "x.json"],
            "after": ["validate", "x.json", "--debug"],
            "env": ["validate", "x.json"],
        }[how]
        env = {"KINFORGE_DEBUG": "1"} if how == "env" else None
        r = self.run(*args, env=env)
        assert r.returncode == 3
        assert "Traceback" in r.stderr


# --- lint --------------------------------------------------------------------

IMPLICIT = REPO / "tests" / "fixtures" / "implicit.json"  # one KFL504 warning
BROKEN = REPO / "tests" / "fixtures" / "dual_arm_broken.json"


def write_config(tmp_path, data):
    path = tmp_path / "lint.json"
    path.write_text(json.dumps(data))
    return path


class TestLintSubprocess:
    def test_clean_model_exits_zero(self):
        r = run_cli("lint", str(DUAL_ARM))
        assert (r.returncode, r.stderr) == (0, "")
        assert r.stdout == f"{DEFAULT_RULES} rules evaluated, 0 findings\n"

    def test_clean_model_json(self):
        r = run_cli("lint", str(DUAL_ARM), "--format", "json")
        assert (r.returncode, r.stderr) == (0, "")
        assert json.loads(r.stdout) == {
            "version": 1,
            "rules_evaluated": DEFAULT_RULES,
            "findings": [],
        }

    def test_warnings_alone_exit_zero(self):
        r = run_cli("lint", str(IMPLICIT))
        assert r.returncode == 0 and r.stderr == ""
        assert "warning KFL504 /bodies/base" in r.stdout
        assert r.stdout.endswith(f"{DEFAULT_RULES} rules evaluated, 1 findings\n")

    def test_warnings_as_errors_exit_one(self):
        r = run_cli("lint", str(IMPLICIT), "--warnings-as-errors")
        assert r.returncode == 1 and "KFL504" in r.stdout

    def test_error_severity_finding_exits_one_with_json_only_on_stdout(self, tmp_path):
        config = write_config(tmp_path, {"rules": {"KFL504": {"severity": "error"}}})
        r = run_cli("lint", str(IMPLICIT), "--config", str(config), "--format", "json")
        assert r.returncode == 1 and r.stderr == ""
        (finding,) = json.loads(r.stdout)["findings"]
        assert (finding["code"], finding["severity"]) == ("KFL504", "error")

    def test_suppression_with_reason_clears_the_finding(self, tmp_path):
        config = write_config(
            tmp_path,
            {
                "rules": {"KFL504": {"severity": "error"}},
                "suppressions": [
                    {"code": "KFL504", "selector": "base", "reason": "Visual only"}
                ],
            },
        )
        r = run_cli("lint", str(IMPLICIT), "--config", str(config))
        assert r.returncode == 0 and "0 findings" in r.stdout

    def test_config_cannot_disable_invalid_references(self, tmp_path):
        config = write_config(tmp_path, {"rules": {"KF201": {"enabled": False}}})
        r = run_cli("lint", str(BROKEN), "--config", str(config), "--format", "json")
        assert (r.returncode, r.stdout) == (1, "")
        assert "KF201" in r.stderr or "KF110" in r.stderr

    def test_invalid_model_exits_one_on_stderr(self):
        r = run_cli("lint", str(BROKEN))
        assert (r.returncode, r.stdout) == (1, "")
        assert "KF201" in r.stderr and "Traceback" not in r.stderr

    def test_unknown_rule_in_config_is_a_coded_error(self, tmp_path):
        config = write_config(tmp_path, {"rules": {"KFL999": {}}})
        r = run_cli("lint", str(DUAL_ARM), "--config", str(config))
        assert (r.returncode, r.stdout) == (1, "")
        assert "KF110" in r.stderr and "KFL999" in r.stderr
        assert "internal error" not in r.stderr

    def test_missing_or_malformed_config_file(self, tmp_path):
        r = run_cli("lint", str(DUAL_ARM), "--config", str(tmp_path / "none.json"))
        assert r.returncode == 1 and "KF101" in r.stderr
        bad = tmp_path / "bad.json"
        bad.write_text("{")
        r = run_cli("lint", str(DUAL_ARM), "--config", str(bad))
        assert r.returncode == 1 and "KF101" in r.stderr

    def test_usage_errors_exit_two(self):
        assert run_cli("lint").returncode == 2
        assert run_cli("lint", str(DUAL_ARM), "--format", "xml").returncode == 2
        assert run_cli("lint", str(DUAL_ARM), "--bogus").returncode == 2

    def test_json_is_byte_stable(self):
        a = run_cli("lint", str(IMPLICIT), "--format", "json")
        b = run_cli("lint", str(IMPLICIT), "--format", "json")
        assert a.stdout == b.stdout and a.returncode == 0

    def test_internal_error_exits_three(self, monkeypatch, capsys):
        import kinforge.cli as cli

        def boom(*args, **kwargs):
            raise RuntimeError("kaboom")

        monkeypatch.setattr(cli, "run_rules", boom)
        assert main(["lint", str(DUAL_ARM)]) == 3
        assert capsys.readouterr().err.startswith("internal error: RuntimeError")


@pytest.mark.parametrize("path", sorted((REPO / "examples").glob("*.json")))
def test_shipped_examples_lint_clean(path):
    r = run_cli("lint", str(path), "--format", "json", "--warnings-as-errors")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["findings"] == []
