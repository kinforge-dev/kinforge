"""Tests for parser and loader modules."""

from __future__ import annotations

import codecs
import json
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.errors import SchemaValidationError
from kinforge.limits import Limits
from kinforge.parser import loader
from kinforge.parser.loader import (
    MAX_INPUT_BYTES,
    MAX_INT_DIGITS,
    MAX_JSON_DEPTH,
    load_document,
    read_object,
)


def _assert_cli_rejects(
    tmp_path: Path,
    doc_path: Path,
    capsys: pytest.CaptureFixture[str],
    expected_code: str,
) -> str:
    out_path = tmp_path / "out.sdf"
    status = main(["--debug", "build", str(doc_path), "--out", str(out_path)])
    captured = capsys.readouterr()
    assert status == 1
    assert expected_code in captured.err
    assert "Traceback" not in captured.err
    assert not out_path.exists()
    return captured.err


class TestLoadDocument:
    """Tests for load_document function."""

    def test_load_v0_document(self, tmp_path):
        """Test loading a v0 document."""
        doc_path = tmp_path / "test_v0.json"
        doc_data = {
            "version": "0.1",
            "model": {
                "bodies": [{"name": "base", "mass": 1.0}],
                "joints": [],
            },
        }
        doc_path.write_text(json.dumps(doc_data))
        doc = load_document(doc_path)
        assert doc.version == "0.1"

    def test_load_v1_document(self, tmp_path):
        """Test loading a v1 document."""
        doc_path = tmp_path / "test_v1.json"
        doc_data = {
            "version": "1.0",
            "model": {
                "bodies": [{"name": "base", "mass": 1.0}],
                "joints": [],
            },
            "assemblies": [],
            "instances": [],
        }
        doc_path.write_text(json.dumps(doc_data))
        doc = load_document(doc_path)
        assert doc.version == "1.0"

    def test_invalid_json(self, tmp_path):
        """Test that invalid JSON raises error."""
        doc_path = tmp_path / "invalid.json"
        doc_path.write_text("{ invalid json }")
        with pytest.raises(SchemaValidationError, match="Failed to read JSON"):
            load_document(doc_path)

    def test_missing_file(self):
        """Test that missing file raises error."""
        with pytest.raises(SchemaValidationError, match="Failed to read JSON"):
            load_document("/nonexistent/file.json")

    def test_unsupported_version(self, tmp_path):
        """Test that unsupported version raises error."""
        doc_path = tmp_path / "bad_version.json"
        doc_data = {"version": "2.0", "model": {}}
        doc_path.write_text(json.dumps(doc_data))
        with pytest.raises(SchemaValidationError, match="Unsupported version"):
            load_document(doc_path)

    def test_no_version(self, tmp_path):
        """Test that missing version raises error."""
        doc_path = tmp_path / "no_version.json"
        doc_data = {"model": {}}
        doc_path.write_text(json.dumps(doc_data))
        with pytest.raises(SchemaValidationError, match="Unsupported version"):
            load_document(doc_path)

    def test_invalid_schema(self, tmp_path):
        """Test that schema validation errors are caught."""
        doc_path = tmp_path / "invalid_schema.json"
        # Missing required 'model' field
        doc_data = {"version": "0.1"}
        doc_path.write_text(json.dumps(doc_data))
        with pytest.raises(SchemaValidationError):
            load_document(doc_path)

    def test_path_as_string(self, tmp_path):
        """Test that path can be passed as string."""
        doc_path = tmp_path / "test.json"
        doc_data = {
            "version": "0.1",
            "model": {"bodies": [{"name": "base", "mass": 1.0}], "joints": []},
        }
        doc_path.write_text(json.dumps(doc_data))
        doc = load_document(str(doc_path))
        assert doc.version == "0.1"

    def test_path_as_path_object(self, tmp_path):
        """Test that path can be passed as Path object."""
        doc_path = tmp_path / "test.json"
        doc_data = {
            "version": "0.1",
            "model": {"bodies": [{"name": "base", "mass": 1.0}], "joints": []},
        }
        doc_path.write_text(json.dumps(doc_data))
        doc = load_document(doc_path)
        assert doc.version == "0.1"


