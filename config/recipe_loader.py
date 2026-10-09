"""
Recipe / run-mode selection for the Loop Factory engine.

Domain-blind seam (EYW-458): a run selects a *recipe* (run-mode field) that
decides which ``recipes/*.yaml`` shape drives wave/gate/cutover behaviour.
The engine only ever learns *which* recipe is selected and the *shape* that
recipe declares — it never learns recipe *content*. Content stays in the
project's domain pack (project-side, pinned via the existing skills_dir
override + context folder).

LAYERING (productisation test):
    engine -> recipe -> domain pack -> project config
The engine (graph/) and the repo skills/ must stay domain-blind. A recipe is
a *shape* (wave/gate/cutover/rollback) and never carries platform, protocol,
document, partner or vendor *content*. "Shape-only, no domain vocabulary" is
a CI-lint invariant on recipes/ (the sibling QA issue enforces it); this
module is purely the *selection* seam and does not re-implement that lint.

Byte-identical guarantee: when no recipe is selected (field absent / empty /
unknown), the engine is NOT handed any recipe payload at all — the implicit
greenfield single-pipeline default runs unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import yaml

# ── Base directory: repo root (this file lives in config/) ──
_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_RECIPES_DIR = _REPO_ROOT / "recipes"

# Structural keys a recipe must declare to be a usable *shape*. Absence of
# any of them means the recipe selected only a name and does not declare
# wave/gate/cutover behaviour, which is what the engine keys off.
_SHAPES = ("classification", "gates", "cutover")


class RecipeError(ValueError):
    """Raised when a named recipe cannot be loaded, or is registered but
    shape-degenerate (it declares no wave/gate/cutover shape)."""


class Recipe:
    """A loaded recipe (a workflow *shape* only, never its content)."""

    def __init__(self, name: str, data: Dict[str, Any], source: str):
        self.name = name
        self.data = data
        self.source = source

    def has_shape(self) -> bool:
        """True if the recipe declares the wave/gate/cutover shapes the
        engine keys off (classification + gates + cutover all present)."""
        return all(k in self.data for k in _SHAPES)

    def shape_summary(self) -> Dict[str, Any]:
        """A domain-blind digest of the shape: ids/counts/ordering only.

        This is the only thing the engine is ever handed — it names the wave
        ids, the gate run-after set and the cutover ordering, never assertion
        text or any client specifics.
        """
        waves = [
            w.get("id")
            for w in (self.data.get("classification", {}).get("waves", []) or [])
        ]
        recon = (self.data.get("gates", {}).get("reconciliation", {}) or {})
        cutover = self.data.get("cutover", {}) or {}
        rollback = self.data.get("rollback", {}) or {}
        return {
            "name": self.name,
            "wave_ids": waves,
            "gate_run_after": recon.get("run_after", []),
            "cutover_sub_wave_ordering": cutover.get("sub_wave_ordering", ""),
            "rollback_strategy": rollback.get("strategy", ""),
        }


def _load_file(path: Path) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise RecipeError(f"recipe file not found: {p}")
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except Exception as e:  # noqa: BLE001 — an invalid recipe is a hard load error
        raise RecipeError(f"invalid recipe YAML at {p}: {e}")
    if not isinstance(data, dict):
        raise RecipeError(f"recipe at {p} must be a mapping")
    return data


def load_recipe(name: str, recipes_dir: Optional[str | Path] = None) -> Recipe:
    """Load and validate a recipe by name.

    ``name`` maps to ``<recipes_dir>/<name>.yaml`` (or an explicit
    ``.yaml``/``.yml`` path for a pinned project recipe). A registered recipe
    that declares no wave/gate/cutover shape raises ``RecipeError`` — a
    shape-degenerate selection is a hard error so it is never silently
    swallowed. Unregistered names raise ``RecipeError`` too; callers treat
    that as "no recipe selected" (see ``select_recipe``).
    """
    base = Path(recipes_dir) if recipes_dir else _DEFAULT_RECIPES_DIR
    path = base / f"{name}.yaml"
    if not path.exists():
        cand = Path(name)
        if cand.suffix in (".yaml", ".yml") and cand.exists():
            path = cand
        else:
            raise RecipeError(f"unknown recipe: {name!r} (looked for {path})")

    data = _load_file(path)
    recipe = Recipe(name=path.stem, data=data, source=str(path))
    if not recipe.has_shape():
        raise RecipeError(
            f"recipe {name!r} declares no wave/gate/cutover shape "
            f"(needs keys: {list(_SHAPES)}); refusing a shape-degenerate selection"
        )
    return recipe


def select_recipe(name: Optional[str], recipes_dir: Optional[str | Path] = None):
    """Select a recipe by name; return ``None`` when nothing is selected.

    This is the single entry point the engine uses at run start. ``None`` /
    empty / an unregistered name all yield ``None`` (the implicit greenfield
    default — no recipe payload is handed to the engine). A registered,
    well-shaped recipe returns a validated ``Recipe``.
    """
    if not name or not str(name).strip():
        return None
    try:
        return load_recipe(str(name).strip(), recipes_dir=recipes_dir)
    except RecipeError as e:
        # "no recipe selected" vs "selected a broken recipe": only the
        # *shape-degenerate* / *invalid-YAML* cases are hard errors the
        # caller must see; an unregistered name simply means nothing was
        # selected -> fall back to the greenfield default.
        msg = str(e)
        if msg.startswith("unknown recipe"):
            return None
        raise
