# EYW-560 — config/config.yaml stale `project_name` (test-fixture leak) — fix plan

Date: 2026-10-12 (AEST) · Author: agent session · Run: local

## Findings

### F1 — Uncommitted dirty `config/config.yaml` (stale test-fixture value)
Working tree diff:
```diff
-  project_name: Probe
+  project_name: persisted-proj
```
- `persisted-proj` is **not** a real config value. It is the exact string used by
  `tests/test_config_loader.py::test_set_project_name_opt_in_persists` as the
  fixture for the `LOF_PERSIST_PROJECT_NAME=1` opt-in-persistence path.
- The value leaked into the tracked file because that test (or a manual run with
  the env var set) called `set_project_name("persisted-proj")` with
  `LOF_PERSIST_PROJECT_NAME=1`, which writes back to `config/config.yaml`.
- `Probe` is the canonical committed default (per commit `2c2c3e6` and AGENTS.md
  constraint: *"config: default project_name to Probe"*).

**Verdict: do NOT commit the diff. Revert the file to `Probe`.**

### F2 — Test-hygiene defect: `test_set_project_name_opt_in_persists` mutates the tracked config file
`config/loader.py:297` (`set_project_name`) unconditionally calls
`_save_yaml(str(_config_path), _config)` when `LOF_PERSIST_PROJECT_NAME=1`, where
`_config_path` is the **source-tree** `config/config.yaml` (line 72–74). The test
sets the env var and calls the real method, so running the suite with that env
var (or a test that forgets to unset it) **writes to a git-tracked source file**.
This is the root cause of F1.

**Verdict: the test should be isolated so it cannot dirty the tracked config.**

## Fix plan

### Step 1 — Revert the stale value (immediate, zero-risk)
```
git checkout -- config/config.yaml
```
- After: `config/config.yaml` back to `project_name: Probe`, working tree clean.
- Verify: `git status -sb` shows no `M config/config.yaml`; `git diff` empty.

### Step 2 — Isolate the persistence test (root-cause fix)
Goal: `test_set_project_name_opt_in_persists` must exercise the opt-in persist
code path **without** writing to the source-tree `config/config.yaml`.

Options (in order of preference):
1. **Monkeypatch `_config_path` to a tmp file.** In the test, before calling
   `set_project_name`, patch `config.loader._config_path` (and ensure the
   function reads the module-level global at call-time, not a captured local).
   Point it at a `tmp_path / "config.yaml"` seeded with a copy of the real
   config. Assert the write lands in the tmp file and the tracked file is
   byte-identical to its pre-test state.
2. **Add a fixture that snapshots + restores the tracked file.** A
   `autouse` fixture in `tests/conftest.py` (or the test file) that reads
   `config/config.yaml` bytes before each test and rewrites them after, so any
   accidental persistence is undone. This is a safety net, not a fix — pair it
   with option 1.

Chosen: **option 1 (primary)** + **option 2 (safety net via a module-level
autouse fixture in `tests/test_config_loader.py`)**.

### Step 3 — Add a regression assertion
Extend `test_set_project_name_opt_in_persists` (or add a sibling test) to assert:
```python
tracked = loader._config_path.read_text()
# ... call set_project_name("persisted-proj") with env set, pointing at tmp file ...
assert loader._config_path.read_text() == tracked_before, (
    "tracked config.yaml must not be dirtied by the persistence path"
)
```
The existing `test_set_project_name_default_in_memory_only` already guards the
default (no-env) path; this adds the opt-in path guard.

### Step 4 — Run the gate
```
.venv/bin/python3 -m pytest tests/test_config_loader.py -q
```
Then the broader gate per AGENTS.md:
```
.venv/bin/python3 -m pytest tests/ -q   # (with the documented sandbox ignores/deselects)
ruff check .
```

### Step 5 — Commit
- Stage the test + loader changes (if any loader change was needed to make the
  global patchable — likely not, since `_config_path` is module-level and the
  function references it at call-time).
- Revert `config/config.yaml` is **not** a commit — it just makes the working
  tree clean; the file stays at `Probe` (already-committed value).
- Commit message suggestion:
  ```
  test(config): isolate opt-in persistence test from tracked config.yaml (EYW-560)
  ```
- Jeff Review Gate per AGENTS.md before committing.

## Out of scope
- Changing the `Probe` default (it is the intended value).
- Modifying `config/loader.py` persistence semantics (opt-in behaviour is
  correct and documented; only the *test isolation* is the defect).

## Acceptance
- [ ] `git status -sb` clean for `config/config.yaml` (file = `Probe`)
- [ ] `test_set_project_name_opt_in_persists` passes and does not dirty the
      tracked file
- [ ] Autouse fixture restores the tracked file if any future test leaks
- [ ] `pytest tests/test_config_loader.py -q` green; broader suite green
- [ ] `ruff check .` clean
