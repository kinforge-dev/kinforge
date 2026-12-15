"""A component moves between directories as a verified, data-only archive (#70)."""

import hashlib
import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from kinforge.components import (
    check_package,
    distribution_checklist,
    pack,
    read_manifest,
    unpack,
)
from kinforge.errors import KinforgeError

ROOT = Path(__file__).resolve().parents[1]
CONVEYOR = ROOT / "examples" / "parts" / "parametric_conveyor.component.json"
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package(
    tmp_path: Path, *, mesh: bool = False, licenses: dict | None = None
) -> Path:
    """A component package: the conveyor, a fixture that places it, expected poses."""
    source = tmp_path / "conveyor package"
    (source / "parts").mkdir(parents=True)
    shutil.copy(CONVEYOR, source / "parts" / CONVEYOR.name)
    fixture = {
        "version": "1.1",
        "components": [
            {
                "name": "parametric_conveyor",
                "version": "1",
                "path": "parts/parametric_conveyor.component.json",
            }
        ],
        "model": {"bodies": []},
        "instances": [
            {
                "name": "belt",
                "component": "parametric_conveyor@1",
                "parameters": {"length": 5.0, "roller_count": 13},
                "static": True,
            }
        ],
    }
    if mesh:
        (source / "assets").mkdir()
        (source / "assets" / "guard.stl").write_bytes(b"solid guard\n" * 64)
        fixture["model"]["bodies"] = [
            {
                "name": "guard",
                "mass": 1.0,
                "visual": {"type": "mesh", "uri": "assets/guard.stl"},
            }
        ]
        fixture["assemblies"] = [
            {"name": "guard", "root": "guard", "bodies": ["guard"]}
        ]
        fixture["instances"].append({"name": "guard", "assembly": "guard"})
    (source / "fixture.json").write_text(json.dumps(fixture))
    suite = {
        "version": "1.0",
        "model": "fixture.json",
        "units": UNITS,
        "tests": [
            {
                "name": "first roller",
                "assertion": "frame_position",
                "subject": "belt/roller_0000",
                "expected": [-2.4, 0.28, 0.14],
                "tolerance": 1e-9,
            },
            {
                "name": "last roller",
                "assertion": "frame_position",
                "subject": "belt/roller_0012",
                "expected": [2.4, 0.28, 0.14],
                "tolerance": 1e-9,
            },
        ],
    }
    (source / "fixture.tests.json").write_text(json.dumps(suite))
    everything = {
        "parts/parametric_conveyor.component.json": "Apache-2.0",
        "fixture.json": "Apache-2.0",
        "fixture.tests.json": "Apache-2.0",
        "fixture.lock.json": "Apache-2.0",
    }
    if mesh:
        everything["assets/guard.stl"] = "CC-BY-4.0"
    manifest = {
        "format": "kinforge.component-package/1",
        "name": "parametric_conveyor",
        "version": "1",
        "schema_versions": ["1.1"],
        "owner": "Example Maintainers",
        "source_url": "https://example.invalid/conveyor",
        "licenses": licenses if licenses is not None else everything,
        "fixture": {"document": "fixture.json", "suite": "fixture.tests.json"},
    }
    (source / "component.json").write_text(json.dumps(manifest))
    return source


# --- exchange ----------------------------------------------------------------------


def test_a_package_moves_to_another_directory_and_verifies_offline(tmp_path):
    archive = tmp_path / "out" / "conveyor.tar"
    digest = pack(package(tmp_path), archive)
    assert digest == sha(archive.read_bytes())
    elsewhere = tmp_path / "another place" / "unpacked"
    result = unpack(archive, elsewhere, expected_sha256=digest)
    assert (
        result.manifest.name == "parametric_conveyor"
        and result.archive_sha256 == digest
    )
    assert (elsewhere / "fixture.lock.json").is_file()
    assert check_package(elsewhere) == []  # lock verified, fixture poses match


def test_the_archive_bytes_depend_only_on_the_files(tmp_path):
    source = package(tmp_path)
    a, b = tmp_path / "a.tar", tmp_path / "b.tar"
    assert pack(source, a) == pack(source, b)
    assert a.read_bytes() == b.read_bytes()
    with tarfile.open(a) as tar:
        infos = list(tar)
    names = [i.name for i in infos]
    assert names[0] == "component.json" and names[1:] == sorted(names[1:])
    assert {i.mtime for i in infos} == {0} and {i.uid for i in infos} == {0}
    assert {i.mode for i in infos} == {0o644} and all(i.isreg() for i in infos)


