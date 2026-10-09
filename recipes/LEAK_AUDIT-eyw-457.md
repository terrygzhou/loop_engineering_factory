# EYW-457 — Loop Factory EDI-Decoupling: Leak Audit + Deliverables

> Status: in_review · 2026-10-06 · Owner: CEO · Repo: `loop_engineering_factory`
> Scope: keep the Loop Factory engine decoupled from the SingData/EDI migration.
> Three work items: (1) leak audit, (2) brownfield-migration recipe, (3) domain-pack loading contract.

---

## 1. Leak audit (work item 1) — result: CLEAN

Scanned `graph/` (nodes/state/edges/executor/main) and `skills/` for project-specific
strings: `EDI`, `BizTalk`, `997`, `855`, `X12`, `AS2`, `MDN`, `SAP`, `IDoc`,
`partner`, `singdata`, `Boomi`, `MuleSoft`, `ack-layer`, `four-ack`, `9-question`,
`per-interface`, `singdata` paths.

**No project-specific leaks found in the engine.** Findings were all false positives:

| Match | Location | Verdict |
|---|---|---|
| `greenfield` | `graph/nodes/discover*`, `graph/executor.py` | Generic project-type default, **not** a domain leak. `greenfield` vs `brownfield` is a recipe/mode concept, engine-neutral. |
| `partner` | `skills/idea-refine/SKILL.md` ("thinking partner", "ideation partner") | Generic word, not an EDI trading partner. |
| `MDN` | `skills/source-driven-development/SKILL.md` (web docs: "MDN, web.dev, html.spec.whatwg.org") | Web-docs site, not an EDI acknowledgement. |
| `migration` | `skills/docker-compose-deployment/SKILL.md` (Alembic DB-schema migrations) | DB-schema migration, not platform migration. |
| `reconcile` | `skills/doubt-driven-development/`, `context-engineering/` | Design-reconciliation + optimistic-update reconciliation, not EDI message reconciliation. |

**Conclusion:** the engine already answers the productisation test — nothing EDI/BizTalk
specific entered `graph/` or `skills/`. No code was moved out. The decoupling risk is
*forward-looking* (don't let migration specifics leak in as the EDI build proceeds),
which is exactly what the recipe + contract below enforce.

## 2. Brownfield-migration recipe (work item 2)

Drafted `recipes/brownfield-migration.yaml` — generic, no domain vocabulary.

Workflow shape (as required): **classification waves → per-wave reconciliation
gates → cutover waves with rollback triggers → parallel-run assertions.**

- 5 waves: `wave-0` discovery/definition, `wave-1` foundation, `wave-2` complex-logic,
  `wave-3` cutover (ordered sub-waves), `wave-4` decommission + hypercare.
- Per-wave HIL reconciliation gate (reuses the engine's existing `interrupt()`);
  a failing gate loops the wave to BUILD; budget-exhausted → ERROR.
- Cutover: lowest-risk-first sub-wave ordering; per-sub-wave rollback triggers
  (error-rate, silent-misprocessing, rollback-window) + required documented rollback.
- Parallel-run invariants (platform-agnostic): no-loss, no-duplication,
  no-silent-misprocessing, cert-expiry-tracked. The *content* of each assertion is
  delegated to the domain pack (`domain_pack://parallel-run-assertions`); the recipe
  only fixes the invariants every migration must satisfy.
- Pipeline mapping: reuses the engine's standard 7-phase pipeline; each wave is one
  scoped pass. The recipe adds **no engine code** — it declares which phases carry
  wave/gate/cutover behaviour and the wave-advance rule.

Sits next to the greenfield recipe (the implicit single-pipeline mode). This is the
shippable reusable asset: the same recipe goes to a Boomi or MuleSoft estate; only the
domain pack changes.

## 3. Domain-pack loading contract (work item 3)

Documented in `recipes/DOMAIN_PACK_CONTRACT.md` (shipped in the repo; mirrored to the
project side). Key points:

- **No new loading path.** A project pins its domain pack through the **existing**
  `skills_dir` override — resolution chain `SKILLS_DIR` env > `config.paths.skills_dir`
  > repo default `skills` (`config/loader.py::_resolve`, `tools/loader.py`).
- **Where a project pins pack + config:** a project-side `loopfactory/` tree:
  `config.yaml` (overrides only: `skills_dir`, model endpoint) + `skills/` (the domain
  pack) + the Context Folder pointed at the ArcKit `000-global` tree
  (`ARC-000-*.md` + `.arckit/intake/*.json`).
- **EDI example grounded (not invented):** the pack carries
  `ack-layer-assertions` (four-ack layers: transport/MDN, transaction-set-control ack,
  business-ack, downstream order number), `document-outcome-semantics`,
  `per-asset-gate` (the per-asset N-question gate), `classification`,
  `parallel-run-assertions`. All stay project-side; the layer *names* are the pack's job
  and must not leak upward into the recipe or engine.
- **Contract with ArcKit / Digital Twins is files, not code:** the factory consumes
  `ARC-000-*.md` + intake JSONs; the twin owns the estate ontology; the factory reads
  reconciliation outcomes through it.

## 4. Acceptance rule applied

Every deliverable passed: *"would this file change if the next client had zero to do
with this platform?"* — engine: no change (domain-blind); recipe: no change (shape
only); pack + config: change per client (correctly project-side). EDI-specific content
lives in the EDI pack on the project side, loaded via the existing `SKILLS_DIR` override.

## 5. Files produced

| File | Location | Purpose |
|---|---|---|
| `recipes/brownfield-migration.yaml` | repo | Generic reusable migration recipe |
| `recipes/DOMAIN_PACK_CONTRACT.md` | repo | How a project pins pack + config (shippable) |
| `recipes/LEAK_AUDIT-eyw-457.md` | repo + vault | This audit |
| `<client>/loopfactory/{config.yaml,skills/}` | project side (SingData example) | Domain-pack skeleton |
| `EYW-457-...md` | `Eywalink/Projects/Loop-Engineering-Factory/` | Vault mirror |

## 6. Follow-ups (not in this run)

- Wire a `recipe`/`mode` selection field into the run start (config / `POST /api/start`)
  so a run can opt into `brownfield-migration` vs the greenfield default — a small engine
  seam, kept domain-blind.
- Build the SingData EDI pack skills (`ack-layer-assertions`, `document-outcome-semantics`,
  `per-asset-gate`, `classification`, `parallel-run-assertions`) from the Case1 analysis.
- Add a CI lint that greps `graph/` + repo `skills/` for the leak keyword list and fails
  on any project-specific string (mechanical enforcement of the decoupling rule).
