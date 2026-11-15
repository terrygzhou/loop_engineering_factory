"""Tests for parse_llm_output path sanitization (defect D1).

The LLM-captured file paths in `=== FILE: ... ===` blocks are written to
disk by write_files_to_project. A malformed capture (e.g. the literal
`path/to/file.py ===`But Next.js...` shape) historically produced on-disk
garbage under `output/<project>/path/to/`. The sanitizer drops any
captured path that is not a clean, bounded relative path.
"""

import os

from graph.nodes.build_helpers import _is_safe_relative_path, parse_llm_output

# ── _is_safe_relative_path: valid shapes ──


def test_valid_relative_paths_accepted():
    for p in (
        "app/services/foo.py",
        "tests/test_foo.py",
        "main.py",
        "a/b/c/d.yaml",
        "src/__init__.py",
    ):
        assert _is_safe_relative_path(p) is True, p


# ── _is_safe_relative_path: rejected shapes ──


def test_rejects_absolute_paths():
    for p in ("/etc/passwd", "/abs/file.py", "C:\\windows\\system32\\cmd.exe"):
        assert _is_safe_relative_path(p) is False, p


def test_rejects_home_windows_drive_and_dot_components():
    for p in ("~/secrets.txt", "C:secret", "./ok.py", "./"):
        assert _is_safe_relative_path(p) is False, p


def test_rejects_whitespace_padded_paths():
    # Padding means the capture itself was malformed — reject, don't strip.
    assert _is_safe_relative_path("  app/foo.py  ") is False


def test_rejects_dotdot_components():
    assert _is_safe_relative_path("../outside.py") is False
    assert _is_safe_relative_path("a/../../etc/passwd") is False
    # A lone "." component is harmless but not a real path — reject it.
    assert _is_safe_relative_path("./") is False


def test_rejects_control_characters():
    for p in ("app/foo\n.py", "a/b\0.py", "app/f\tile.py", "a/b\r.py", "app/f\\ile.py"):
        assert _is_safe_relative_path(p) is False, repr(p)


def test_rejects_long_components():
    assert _is_safe_relative_path("a/" + "x" * 151) is False
    assert _is_safe_relative_path("a/" + "x" * 150) is True


def test_rejects_marker_artifacts():
    # The D1 evidence shape: marker text bled into the captured path.
    assert _is_safe_relative_path("path/to/file.py ===But Next.js") is False
    assert _is_safe_relative_path("file.py` ===") is False
    assert _is_safe_relative_path("`file.py`") is False


def test_rejects_empty():
    assert _is_safe_relative_path("") is False


# ── parse_llm_output: FILE branch gates on the sanitizer ──


def _file_block(path: str, code: str = "print(1)\n") -> str:
    return f"=== FILE: {path} ===\n```python\n{code}```"


def test_valid_file_block_kept():
    text = _file_block("app/services/foo.py")
    files, cmds, info = parse_llm_output(text)
    assert ("app/services/foo.py", "print(1)") in files
    assert info.get("malformed_dropped", 0) == 0


def test_marker_bleed_shape_dropped():
    # The exact shape that produced the on-disk `path/to/` garbage.
    text = _file_block("path/to/file.py ===But Next.js...")
    files, cmds, info = parse_llm_output(text)
    assert not any("path/to" in p for p, _ in files)
    assert info.get("malformed_dropped") == 1


def test_unsafe_captured_paths_dropped_and_counted():
    text = (
        _file_block("app/good.py")
        + "\n"
        + _file_block("../evil.py")
        + "\n"
        + _file_block("/etc/passwd")
        + "\n"
        + _file_block("a\nb.py")
    )
    files, cmds, info = parse_llm_output(text)
    assert [p for p, _ in files] == ["app/good.py"]
    assert files[0][1] == "print(1)"
    assert info.get("malformed_dropped") == 3


def test_bare_block_inferred_path_gates_too():
    text = "```python\n# path: ../outside.py\nprint(1)\n```"
    files, cmds, info = parse_llm_output(text)
    assert not any(p == "../outside.py" for p, _ in files)
    assert info.get("malformed_dropped") == 1

    text_ok = "```python\n# path: app/x.py\nprint(1)\n```"
    files_ok, _, info_ok = parse_llm_output(text_ok)
    assert [p for p, _ in files_ok] == ["app/x.py"]
    assert info_ok.get("malformed_dropped") == 0


# ── write_files_to_project: defense-in-depth (D1b) ──


def test_write_files_reports_rejected_paths(tmp_path):
    from graph.nodes.build_helpers import write_files_to_project

    proj = str(tmp_path)
    written, rejected = write_files_to_project(
        [("app/good.py", "print(1)\n"), ("../../evil.py", "x"), ("a\nb.py", "x")],
        proj,
    )
    assert written == ["app/good.py"]
    assert sorted(rejected) == ["../../evil.py", "a\nb.py"]
    assert not (tmp_path / ".." / "evil.py").exists()
    assert os.path.exists(tmp_path / "app" / "good.py")


def test_write_files_still_rejects_realpath_escape(tmp_path):
    from graph.nodes.build_helpers import write_files_to_project

    proj = str(tmp_path)
    written, rejected = write_files_to_project([("app/ok.py", "x")], proj)
    assert written == ["app/ok.py"]
    assert rejected == []


# ── D1-prompt: BUILD prompt uses angle-bracket placeholders, never a bare
#    `path/to/file.py` literal the LLM would echo back into a FILE block ──


def test_build_prompts_use_template_placeholders():
    import inspect

    from graph.nodes import build_legacy_nodes

    source = inspect.getsource(build_legacy_nodes)
    # The placeholders must be present in the prompt text.
    assert "<relative/path/to/file.py>" in source
    assert "<relative/path/to/tests/test_x.py>" in source
    # The bare literal must NOT remain as a FILE-block example.
    assert "=== FILE: path/to/file.py ===" not in source
    assert "=== FILE: tests/test_XXX.py ===" not in source