def test_a_changed_asset_byte_names_the_file_with_both_digests(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path, mesh=True), archive)
    members = {}
    with tarfile.open(archive) as tar:
        for info in tar:
            members[info.name] = tar.extractfile(info).read()
    recorded = sha(members["assets/guard.stl"])
    members["assets/guard.stl"] = members["assets/guard.stl"][:-1] + b"X"
    tampered = tmp_path / "tampered.tar"
    with tarfile.open(tampered, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    target = tmp_path / "t"
    with pytest.raises(KinforgeError) as caught:
        unpack(tampered, target)
    (item,) = caught.value.diagnostics
    assert item.code == "KF121" and item.pointer == "/files/assets~1guard.stl"
    assert f"recorded {recorded[:12]}" in item.message
    assert f"now {sha(members['assets/guard.stl'])[:12]}" in item.message
    assert not target.exists()  # nothing was written


def test_a_changed_asset_after_unpacking_fails_the_lock_check(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path, mesh=True), archive)
    target = tmp_path / "u"
    unpack(archive, target)
    assert check_package(target) == []
    (target / "assets" / "guard.stl").write_bytes(b"different")
    (problem,) = check_package(target)
    assert problem.code == "KF112" and "assets/guard.stl" in problem.message


def test_a_failing_fixture_pose_is_reported(tmp_path):
    source = package(tmp_path)
    suite = json.loads((source / "fixture.tests.json").read_text())
    suite["tests"][0]["expected"] = [0, 0, 0]
    (source / "fixture.tests.json").write_text(json.dumps(suite))
    archive = tmp_path / "p.tar"
    pack(source, archive)
    target = tmp_path / "u"
    unpack(archive, target)
    (problem,) = check_package(target)
    assert problem.code == "KF122" and "1 failed" in problem.message


