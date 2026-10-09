# Loop Factory — Domain-Pack Loading Contract

> Status: draft · v1.0.0 · 2026-10-06
> Scope: how a client project pins a **domain pack** + **project config** so the
> Loop Factory engine stays domain-blind. Ships alongside
> `recipes/brownfield-migration.yaml`.
> Productisation rule: every line in the *engine* answers "would this change if
> the next client had zero to do with this platform?" If yes → it is not in the
> engine. Domain packs and project config live on the project side.

---

## 1. Layer model (restated)

```
engine          -> zero project strings; LangGraph pipeline is domain-blind
recipe          -> workflow *shape* (waves, gates, cutover, rollback); no domain vocabulary
domain pack     -> client-specific semantics, assertions, checklists; project-side skills
project config  -> where the pack + context live; model endpoint; overrides
```

Each layer knows only the one below it. The engine knows recipes and packs
exist but not their content.

## 2. How a project pins its domain pack + config

The engine already has the seam — no new loading path is introduced. A project
pins a domain pack by pointing the **existing** `skills_dir` override at the
pack directory, and points the **existing** `context_folder` at the project's
ArcKit context.

### 2.1 The `SKILLS_DIR` override (existing mechanism)

Resolution chain (`config/loader.py::_resolve`, env > yaml > default):

| Priority | Source | Key |
|---|---|---|
| 1 | environment variable | `SKILLS_DIR` |
| 2 | `config/config.yaml` | `paths.skills_dir` |
| 3 | built-in default | `skills` (the repo's generic pack) |

`tools/loader.py` scans `skills_dir` for `SKILL.md` files; the engine loads
whatever it finds. A domain pack is just **another set of SKILL.md files**
(plus a `SKILLS_INDEX.json`) in its own directory. To pin one, a project sets:

```bash
SKILLS_DIR=/opt/projects/<client>/loopfactory/skills
# OR in a project-level config/config.yaml:
paths:
  skills_dir: /opt/projects/<client>/loopfactory/skills
```

The generic repo skills remain the default when no override is set; a pinned
pack can *add to* or *shadow* the defaults (loader scans the pinned dir; the
registry merges with the local skills as the baseline when `skills_dir` is the
repo default).

### 2.2 Project-level config + context

A project keeps a `loopfactory/` tree on the project side (example = the
SingData/EDI estate, but the shape is generic):

```
<client>/loopfactory/
├── config.yaml                 # project overrides only: skills_dir, context, model endpoint
└── skills/                     # the domain pack: assertion/semantics/checklist skills
    ├── SKILLS_INDEX.json
    ├── ack-layer-assertions/SKILL.md       # transport/delivery/processing/record-layer checks
    ├── document-outcome-semantics/SKILL.md  # what "correct" means per doc/message type
    └── per-asset-gate/SKILL.md             # per-asset pre-migration N-question gate
```

`config.yaml` (project side) pins the pack + context, all via existing keys:

```yaml
paths:
  skills_dir: ./skills                       # the domain pack (SKILLS_DIR)
  workspace_dir: ./output
# context_folder is set at run start (DISCOVER setup / POST /api/start body)
# -> points at the ArcKit 000-global tree (ARC-000-*.md + .arckit/intake/*.json)
services:
  llm:
    base_url: http://<host>:8080/v1          # per-client model endpoint
    model: <client-model>
```

### 2.3 Where the project's context lives

All project knowledge enters through the **Context Folder** + config, never
through engine code. The Context Folder is the ArcKit `000-global` tree:

```
<client>/arckit/projects/000-global/
├── ARC-000-*.md                  # ADMP, OASEC, OAPR, STKE, ADMP, ... (consumed, not code)
├── .arckit/intake/*.json         # application-inventory, application-rationalization, ...
└── diagrams/                     # referenced as context, not parsed by the engine
```

The engine *consumes* `ARC-000-*.md` + intake JSONs. It **never shares code**
with ArcKit. Same for Digital Twins: the estate's ontology (asset types,
document/message types, downstream-outcome types, acknowledgement layers as
node types) is a graph the twin owns; the factory reads reconciliation
outcomes through it. Decoupling happens at the *artifact* interface, so the
tools evolve independently.

## 3. What a domain pack provides (the EDI example, shown for grounding)

The EDI estate's pack is one concrete instance of the contract. The next
client (e.g. a Boomi or MuleSoft estate) ships the *same* recipe with a
*different* pack — the EDI pack stays with its client project.

| Pack skill | What it carries (EDI example) |
|---|---|
| `ack-layer-assertions` | The four-ack-layer checks: (1) transport/MDN, (2) transaction-set-control ack, (3) business-ack, (4) downstream record/order number. An event is "correct" only when all four layers line up; delivery-without-downstream-effect is a **fail**, not a pass. |
| `document-outcome-semantics` | Per document/message type, what "correct outcome" means (e.g. an inbound order → a downstream order record; an ASN → a delivery record; an invoice → a billing record). |
| `per-asset-gate` | The per-asset pre-migration checklist (the "9-question gate"): transport, message set, downstream coupling, classification class, replay idempotency, cert/expiry, rollback path, parallel-run assertions, cutover window. An asset is not cutover-ready until it passes. |
| `classification` | The asset-class vocabulary (simple / medium / complex) and the rules that assign each asset a class. |
| `parallel-run-assertions` | The concrete content behind the recipe's platform-agnostic invariants (no-loss, no-duplication, no-silent-misprocessing, cert-expiry-tracked). |

> **Note (grounding):** the four-ack-layer names above are written generically
> on purpose — the *names* of the layers are the domain pack's job. The recipe
> and engine only reference "the pack's acknowledgement-layer assertions."
> Do not let the specific names leak upward.

## 4. Loading sequence (run start, DISCOVER)

1. Engine resolves `skills_dir` (env > yaml > default). If a project pack is
   pinned, it is scanned; its skills join the registry.
2. DISCOVER setup reads `context_folder` (ArcKit 000-global). ArcKit
   pre-scan auto-populates setup + interview from valid `ARC-000-*.md` +
   intake JSONs (existing `files=` mode when `arckit_artifacts` is set).
3. The `brownfield-migration` recipe is selected (vs the implicit greenfield
   default) — via a run-mode field in config / start body. It declares the
   wave/gate/cutover shape; the *content* comes from the pinned pack.
4. Each classification wave runs the base 7-phase pipeline scoped to the
   wave's assets; VERIFY runs the pack's parallel-run assertions as
   machine-checkable acceptance tests; the reconciliation gate (HIL) gates
   wave advance.

## 5. Decoupling invariants (the test)

- **Engine:** zero project strings — `graph/` and the repo `skills/` contain no
  platform, protocol, document, partner, or client-path names.
- **Recipe:** no domain vocabulary — `brownfield-migration.yaml` describes
  waves/gates/cutover/rollback shape only.
- **Pack + config:** all client specifics live here, project-side, pinned via
  the existing `SKILLS_DIR` + context-folder override.

If a line would change for a non-EDI client, it does not belong in the engine
or the recipe.
