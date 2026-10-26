"""Regression coverage for exact snapshot identity, including delimiter text."""
from mizan.tools.paths import repository_files, snapshot_hash, write_snapshot


def test_embedded_nul_cannot_impersonate_an_added_file(tmp_path):
    first = {"README.md": "doc\0a.py\0value = 99\n", "z.py": "value = 0\n"}
    second = {"README.md": "doc", "a.py": "value = 99\n", "z.py": "value = 0\n"}
    original = tmp_path / "original"
    altered = tmp_path / "altered"
    write_snapshot(first, original)
    write_snapshot(second, altered)
    # Exercise the same filesystem inputs used by queued-input verification.
    assert snapshot_hash(repository_files(original)) != snapshot_hash(repository_files(altered))


def test_hash_is_order_independent_and_versioned():
    first = {"b.py": "value = 2\n", "a.py": "value = 1\n"}
    assert snapshot_hash(first) == snapshot_hash(dict(reversed(list(first.items()))))
    value = snapshot_hash(first)
    assert value.startswith("sha256-v2:")
    assert len(value.removeprefix("sha256-v2:")) == 64


def test_unicode_and_empty_contents_survive_snapshot_roundtrip(tmp_path):
    files = {"README.md": "شرح بالعربية\0説明\n", "value.py": "value = 'مرحبا'\n", "empty.txt": ""}
    destination = tmp_path / "snapshot"
    write_snapshot(files, destination)
    assert snapshot_hash(repository_files(destination)) == snapshot_hash(files)
    renamed = {**files, "other.txt": files["empty.txt"]}
    del renamed["empty.txt"]
    assert snapshot_hash(renamed) != snapshot_hash(files)
    assert snapshot_hash({**files, "empty.txt": "\0"}) != snapshot_hash(files)
    assert snapshot_hash({name: value for name, value in files.items() if name != "empty.txt"}) != snapshot_hash(files)
