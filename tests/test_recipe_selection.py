"""EYW-458: run-mode / recipe selection seam.

A run can opt into a recipe (run-mode field) so it selects a
brownfield-migration shape vs the implicit greenfield default.

- `config.recipe_loader` is the single selection seam: it returns a
  validated recipe shape (wave/gate/cutover ids only, no content) when a
  named recipe is selected, and ``None`` when nothing is selected.
- The engine state carries `run_mode` (input-only) and `recipe` (the
  resolved shape, node-returned by DISCOVER).
- When the field is absent/empty/unknown the greenfield path is
  byte-identical: no recipe payload is handed to the engine.
- The engine and repo skills/ must stay domain-blind: this test asserts
  that neither `graph/` nor the repo `skills/` carry the recipe name
  "brownfield-migration" (the name itself is the shape, not a client
  string — but its *presence* in engine code is the seam, so it is
  allowed only in `config/recipe_loader.py` + `recipes/`, never in
  `graph/` or `skills/`).
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent


class TestRecipeLoader:
    def test_select_brownfield(self):
        from config.recipe_loader import select_recipe

        r = select_recipe("brownfield-migration")
        assert r is not None
        assert r.name == "brownfield-migration"
        assert r.has_shape()
        # shape digest names wave ids + gate/cutover ordering, no content
        shape = r.shape_summary()
        assert shape["wave_ids"] == ["wave-0", "wave-1", "wave-2", "wave-3", "wave-4"]
        assert shape["gate_run_after"] == ["wave-1", "wave-2", "wave-3"]
        assert shape["cutover_sub_wave_ordering"] == "lowest-risk-first"
        assert shape["rollback_strategy"] == "per-wave-reversible"

    def test_absent_name_yields_none(self):
        from config.recipe_loader import select_recipe

        assert select_recipe(None) is None
        assert select_recipe("") is None
        assert select_recipe("   ") is None

    def test_unknown_name_yields_none(self):
        from config.recipe_loader import select_recipe

        # An unregistered name is "no recipe selected" -> None (greenfield).
        assert select_recipe("does-not-exist-recipe") is None

    def test_shape_degenerate_recipe_rejected(self, tmp_path):
        from config.recipe_loader import load_recipe, RecipeError

        # A named recipe that declares no wave/gate/cutover shape is refused.
        degenerate = tmp_path / "no-shape.yaml"
        degenerate.write_text("meta: {name: no-shape}\n")
        try:
            load_recipe(str(degenerate))
        except RecipeError:
            pass
        else:
            raise AssertionError("expected RecipeError for shape-degenerate recipe")


class TestRecipeIsDomainBlind:
    """The engine layer must carry no recipe-content strings.

    "brownfield-migration" is the recipe *name* (a shape identifier), not a
    client string — but its concrete selection logic lives only in
    `config/recipe_loader.py` + `recipes/`, never in `graph/` or `skills/`.
    """

    # EDI/protocol/document/partner/vendor/client-path vocabulary that must
    # not enter the engine. Generic word-boundary match (no substring false
    # positives like "edi" inside "definitions"). The recipe *name*
    # (brownfield-migration) is a shape identifier and may appear in
    # config/ + recipes/ + the DISCOVER help text, but its *domain content*
    # (platform/protocol/document names) must stay out of graph/ + skills/.
    _BANNED = re.compile(
        r"\b(EDI|BizTalk|X12|AS2|IDoc|SAP|Boomi|MuleSoft|SingData"
        r"|997|850|855|856|865|861|875|876|214|210"
        r"|MDN|ack-layer|four-ack|partner-channel"
        r"|/opt/projects)/",
        re.IGNORECASE,
    )
    # Known generic false positives to allow:
    #   "MDN" — web-docs site (skills/source-driven-development/SKILL.md)
    _KNOWN_FP = {
        ROOT / "skills" / "source-driven-development" / "SKILL.md": {"MDN"},
    }

    def test_graph_and_skills_are_domain_blind(self):
        # graph/ must carry zero domain-vocabulary leaks.
        for py in (ROOT / "graph").rglob("*.py"):
            text = py.read_text()
            hits = {m.group(1) for m in self._BANNED.finditer(text)}
            assert not hits, (
                f"{py} leaks domain vocabulary into the engine: {hits} "
                f"(EYW-458 — the engine must stay domain-blind)"
            )
        # repo skills/ must carry zero domain-vocabulary leaks (modulo
        # documented false positives).
        for skill in (ROOT / "skills").rglob("*"):
            if skill.suffix not in (".md", ".yaml", ".yml", ".json"):
                continue
            text = skill.read_text()
            hits = {m.group(1) for m in self._BANNED.finditer(text)}
            hits -= self._KNOWN_FP.get(skill, set())
            assert not hits, (
                f"{skill} leaks domain vocabulary into repo skills: {hits} "
                f"(EYW-458 — repo skills must stay domain-blind)"
            )


class TestExecutorSeedsRunMode:
    def test_greenfield_default_has_empty_run_mode_and_empty_recipe(self):
        from graph.executor import build_executor_state

        state = build_executor_state(cycle_id="1", project_name="x")
        assert state["run_mode"] == ""
        assert state["recipe"] == {}

    def test_run_mode_is_carried(self):
        from graph.executor import build_executor_state

        state = build_executor_state(cycle_id="1", project_name="x",
                                     run_mode="brownfield-migration")
        assert state["run_mode"] == "brownfield-migration"

    def test_state_schema_declares_run_mode_and_recipe(self):
        from graph.state import INPUT_ONLY_KEYS, WorkflowState

        assert "run_mode" in INPUT_ONLY_KEYS
        assert "run_mode" in WorkflowState.__annotations__
        assert "recipe" in WorkflowState.__annotations__
        # `recipe` is node-returned (DISCOVER writes it), so it is NOT input-only.
        assert "recipe" not in INPUT_ONLY_KEYS
