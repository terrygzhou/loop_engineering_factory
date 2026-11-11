"""Tests for the D2 installability check in VERIFY (defect D2).

The generated project must be pip-installable / importable: a `src/`
(or flat) package layout with an `__init__.py`, and a top-level import
probe that succeeds. A failure folds into verify_status via the
`installability` artifact.
"""

from pathlib import Path

from graph.nodes.verify_installability import check_installability


# ── helpers to build minimal project fixtures ──


def _make_pkg_project(tmp_path: Path, package="gloryev") -> Path:
    """Minimal installable layout: src/<pkg>/__init__.py + a module."""
    pkg_dir = tmp_path / "src" / package
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text(f'"""{package}"""')
    (pkg_dir / "core.py").write_text("VALUE = 1\n")
    # pyproject with the package name
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "{package}"\nversion = "0.1.0"\n'
        f'packages = ["src/{package}"]\n'
    )
    return tmp_path


def _make_src_pkg_project(tmp_path: Path, package="gloryev") -> Path:
    """Flat layout: <pkg>/__init__.py (no src/)."""
    pkg_dir = tmp_path / package
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text(f'"""{package}"""')
    (pkg_dir / "core.py").write_text("VALUE = 1\n")
    # pyproject so the flat pkg name is discoverable by name
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "{package}"\nversion = "0.1.0"\npackages = ["{package}"]\n'
    )
    return tmp_path


def test_src_layout_passes(tmp_path):
    proj = _make_pkg_project(tmp_path)
    result = check_installability(str(proj), python_bin=None)
    assert result["ok"] is True, result
    assert result["layout"] == "src"
    assert result["package"] == "gloryev"
    assert result.get("import_error") in (None, "")


def test_flat_layout_passes(tmp_path):
    proj = _make_src_pkg_project(tmp_path)
    result = check_installability(str(proj), python_bin=None)
    assert result["ok"] is True, result
    assert result["layout"] == "flat"


def test_relative_project_path_passes(tmp_path, monkeypatch):
    # LF passes project_path relative (./output/<proj>) and the probe runs
    # with cwd=project_path, so a relative sys.path root resolved twice.
    proj = _make_pkg_project(tmp_path / "proj")
    monkeypatch.chdir(proj.parent)
    result = check_installability("./proj", python_bin=None)
    assert result["ok"] is True, result


def test_no_package_dir_fails(tmp_path):
    # Only pyproject, no actual package dir.
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "gloryev"\nversion = "0.1.0"\n'
    )
    result = check_installability(str(tmp_path), python_bin=None)
    assert result["ok"] is False
    assert (
        "no package" in (result.get("reason") or "").lower()
        or "package" in (result.get("reason") or "").lower()
    )


def test_import_error_fails(tmp_path):
    """Layout is fine but the package raises on import -> not installable."""
    pkg_dir = tmp_path / "src" / "gloryev"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text("raise ImportError('broken')\n")
    result = check_installability(str(tmp_path), python_bin=None)
    assert result["ok"] is False
    assert "ImportError" in (
        result.get("import_error") or ""
    ) or "ModuleNotFoundError" in (result.get("import_error") or "")


def test_missing_project_is_not_ok(tmp_path):
    result = check_installability(str(tmp_path / "does-not-exist"), python_bin=None)
    assert result["ok"] is False


def test_no_declared_package_is_skipped_ok(tmp_path):
    """No pyproject/setup/setup.cfg and no package dir -> not applicable."""
    (tmp_path / "README.md").write_text("no package here")
    result = check_installability(str(tmp_path), python_bin=None)
    assert result["ok"] is True
    assert result.get("skipped") is True
    assert "skipped" in (result.get("reason") or "").lower()


def test_declared_package_without_layout_fails(tmp_path):
    """pyproject declares package but package dir missing -> installability failure."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "gloryev"\nversion = "0.1.0"\n'
    )
    result = check_installability(str(tmp_path), python_bin=None)
    assert result["ok"] is False
    assert "package" in (result.get("reason") or "").lower()