def test_the_release_record_digest_is_checked_first(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    with pytest.raises(KinforgeError) as caught:
        unpack(archive, tmp_path / "u", expected_sha256="0" * 64)
    assert caught.value.diagnostics[0].code == "KF121"
    assert not (tmp_path / "u").exists()


# --- the distribution checklist -------------------------------------------------------


def test_a_file_without_a_licence_is_listed_by_the_checklist(tmp_path):
    licenses = {
        "parts/parametric_conveyor.component.json": "Apache-2.0",
        "fixture.json": "Apache-2.0",
        "fixture.tests.json": "Apache-2.0",
        "fixture.lock.json": "Apache-2.0",
    }
    archive = tmp_path / "p.tar"
    pack(package(tmp_path, mesh=True, licenses=licenses), archive)  # the mesh has none
    items = distribution_checklist(read_manifest(archive))
    assert [(i.path, i.problem) for i in items] == [
        ("assets/guard.stl", "no SPDX licence recorded")
    ]
    complete = tmp_path / "c"
    complete.mkdir()
    archive2 = complete / "p.tar"
    pack(package(complete, mesh=True), archive2)
    assert distribution_checklist(read_manifest(archive2)) == []


# --- data only, unsafe members, bad manifests ------------------------------------------


def write_tar(path: Path, entries: list[tuple[tarfile.TarInfo, bytes]]):
    with tarfile.open(path, "w", format=tarfile.GNU_FORMAT) as tar:
        for info, data in entries:
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def file_info(name: str, kind=tarfile.REGTYPE, link: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = link
    return info


@pytest.mark.parametrize(
    "name",
    [
        "../escape.json",
        "/abs.json",
        "a/../../b.json",
        "a//b.json",
        "./x.json",
        "c:/x",
        "a\\b",
    ],
)
def test_escaping_and_malformed_member_paths_are_rejected(tmp_path, name):
    bad = tmp_path / "bad.tar"
    write_tar(bad, [(file_info(name), b"{}")])
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"
    assert (
        not (tmp_path / "u").exists() and not (tmp_path.parent / "escape.json").exists()
    )


@pytest.mark.parametrize(
    "kind",
    [
        tarfile.SYMTYPE,
        tarfile.LNKTYPE,
        tarfile.CHRTYPE,
        tarfile.FIFOTYPE,
        tarfile.DIRTYPE,
    ],
)
def test_links_devices_and_directories_are_rejected(tmp_path, kind):
    bad = tmp_path / "bad.tar"
    write_tar(bad, [(file_info("x", kind, "target"), b"")])
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"


def test_duplicate_members_and_a_missing_manifest_are_rejected(tmp_path):
    bad = tmp_path / "dup.tar"
    write_tar(bad, [(file_info("a"), b"1"), (file_info("a"), b"2")])
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert "appears twice" in caught.value.diagnostics[0].message
    none = tmp_path / "none.tar"
    write_tar(none, [(file_info("a"), b"1")])
    with pytest.raises(KinforgeError) as caught:
        unpack(none, tmp_path / "v")
    assert "no component.json" in caught.value.diagnostics[0].message


def test_members_the_manifest_does_not_list_or_misses_are_integrity_errors(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    members = {}
    with tarfile.open(archive) as tar:
        for info in tar:
            members[info.name] = tar.extractfile(info).read()
    members["extra.json"] = b"{}"
    del members["fixture.tests.json"]
    odd = tmp_path / "odd.tar"
    write_tar(odd, [(file_info(n), d) for n, d in members.items()])
    with pytest.raises(KinforgeError) as caught:
        unpack(odd, tmp_path / "u")
    messages = " | ".join(d.message for d in caught.value.diagnostics)
    assert "extra.json is in the archive but not in the manifest" in messages
    assert "fixture.tests.json is in the manifest but not in the archive" in messages


def test_a_non_empty_destination_is_refused(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "keep.txt").write_text("mine")
    with pytest.raises(KinforgeError):
        unpack(archive, busy)
    assert (busy / "keep.txt").read_text() == "mine"


@pytest.mark.parametrize(
    "edit",
    [
        lambda m: m.update(extra=1),
        lambda m: m.pop("owner"),
        lambda m: m.update(version="one"),
        lambda m: m.update(name="1bad"),
        lambda m: m.update(schema_versions=[]),
        lambda m: m.update(source_url=" "),
        lambda m: m.update(licenses={"fixture.json": "not a licence!"}),
        lambda m: m.update(licenses={"ghost.json": "MIT"}),
        lambda m: m.update(format="kinforge.component-package/2"),
        lambda m: m["fixture"].update(extra="x"),
    ],
)
def test_a_malformed_authored_manifest_is_rejected_when_packing(tmp_path, edit):
    source = package(tmp_path)
    path = source / "component.json"
    manifest = json.loads(path.read_text())
    edit(manifest)
    path.write_text(json.dumps(manifest))
    with pytest.raises(KinforgeError) as caught:
        pack(source, tmp_path / "p.tar")
    assert caught.value.diagnostics[0].code == "KF120"


def test_a_link_in_the_source_directory_is_refused(tmp_path):
    source = package(tmp_path)
    (source / "alias.json").symlink_to(source / "fixture.json")
    with pytest.raises(KinforgeError) as caught:
        pack(source, tmp_path / "p.tar")
    assert "is a link" in caught.value.diagnostics[0].message


def test_the_fixture_must_be_in_the_package(tmp_path):
    source = package(tmp_path)
    (source / "fixture.tests.json").unlink()
    with pytest.raises(KinforgeError) as caught:
        pack(source, tmp_path / "p.tar")
    assert "fixture file" in caught.value.diagnostics[0].message


def test_the_size_limits_are_enforced(tmp_path, monkeypatch):
    import kinforge.components.archive as archive

    source = package(tmp_path)
    monkeypatch.setattr(archive, "MAX_FILES", 2)
    with pytest.raises(KinforgeError):
        pack(source, tmp_path / "p.tar")
    monkeypatch.setattr(archive, "MAX_FILES", 1000)
    monkeypatch.setattr(archive, "MAX_FILE_BYTES", 10)
    with pytest.raises(KinforgeError):
        pack(source, tmp_path / "q.tar")


def test_nothing_in_a_package_is_executed(tmp_path):
    source = package(tmp_path)
    (source / "hook.py").write_text("raise SystemExit('executed')\n")
    (source / "run.sh").write_text("exit 99\n")
    archive = tmp_path / "p.tar"
    pack(source, archive)
    unpack(archive, tmp_path / "u")  # the files are data: they arrive, they never run
    assert (tmp_path / "u" / "hook.py").is_file()
    assert read_manifest(archive).name == "parametric_conveyor"


def test_a_missing_manifest_or_archive_is_a_located_error(tmp_path):
    source = package(tmp_path)
    (source / "component.json").unlink()
    with pytest.raises(KinforgeError) as caught:
        pack(source, tmp_path / "p.tar")
    assert caught.value.diagnostics[0].code == "KF120"
    with pytest.raises(KinforgeError) as caught:
        unpack(tmp_path / "nothing.tar", tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"
    junk = tmp_path / "junk.tar"
    junk.write_bytes(b"this is not a tar file" * 100)
    with pytest.raises(KinforgeError):
        unpack(junk, tmp_path / "v")


@pytest.mark.parametrize(
    "manifest",
    [b"not json", b"[]", b'{"format": "kinforge.component-package/2"}', b"{}"],
)
def test_a_malformed_manifest_inside_an_archive_is_rejected(tmp_path, manifest):
    bad = tmp_path / "bad.tar"
    write_tar(bad, [(file_info("component.json"), manifest)])
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"
    assert "malformed" in caught.value.diagnostics[0].message
    assert not (tmp_path / "u").exists()


def test_a_destination_that_is_a_file_is_refused(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    target = tmp_path / "file"
    target.write_text("x")
    with pytest.raises(KinforgeError):
        unpack(archive, target)
    assert target.read_text() == "x"


def test_a_size_mismatch_is_an_integrity_error(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    members = {}
    with tarfile.open(archive) as tar:
        for info in tar:
            members[info.name] = tar.extractfile(info).read()
    manifest = json.loads(members["component.json"])
    manifest["files"][0]["size"] += 1
    members["component.json"] = json.dumps(manifest).encode()
    odd = tmp_path / "odd.tar"
    write_tar(odd, [(file_info(n), d) for n, d in members.items()])
    with pytest.raises(KinforgeError) as caught:
        unpack(odd, tmp_path / "u")
    assert "different size" in caught.value.diagnostics[0].message


def test_check_package_reports_a_missing_lock_as_a_lock_error(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    target = tmp_path / "u"
    unpack(archive, target)
    (target / "fixture.lock.json").unlink()
    with pytest.raises(KinforgeError) as caught:
        check_package(target)
    assert caught.value.diagnostics[0].code == "KF111"


# --- the command line ----------------------------------------------------------------


def run(*argv):
    from kinforge.cli import main

    return main(["component", *argv])


def test_pack_unpack_and_check_through_the_command_line(tmp_path, capsys):
    source = package(tmp_path)
    archive = tmp_path / "out dir" / "c.tar"
    assert run("pack", str(source), "--out", str(archive)) == 0
    out = capsys.readouterr().out
    digest = out.split("sha256 ")[1].split()[0]
    assert digest == sha(archive.read_bytes())
    target = tmp_path / "unpacked here"
    assert run("unpack", str(archive), "--out", str(target), "--sha256", digest) == 0
    assert "Unpacked parametric_conveyor@1" in capsys.readouterr().out
    assert run("check", str(target)) == 0
    assert "parametric_conveyor@1: ok" in capsys.readouterr().out
    assert run("check", str(archive), "--sha256", digest) == 0  # an archive checks too


def test_check_fails_on_a_changed_file_in_an_unpacked_package(tmp_path, capsys):
    archive = tmp_path / "c.tar"
    pack(package(tmp_path, mesh=True), archive)
    target = tmp_path / "u"
    unpack(archive, target)
    (target / "assets" / "guard.stl").write_bytes(b"other")
    assert run("check", str(target)) == 1
    err = capsys.readouterr().err
    assert "KF121" in err and "assets/guard.stl changed: recorded" in err


def test_check_fails_on_a_missing_licence_unless_allowed(tmp_path, capsys):
    licenses = {"parts/parametric_conveyor.component.json": "Apache-2.0"}
    archive = tmp_path / "c.tar"
    pack(package(tmp_path, licenses=licenses), archive)
    assert run("check", str(archive)) == 1
    out = capsys.readouterr().out
    assert "fixture.json: no SPDX licence recorded" in out
    assert run("check", str(archive), "--allow-unlicensed") == 0


def test_the_command_reports_integrity_and_usage_errors(tmp_path, capsys):
    archive = tmp_path / "c.tar"
    pack(package(tmp_path), archive)
    assert (
        run("unpack", str(archive), "--out", str(tmp_path / "u"), "--sha256", "0" * 64)
        == 1
    )
    assert "KF121" in capsys.readouterr().err and not (tmp_path / "u").exists()
    assert run("check", str(archive), "--sha256", "0" * 64) == 1
    assert run("pack", str(tmp_path / "nothing"), "--out", str(tmp_path / "x.tar")) == 1
    assert "KF120" in capsys.readouterr().err
    with pytest.raises(SystemExit) as caught:
        run()
    assert caught.value.code == 2


def test_check_rejects_an_unpacked_package_with_an_extra_file(tmp_path, capsys):
    archive = tmp_path / "c.tar"
    pack(package(tmp_path), archive)
    target = tmp_path / "u"
    unpack(archive, target)
    (target / "extra.json").write_text("{}")
    assert run("check", str(target)) == 1
    assert "extra.json is present but not in the manifest" in capsys.readouterr().err


# --- hostile manifests and names (review of #196) -----------------------------------


def repack(tmp_path: Path, edit) -> Path:
    """Pack the conveyor, let ``edit(manifest, members)`` change it, write it back."""
    good = tmp_path / "good.tar"
    pack(package(tmp_path), good)
    with tarfile.open(good) as tar:
        members = {
            info.name: tar.extractfile(info).read() for info in tar if info.isreg()
        }
    manifest = json.loads(members.pop("component.json"))
    edit(manifest, members)
    for entry in manifest["files"]:
        if entry["path"] in members:
            entry["sha256"] = sha(members[entry["path"]])
            entry["size"] = len(members[entry["path"]])
    bad = tmp_path / "hostile.tar"
    data = json.dumps(manifest).encode()
    write_tar(
        bad,
        [(file_info("component.json"), data)]
        + [(file_info(name), body) for name, body in sorted(members.items())],
    )
    return bad


@pytest.mark.parametrize("where", ["absolute", "relative"])
def test_fixture_paths_outside_the_package_are_refused(tmp_path, where):
    outside = package(tmp_path / "elsewhere")

    def edit(manifest, members):
        if where == "absolute":
            document = str(outside / "fixture.json")
        else:
            document = "../elsewhere/conveyor package/fixture.json"
        manifest["fixture"]["document"] = document

    bad = repack(tmp_path, edit)
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"
    assert not (tmp_path / "u").exists()


def test_a_fixture_that_is_not_a_listed_file_is_refused(tmp_path):
    def edit(manifest, members):
        del members["fixture.tests.json"]
        manifest["files"] = [
            f for f in manifest["files"] if f["path"] != "fixture.tests.json"
        ]

    with pytest.raises(KinforgeError) as caught:
        unpack(repack(tmp_path, edit), tmp_path / "u")
    assert "fixture suite" in caught.value.diagnostics[0].message


def test_check_package_refuses_an_edited_fixture_path_on_disk(tmp_path):
    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    unpacked = unpack(archive, tmp_path / "u").directory
    manifest = json.loads((unpacked / "component.json").read_text())
    manifest["fixture"]["suite"] = "/etc/hosts"
    (unpacked / "component.json").write_text(json.dumps(manifest))
    with pytest.raises(KinforgeError) as caught:
        check_package(unpacked)
    assert caught.value.diagnostics[0].code == "KF120"


@pytest.mark.parametrize(
    "first, second",
    [("a.json", "A.JSON"), ("café.json", "café.json")],
)
def test_names_that_collide_on_disk_are_refused(tmp_path, first, second):
    def edit(manifest, members):
        for name, body in ((first, b"1"), (second, b"2")):
            members[name] = body
            manifest["files"].append(
                {"path": name, "size": 1, "sha256": "", "license": None}
            )

    with pytest.raises(KinforgeError) as caught:
        unpack(repack(tmp_path, edit), tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"
    assert "same file" in caught.value.diagnostics[0].message
    assert not (tmp_path / "u").exists()


def test_a_file_that_is_also_a_directory_is_refused_before_writing(tmp_path):
    def edit(manifest, members):
        for name in ("x", "x/y"):
            members[name] = b"1"
            manifest["files"].append(
                {"path": name, "size": 1, "sha256": "", "license": None}
            )

    with pytest.raises(KinforgeError) as caught:
        unpack(repack(tmp_path, edit), tmp_path / "u")
    assert "also a directory" in caught.value.diagnostics[0].message
    assert not (tmp_path / "u").exists()


@pytest.mark.parametrize(
    "name",
    [
        "a\nb.json",
        "a" + chr(0x202E) + "b.json",
        "a.json:s",
        "parts/CON",
        "parts/nul.txt",
        "a.",
        "a ",
        "x" * 300,
    ],
)
def test_names_unsafe_on_some_platform_are_refused(tmp_path, name):
    bad = tmp_path / "bad.tar"
    write_tar(bad, [(file_info(name), b"{}")])
    with pytest.raises(KinforgeError) as caught:
        unpack(bad, tmp_path / "u")
    assert caught.value.diagnostics[0].code == "KF120"


def test_an_oversized_archive_file_is_refused_before_reading(tmp_path, monkeypatch):
    import kinforge.components.archive as archive_module

    archive = tmp_path / "p.tar"
    pack(package(tmp_path), archive)
    monkeypatch.setattr(archive_module, "MAX_ARCHIVE_BYTES", 1024)
    with pytest.raises(KinforgeError) as caught:
        unpack(archive, tmp_path / "u")
    assert "over the size limit" in caught.value.diagnostics[0].message