class TestLoaderHardening:
    """Tests for malformed, oversized, deeply nested, and duplicate-key inputs."""

    @pytest.mark.parametrize(
        "payload",
        [
            "[" * 10_500 + "]" * 10_500,
            "[" * 10_500,
            '{"a":' * 10_500 + "{}" + "}" * 10_500,
        ],
    )
    def test_deeply_nested_json_rejected(self, tmp_path, capsys, payload):
        """10,000+ levels of JSON nesting raise KF101 without a traceback."""
        doc_path = tmp_path / "deep.json"
        doc_path.write_text(payload, encoding="utf-8")
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF101", "")
        assert "depth" in issue.message
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF101")

    def test_brackets_in_strings_do_not_count_toward_depth(self, tmp_path):
        """Brackets inside strings, including after escaped quotes, are ignored."""
        text = "[" * 500 + '" ' + "{" * 500
        doc_path = tmp_path / "strings.json"
        doc_path.write_text(json.dumps({"a": text, "b": ["]", "}"]}), "utf-8")
        data = read_object(doc_path)
        assert data == {"a": text, "b": ["]", "}"]}

    def test_depth_is_checked_before_syntax(self, tmp_path):
        """Every Python version reports depth, not a syntax error, for deep input."""
        doc_path = tmp_path / "unterminated.json"
        doc_path.write_text("[" * (MAX_JSON_DEPTH + 1), encoding="utf-8")
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        assert "depth" in exc.value.diagnostics[0].message

    def test_nesting_depth_boundary(self, tmp_path):
        """Nesting at MAX_JSON_DEPTH succeeds; MAX_JSON_DEPTH + 1 fails with KF101."""
        at_limit = tmp_path / "at_limit.json"
        at_limit.write_text(
            '{"a":' * (MAX_JSON_DEPTH - 1) + "{}" + "}" * (MAX_JSON_DEPTH - 1),
            encoding="utf-8",
        )
        assert isinstance(read_object(at_limit), dict)

        over_objects = tmp_path / "over_objects.json"
        over_objects.write_text(
            '{"a":' * MAX_JSON_DEPTH + "{}" + "}" * MAX_JSON_DEPTH,
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            read_object(over_objects)
        assert exc.value.diagnostics[0].code == "KF101"

        over_arrays = tmp_path / "over_arrays.json"
        over_arrays.write_text(
            '{"a": ' + "[" * MAX_JSON_DEPTH + "1" + "]" * MAX_JSON_DEPTH + "}",
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc_arr:
            read_object(over_arrays)
        assert exc_arr.value.diagnostics[0].code == "KF101"

    def test_deep_nesting_in_shadowed_duplicate_key_rejected(self, tmp_path):
        """Overwritten duplicate-key values still count against MAX_JSON_DEPTH."""
        deep_array = "[" * MAX_JSON_DEPTH + "1" + "]" * MAX_JSON_DEPTH
        doc_path = tmp_path / "shadowed_deep.json"
        doc_path.write_text(
            f'{{"a": {deep_array}, "a": 1}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        assert exc.value.diagnostics[0].code == "KF101"

    @pytest.mark.parametrize("sign", ["", "-"])
    def test_5000_digit_integer_rejected(self, tmp_path, capsys, sign):
        """A 5,000-digit integer raises KF101 instead of a bare ValueError."""
        huge = sign + ("9" * 5000)
        doc_path = tmp_path / "huge_int.json"
        doc_path.write_text(
            f'{{"version": "0.1", "model": {{"bodies": [{{"name": "b", "mass": {huge}}}], "joints": []}}}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF101", "")
        assert "digit" in issue.message
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF101")

    def test_integer_digit_boundary(self, tmp_path):
        """MAX_INT_DIGITS digits parse; MAX_INT_DIGITS + 1 fails with KF101."""
        ok_path = tmp_path / "int_ok.json"
        ok_path.write_text(f'{{"n": {"9" * MAX_INT_DIGITS}}}', encoding="utf-8")
        assert "n" in read_object(ok_path)

        bad_path = tmp_path / "int_bad.json"
        bad_path.write_text(f'{{"n": {"9" * (MAX_INT_DIGITS + 1)}}}', encoding="utf-8")
        with pytest.raises(SchemaValidationError) as exc:
            read_object(bad_path)
        assert exc.value.diagnostics[0].code == "KF101"

    def test_duplicate_root_key_rejected(self, tmp_path, capsys):
        """Duplicate root keys fail with KF103 at root pointer naming the key."""
        doc_path = tmp_path / "dup_root.json"
        doc_path.write_text(
            '{"version": "9.9", "version": "0.1", "model": {"bodies": [], "joints": []}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert issue.code == "KF103"
        assert issue.pointer == "/version"
        assert "'version'" in issue.message
        err = _assert_cli_rejects(tmp_path, doc_path, capsys, "KF103")
        assert "'version'" in err

    def test_duplicate_nested_key_reports_the_key_pointer(self, tmp_path, capsys):
        """A repeated key is reported at its own pointer, naming the first one."""
        doc_path = tmp_path / "dup_body.json"
        doc_path.write_text(
            '{"version": "0.1", "model": {"bodies": '
            '[{"name": "b1", "mass": -1, "mass": 3.0}], "joints": []}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert issue.code == "KF103"
        assert issue.pointer == "/model/bodies/0/mass"
        assert "'mass'" in issue.message
        err = _assert_cli_rejects(tmp_path, doc_path, capsys, "KF103")
        assert "/model/bodies/0/mass" in err
        assert "'mass'" in err

    def test_duplicate_keys_escape_pointer_and_check_shadowed_objects(self, tmp_path):
        """Pointers escape '~' and '/', deduplicate triple keys, and inspect shadowed dicts."""
        doc_path = tmp_path / "dup_complex.json"
        doc_path.write_text(
            '{"a/b~c": {"k": 1, "k": 2, "k": 3}, '
            '"dup": {"inner": 1, "inner": 2}, "dup": {"clean": 3}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        got = [(d.pointer, d.code) for d in exc.value.diagnostics]
        # the second and third 'k' each name the first; 'dup' and the shadowed 'inner'
        assert got == [
            ("/a~1b~0c/k", "KF103"),
            ("/a~1b~0c/k", "KF103"),
            ("/dup", "KF103"),
            ("/dup/inner", "KF103"),
        ]
        assert all(
            "first is at line 1, column" in d.message for d in exc.value.diagnostics
        )

    def test_the_repeated_key_is_located_with_the_first_occurrence(
        self, tmp_path, capsys
    ):
        """The diagnostic says where the second key is and where the first one is."""
        doc_path = tmp_path / "dup_lines.json"
        doc_path.write_text(
            '{\n  "version": "0.1",\n  "model": {\n    "bodies": [\n'
            '      {"name": "b", "mass": 5.0,\n       "mass": 7.0}\n    ]\n  }\n}\n',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        (issue,) = exc.value.diagnostics
        assert issue.pointer == "/model/bodies/0/mass"
        assert issue.message == (
            "Duplicate object key 'mass' at line 6, column 8; the first is at line 5, "
            "column 21, and the last one wins"
        )
        err = _assert_cli_rejects(tmp_path, doc_path, capsys, "KF103")
        assert "line 6, column 8" in err

    def test_a_file_of_repeated_keys_costs_a_bounded_report(self, tmp_path):
        """Thousands of repeats give a capped error, not millions of diagnostics."""
        doc_path = tmp_path / "dup_many.json"
        doc_path.write_text("{" + ", ".join(['"a": 1'] * 20000) + "}", encoding="utf-8")
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        found = exc.value.diagnostics
        assert len(found) == 101 and found[-1].code == "KF100"
        assert all(d.pointer == "/a" for d in found[:-1])

    def test_locating_many_repeats_in_a_large_file_is_linear(self, tmp_path):
        """A multi-megabyte file with 1000 repeats must not rescan the text per report."""
        import time

        lines = [
            '  "pad%d": "%s",' % (i, "x" * 60) for i in range(80_000)
        ]  # about 6 MB
        body = "\n".join(lines)
        repeats = ",\n  ".join(['"dup": 1'] * 1001)
        doc_path = tmp_path / "dup_large.json"
        doc_path.write_text("{\n" + body + "\n  " + repeats + "\n}\n", encoding="utf-8")
        assert doc_path.stat().st_size > 5_000_000
        started = time.perf_counter()
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        elapsed = time.perf_counter() - started
        found = exc.value.diagnostics
        assert len(found) == 101 and found[-1].code == "KF100"
        messages = [d.message for d in found[:-1]]
        assert all("the first is at line 80002, column 3" in m for m in messages)
        assert any(
            "at line 80003, column 3;" in m for m in messages
        )  # the first repeat
        assert elapsed < 5  # per-report rescans of 6 MB would take minutes

    def test_line_and_column_lookup(self):
        from kinforge.parser.loader import _line_column, _line_starts

        text = "ab\ncde\n\nf"
        starts = _line_starts(text)
        assert starts == [0, 3, 7, 8]
        assert [_line_column(starts, i) for i in (0, 1, 2, 3, 6, 7, 8, 9)] == [
            (1, 1),
            (1, 2),
            (1, 3),
            (2, 1),
            (2, 4),
            (3, 1),
            (4, 1),
            (4, 2),
        ]

    def test_strings_that_look_like_keys_are_not_mistaken_for_them(self, tmp_path):
        """Braces, commas and quoted key-like text inside strings do not move the scan."""
        doc_path = tmp_path / "dup_strings.json"
        doc_path.write_text(
            '{"note": "a, {\\"x\\": 1}, [\\"x\\"]", "list": [{"x": 1}, {"x": 2, "x": 3}]}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            read_object(doc_path)
        (issue,) = exc.value.diagnostics
        assert issue.pointer == "/list/1/x"
        assert "the first is at line 1, column 56" in issue.message

    @pytest.mark.parametrize(
        "raw",
        [
            b'{"version": "\xff"}',
            b'{"version": "\xc3"}',
        ],
    )
    def test_non_utf8_bytes_rejected(self, tmp_path, capsys, raw):
        """Invalid UTF-8 byte sequences fail with KF101 and a clear UTF-8 message."""
        doc_path = tmp_path / "bad_utf8.json"
        doc_path.write_bytes(raw)
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF101", "")
        assert "UTF-8" in issue.message
        assert isinstance(exc.value.__cause__, UnicodeDecodeError)
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF101")

    @pytest.mark.parametrize(
        "raw",
        [
            codecs.BOM_UTF8
            + b'{"version": "0.1", "model": {"bodies": [], "joints": []}}',
            "{}".encode("utf-16"),
            codecs.BOM_UTF16_BE + "{}".encode("utf-16-be"),
            "{}".encode("utf-32"),
            codecs.BOM_UTF32_BE + "{}".encode("utf-32-be"),
        ],
    )
    def test_byte_order_marks_rejected(self, tmp_path, capsys, raw):
        """UTF-8, UTF-16, and UTF-32 BOMs fail with KF101 and a clear BOM message."""
        doc_path = tmp_path / "bom.json"
        doc_path.write_bytes(raw)
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF101", "")
        assert "BOM" in issue.message
        assert "UTF-8 without BOM" in issue.message
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF101")

    @pytest.mark.parametrize("raw_val", ["NaN", "Infinity", "-Infinity", "1e400"])
    def test_non_finite_numbers_remain_rejected(self, tmp_path, capsys, raw_val):
        """NaN, Infinity, -Infinity, and 1e400 continue to fail with KF103 at the field."""
        doc_path = tmp_path / "non_finite.json"
        doc_path.write_text(
            f'{{"version": "0.1", "model": {{"bodies": '
            f'[{{"name": "b", "mass": {raw_val}}}], "joints": []}}}}',
            encoding="utf-8",
        )
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF103", "/model/bodies/0/mass")
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF103")

    @pytest.mark.parametrize("payload", ["null", "[]", "42", '"hello"'])
    def test_non_object_roots_rejected(self, tmp_path, capsys, payload):
        """Top-level non-object JSON values fail with KF103."""
        doc_path = tmp_path / "non_object.json"
        doc_path.write_text(payload, encoding="utf-8")
        with pytest.raises(SchemaValidationError) as exc:
            load_document(doc_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF103", "")
        _assert_cli_rejects(tmp_path, doc_path, capsys, "KF103")

    def test_oversized_input_rejected_before_parsing(self, tmp_path, capsys):
        """Files larger than MAX_INPUT_BYTES fail with KF101 before reading/parsing."""
        assert MAX_INPUT_BYTES == 16 * 1024 * 1024
        huge_path = tmp_path / "oversized.json"
        with huge_path.open("wb") as handle:
            handle.truncate(MAX_INPUT_BYTES + 1)
        with pytest.raises(SchemaValidationError) as exc:
            load_document(huge_path)
        (issue,) = exc.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF101", "")
        assert str(MAX_INPUT_BYTES) in issue.message
        _assert_cli_rejects(tmp_path, huge_path, capsys, "KF101")

    def test_input_size_exact_boundary(self, tmp_path):
        """An input of exactly MAX_INPUT_BYTES loads; one byte more fails with KF101."""
        body = (
            b'{"version": "0.1", "model": '
            b'{"bodies": [{"name": "base", "mass": 1.0}], "joints": []}}'
        )
        limits = Limits(max_input_bytes=len(body))

        exact_path = tmp_path / "exact.json"
        exact_path.write_bytes(body)
        assert load_document(exact_path, limits).version == "0.1"

        over_path = tmp_path / "over.json"
        over_path.write_bytes(body + b" ")
        with pytest.raises(SchemaValidationError) as exc:
            load_document(over_path, limits)
        assert exc.value.diagnostics[0].code == "KF101"
