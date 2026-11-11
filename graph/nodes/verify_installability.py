"""D2 installability check for the VERIFY node.

Deterministic, LLM-free probe of the generated project:

  1. *layout* — find a top-level Python package. Accepted shapes:
     - ``src/<pkg>/__init__.py``  (src layout, layout="src")
     - ``<pkg>/__init__.py``      (flat layout, layout="flat")
     - ``app/__init__.py``        (treated as flat, layout="flat")
     When no package dir is found and no package is declared, the check is
     not applicable and returns ``ok=True`` with ``skipped=True``.
  2. *import probe* — run a short ``<python> -c "import <pkg>..."`` in the
     project dir using the project's own venv python when present, else the
     system python3. A non-zero exit marks the project as not installable.

The function is pure w.r.t. side effects: it only reads the tree and runs
one bounded subprocess. Callers fold ``result["ok"] is False`` into
``verify_status = "fail"`` via the ``installability`` artifact.
"""

import re as _re
import shutil
import subprocess
import time
from pathlib import Path

from config.bounds_loader import bounds

_PKG_NAME_HINTS = ("gloryev", "app")
_SKIP_DIRS = ("src", "tests", "build", "dist", ".git", ".venv", "venv")


def _declared_package_name(project_path: str) -> str:
    """Best-effort read of the declared top-level package name from
    pyproject.toml / setup.py / setup.cfg. Returns "" when undetermined.
    """
    proj = Path(project_path)
    pattern = _re.compile(r"\bname\s*=\s*[\"\\']([\w-]+)[\"\\']")
    for fname in ("pyproject.toml", "setup.py", "setup.cfg"):
        f = proj / fname
        if not f.is_file():
            continue
        try:
            text = f.read_text()
        except Exception:
            continue
        m = pattern.search(text)
        if m:
            return m.group(1)
    return ""


def _find_package_dir(project_path: str) -> tuple[Path | None, str]:
    """Return (pkg_dir, layout) for the first accepted layout, or (None, "")."""
    proj = Path(project_path)
    declared = _declared_package_name(project_path)
    hints = list(dict.fromkeys([h for h in [declared] + list(_PKG_NAME_HINTS) if h]))

    # 1) src/<pkg>/__init__.py
    src_root = proj / "src"
    if src_root.is_dir():
        for child in sorted(src_root.iterdir()):
            if child.is_dir() and (child / "__init__.py").is_file():
                return child, "src"

    # 2) flat <pkg>/__init__.py at the project root
    for child in sorted(proj.iterdir()):
        if not child.is_dir() or child.name in _SKIP_DIRS:
            continue
        if (child / "__init__.py").is_file() and child.name in hints:
            return child, "flat"

    # 3) app/__init__.py explicitly
    app_dir = proj / "app"
    if app_dir.is_dir() and (app_dir / "__init__.py").is_file():
        return app_dir, "flat"

    return None, ""


def _python_bin(project_path: str, override: str | None) -> str:
    if override:
        return override
    from graph.nodes.verify_tooling import _find_venv_python

    return _find_venv_python(project_path) or shutil.which("python3") or "python3"


def check_installability(
    project_path: str,
    python_bin: str | None = None,
    timeout_s: int | None = None,
) -> dict:
    """Run the D2 installability probe. Returns a result dict:

    {
      "ok": bool,
      "skipped": bool,
      "layout": "src"|"flat"|"" ,
      "package": str,           # package name (dir name)
      "reason": str,           # why ok=False or why skipped
      "import_error": str,     # import-probe stderr (empty when ok)
      "python": str,           # interpreter used for the probe
      "elapsed_s": float,
    }
    """
    result: dict = {
        "ok": False,
        "skipped": False,
        "layout": "",
        "package": "",
        "reason": "",
        "import_error": "",
        "python": "",
        "elapsed_s": 0.0,
    }
    t0 = time.time()

    if not project_path or not Path(project_path).is_dir():
        result["reason"] = "project path does not exist"
        result["elapsed_s"] = time.time() - t0
        return result

    pkg_dir, layout = _find_package_dir(project_path)
    declared = _declared_package_name(project_path)
    if pkg_dir is None and not declared:
        result.update(
            ok=True,
            skipped=True,
            layout="",
            reason="skipped: no declared package layout found",
        )
        result["elapsed_s"] = time.time() - t0
        return result

    if pkg_dir is None:
        result["reason"] = (
            "no package layout found (need src/<pkg>/ or <pkg>/__init__.py)"
        )
        result["elapsed_s"] = time.time() - t0
        return result

    result["layout"] = layout
    result["package"] = pkg_dir.name
    # For a src layout the importable top-level is the inner pkg dir, and the
    # package root to put on sys.path is the "src" dir. For a flat layout the
    # top-level is the dir itself and the root is the project dir.
    top_level = pkg_dir.name
    # Absolute: the probe runs with cwd=project_path, so a relative root
    # (LF's default ./output/<proj>) would resolve twice and miss the package.
    sys_path_root = str(pkg_dir.parent.resolve())

    py = _python_bin(project_path, python_bin)
    result["python"] = py
    probe = f"import sys; sys.path.insert(0, {sys_path_root!r}); import {top_level}"
    try:
        proc = subprocess.run(
            [py, "-c", probe],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=timeout_s or bounds.verify.acceptance_timeout_s,
        )
    except Exception as e:  # noqa: BLE001 - probe must never crash the gate
        result["reason"] = f"probe error: {e}"
        result["elapsed_s"] = time.time() - t0
        return result

    if proc.returncode == 0:
        result["ok"] = True
    else:
        result["reason"] = "import probe failed"
        result["import_error"] = (proc.stderr or proc.stdout or "").strip()[:500]

    result["elapsed_s"] = time.time() - t0
    return result
