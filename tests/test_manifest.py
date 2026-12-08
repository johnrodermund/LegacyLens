import os

from legacy_lens.sandbox.manifest import content_hash, manifest_hash


def _tree(root, files):
    for rel, text in files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_manifest_changes_when_file_changes(tmp_path):
    _tree(tmp_path, [("a/x.txt", "one"), ("b.txt", "two")])
    before = manifest_hash(tmp_path)
    (tmp_path / "a/x.txt").write_text("one!")
    assert manifest_hash(tmp_path) != before


def test_manifest_ignores_walk_order(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    files = [("a/x.txt", "one"), ("b.txt", "two"), ("c/d/e.txt", "three")]
    _tree(first, files)
    _tree(second, list(reversed(files)))
    for rel, _ in files:
        st = os.stat(first / rel)
        os.utime(second / rel, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert manifest_hash(first) == manifest_hash(second)


def test_content_hash_detects_same_size_edit(tmp_path):
    _tree(tmp_path, [("x.txt", "abc")])
    p = tmp_path / "x.txt"
    st = os.stat(p)
    before_manifest, before_content = manifest_hash(tmp_path), content_hash(tmp_path)
    p.write_text("abd")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert manifest_hash(tmp_path) == before_manifest
    assert content_hash(tmp_path) != before_content
