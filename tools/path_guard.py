"""Path jail for user-supplied context/artifact paths (R4).

``context_folder`` / ``arckit_artifacts`` arrive from the Web API
(POST /api/start) and HIL setup answers; without a jail the workflow would
read files from anywhere the process can read. Allowed roots: the repo root
(parent of ``tools/``) plus extra roots from ``LOOP_CONTEXT_ROOTS``
(os.pathsep-separated) appended.

Decision 3 style: violations are reported by returning ``None`` / landing in
the rejected list — never raised.
"""

import os
from pathlib import Path

# Default allowed root: the repo root (parent of tools/).
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _allowed_roots(roots: list[str] | None = None) -> list[Path]:
    """Resolve the allowlist: *roots* when given (else the repo root), with
    LOOP_CONTEXT_ROOTS env extras always appended. Unresolvable entries are
    skipped (never raise)."""
    entries = [str(r) for r in roots] if roots else [str(_REPO_ROOT)]
    entries += [
        p for p in os.environ.get("LOOP_CONTEXT_ROOTS", "").split(os.pathsep) if p.strip()
    ]
    resolved: list[Path] = []
    for entry in entries:
        try:
            resolved.append(Path(entry).expanduser().resolve())
        except (OSError, ValueError):
            continue
    return resolved


def resolve_within_roots(path: str, roots: list[str] | None = None) -> Path | None:
    """Return the resolved Path for *path* when it is contained within one of
    the allowed roots, else ``None``. Expands ``~``, resolves symlinks /
    ``..`` via realpath, and never raises on violations (empty input → None;
    callers apply their own empty-means-skip semantics)."""
    text = str(path or "").strip()
    if not text:
        return None
    try:
        candidate = Path(text).expanduser().resolve()
    except (OSError, ValueError):
        return None
    for root in _allowed_roots(roots):
        # is_relative_to includes equality (path == root is contained).
        if candidate.is_relative_to(root):
            return candidate
    return None


def validate_artifact_paths(
    paths: list[str], roots: list[str] | None = None
) -> tuple[list[str], list[str]]:
    """Split *paths* into ``(allowed, rejected)`` via resolve_within_roots.

    Empty/blank entries are skipped (current semantics: empty = skip). Both
    lists carry the original (stripped) strings; ``rejected`` holds the
    entries that do not resolve inside an allowed root."""
    allowed: list[str] = []
    rejected: list[str] = []
    for raw in paths or []:
        text = str(raw).strip()
        if not text:
            continue
        if resolve_within_roots(text, roots) is None:
            rejected.append(text)
        else:
            allowed.append(text)
    return allowed, rejected
