# Loop Factory

AI agent-driven loop-engineering factory to produce software products based on the architecture and business specifications, with minimal human intervention.

![The UI dashboard](image.png)

> _Screenshot pending: replace `image.png` with a current Web UI capture before publishing._

It is a Self-improving AI-driven software development engine built on LangGraph.

```
DISCOVER → DEFINE → PLAN → ARCH_REVIEW → BUILD → SEED_DATA → VERIFY → SHIP → REFLECT
```

### State Machine

```mermaid
stateDiagram-v2
    direction LR

    [*] --> DISCOVER

    %% Fixed forward edges (graph/main.py)
    DISCOVER --> DEFINE
    DEFINE --> PLAN
    PLAN --> ARCH_REVIEW
    SEED_DATA --> VERIFY
    VERIFY --> SHIP

    %% Conditional edges (graph/edges.py route_phase)
    ARCH_REVIEW --> BUILD : approved
    ARCH_REVIEW --> PLAN : rejected

    BUILD --> SEED_DATA : gates pass
    BUILD --> BUILD : security / revisions / UAT gate failed (retry)
    BUILD --> ERROR : retry budget (max_loops=2) exhausted

    %% HIL interrupt points (in-node interrupt())
    note right of DISCOVER : interrupt() x2<br/>project_setup + interview
    note right of ARCH_REVIEW : interrupt() x1<br/>human approve/reject

    classDef hil fill:#FFD700,stroke:#B8860B,stroke-width:2px,color:#000
    classDef gate fill:#87CEEB,stroke:#4682B4,stroke-width:2px,color:#000
    classDef normal fill:#F0F0F0,stroke:#999,stroke-width:1px,color:#000
    class DISCOVER,ARCH_REVIEW hil
    class DEFINE,PLAN,BUILD,SHIP,VERIFY gate
    class SEED_DATA,REFLECT normal
```

#### BUILD Phase: OpenHands Agent Delegation

The BUILD node delegates to the OpenHands agent-server via the Gateway API (OpenAI-compatible). Falls back to inline build logic if the agent-server is unreachable.

```mermaid
graph LR
    START([START]) --> OH_CHECK["OpenHands health<br/>check"]

    OH_CHECK -->|healthy| CREATE_CONV["Create conversation<br/>POST /api/conversations"]
    OH_CHECK -->|unhealthy| INLINE["Local BUILD subgraph<br/>build_subgraph_legacy.py"]

    CREATE_CONV --> POLL["Poll conversation<br/>GET /api/conversations/{id}"]
    POLL -->|finished| PARSE["Parse build_report.json<br/>manifest (Decision 1)"]
    POLL -->|timeout| INLINE

    PARSE --> WRITE_FILES["Write files to disk"]
    WRITE_FILES --> GATE["Quality gates<br/>Security + UAT + Review"]
    GATE -->|pass| END([END])
    GATE -->|fail| START

    INLINE --> INLINE_BUILD["8-node subgraph:<br/>IMPL_PLAN → BACKLOG → IMPLEMENT →<br/>UNIT_TEST → INT_TEST → SEED →<br/>DEPLOY_GATE → UAT → SECURITY_GATE"]
    INLINE_BUILD --> GATE

    classDef agent fill:#90EE90,stroke:#2E8B57,stroke-width:2px,color:#000
    classDef fallback fill:#FF9800,stroke:#E65100,stroke-width:1px,color:#000
    classDef node fill:#2196F3,stroke:#1565C0,stroke-width:1px,color:#fff
    classDef gate fill:#87CEEB,stroke:#4682B4,stroke-width:2px,color:#000
    class OH_CHECK,CREATE_CONV,POLL,PARSE,WRITE_FILES node
    class INLINE,INLINE_BUILD fallback
    class GATE gate
```

| Step | Implementation | Notes |
|------|---------------|-------|
| Health check | `GET /health` | Falls back to inline build on any failure |
| Create conversation | `POST /api/conversations` | OpenHands Gateway API (container :8000, host :43005) |
| Poll | `GET /api/conversations/{id}` | 5s interval, 1h timeout |
| Parse | Regex → file blocks + test results | Derives `build_status`: pass/partial/fail |
| Write files | Disk I/O to `project_path` | Downstream phases (SEED_DATA, VERIFY) read from disk |
| Quality gates | `route_phase()` in `edges.py` | Security findings, UAT pass rate, review revisions |
| Inline fallback | Direct implementation in `openhands_build.py` | Full per-task incremental implementation pipeline |

**Outer graph routing** (from `edges.py`): All conditional routing via `route_phase()` — no unconditional edges from BUILD, SHIP, or REFLECT. BUILD self-loops if `security_findings > 0`, `review_revisions > max`, or `uat_pass_rate < min`. After the retry budget (`BUILD_MAX_RETRIES = 2`) is exhausted, the BUILD node sets `next_phase = None` and routes to the `ERROR` terminal — it does **not** skip to `REFLECT`.

Each cycle runs through these phases with quality gates, HIL (Human-in-the-Loop) review gates, and self-improvement via ChromaDB pattern storage. CLI and Web UI share the same `WorkflowRunner` — identical node execution, different UX layers.

---

## Why LEF?

Standalone coding agents (Codex, OpenHands, Claude) generate code quickly — and stop explaining. Loop Engineering Factory (LEF) keeps the agent (it delegates BUILD to OpenHands) and wraps it in a **LangGraph state machine** that makes the process **visible** and **controllable**.

| | Standalone agent | LEF |
|---|---|---|
| **Visibility** | Streaming chat text; outcome appears at the end | Every phase emits typed artifacts and audit records (`AuditLog`), streamed live to the Web UI dashboard |
| **Control** | One-shot or ad-hoc steering; no structured pause points | Deterministic HIL `interrupt()` gates: a human can **review**, **comment** (reject with feedback, loops back to PLAN), **pause**, or **skip/abort** |
| **State** | Ephemeral — the agent's context dies with the session | `AsyncSqliteSaver` checkpoints each phase; a run can be resumed from a gate |
| **Verification** | Agent asserts it did the work | Deterministic VERIFY gate (Decision 2): machine-checkable acceptance tests, never a "trust me" |
| **Improvement** | None across runs | REFLECT stores patterns in ChromaDB; next cycles start smarter |

LEF is not a rival to OpenHands — it is a governed, observable, pausable workflow around it.

---

## Architecture

### Container Architecture

```mermaid
graph LR
    subgraph User["User Layer"]
        U[("User")]
    end

    subgraph LoopFactory["Loop Factory"]
        subgraph Entry["Entry Points"]
            CLI["CLI<br/>(main.py)"]
            WebUI["Web UI<br/>(FastAPI :48011)"]
            Nginx["nginx<br/>(:4080)"]
        end

        subgraph Engine["LangGraph Engine"]
            Graph["StateGraph<br/>9 Phases"]
            Nodes["Phase Nodes<br/>g/nodes/*.py"]
            Bridge["HIL Bridge<br/>Command(resume)"]
            BuildProxy["BUILD proxy<br/>openhands_build.py"]
            Router["Router<br/>edges.py route_phase()"]
        end

        subgraph Tools["Tool Layer"]
            LLM["LLM Tool<br/>(tools/llm.py)"]
            Skills["Skill Loader<br/>(34 SKILL.md)"]
            ChromaC["ChromaDB Client<br/>(feedback/)"]
        end
    end

    subgraph External["External Services"]
        LLM_Srv["LLM Server<br/>(SGLang :8080)"]
        Docker["Docker Engine"]
        Chroma["ChromaDB :8000<br/>(internal)"]
        OpenHands["OpenHands<br/>(:8000 in container;<br/>host :43005)"]
        Canvas["OpenHands Agent Canvas<br/>(:8000 in container;<br/>host :43006)<br/>(optional)"]
    end

    U -->|browser| WebUI
    U -->|terminal| CLI
    CLI -->|stream| Graph
    WebUI -->|SSE| Bridge
    Bridge --> Graph
    Graph --> Nodes
    Graph --> Router
    Router --> Nodes
    Nodes --> LLM
    LLM --> Skills
    LLM --> ChromaC
    LLM -->|"POST /v1/chat/completions"| LLM_Srv
    Graph -->|"build & deploy"| Docker
    ChromaC <--> Chroma
    WebUI --> Nginx

    %% BUILD: OpenHands agent delegation with inline fallback
    Nodes -->|"BUILD"| BuildProxy
    BuildProxy -->|"agent mode"| OpenHands
    BuildProxy -->|"inline fallback"| Docker

    classDef default fill:#F0F0F0,stroke:#999,stroke-width:1px,color:#000
    classDef hil fill:#FFD700,stroke:#B8860B,stroke-width:2px,color:#000
    classDef agent fill:#90EE90,stroke:#2E8B57,stroke-width:2px,color:#000
    classDef router fill:#87CEEB,stroke:#4682B4,stroke-width:2px,color:#000
    classDef optional stroke-dasharray: 5 5,stroke:#E65100,stroke-width:2px,color:#E65100
    class BuildProxy agent
    class OpenHands external
    class Canvas optional
    class Router router
```

### Deployment Architecture

```mermaid
graph TB
    U[("User")]

    subgraph Host["Host Machine"]
        LLM_C[("LLM Server<br/>SGLang :8080")]

        subgraph DockerStack["Docker Compose Stack"]
            LC[("Loop Container<br/>:4080 / :48011 / :48081")]
            CC[("ChromaDB<br/>:8000 internal")]
            OC[("OTel Collector<br/>:4318")]
            PH[("Phoenix<br/>:46006")]
            OH[("OpenHands<br/>:8000 in container<br/>(host :43005)")]
            CV[("Agent Canvas<br/>:8000 in container<br/>(host :43006)<br/>(optional)")]
            PT[("Promtail")]
        end
    end

    U -->|"HTTP :4080 / :48011"| LC
    LC -->|"gRPC :8000"| CC
    LC -->|"OTLP :4318"| OC
    LC -->|"HTTP :8080"| LLM_C
    LC -->|"Gateway"| OH
    LC -.-|"Gateway<br/>(optional)"| CV
    CV -.-|"HTTP :8080"| LLM_C
    OH -->|"HTTP :8080"| LLM_C
    OC -->|"HTTP :46006"| PH
    PT -->|"logs → Loki :3100<br/>(host Grafana stack)"| PH

    classDef optional stroke-dasharray: 5 5,stroke:#E65100,stroke-width:2px,color:#E65100
    class CV optional

```

### Component Overview

| Component | Responsibility | Config Key |
|-----------|---------------|------------|
| `main.py` | CLI entry — interactive in a TTY, headless with `--auto-approve`; flags: `--project`, `--spec`, `--context`, `--auto-approve`, `--interactive`, `--improve` | `workflow.auto_approve` |
| `graph/executor.py` `WorkflowRunner._hil_cli` | CLI HIL handler: non-TTY fail-safe falls back to auto-approve defaults; `force_interactive` (`--interactive`) bypasses the TTY check | N/A |
| `frontend/backend/app.py` | FastAPI backend — workflow API :48011 | `services.loop_api.*` |
| `frontend/backend/workflow_bridge.py` | SSE event bridge + HIL interrupt handling | `services.product.*` |
| `graph/main.py` | LangGraph StateGraph definition | `workflow.hil_mode` |
| `graph/edges.py` | Conditional routing via `route_phase()` — quality gates, loop limits, forward paths | N/A |
| `graph/nodes/*.py` | Phase node implementations (9 nodes) | `paths.*` |
| `graph/state.py` | WorkflowState (~50 top-level keys) + CycleMetrics (9 fields) — pruned for token efficiency | N/A |
| `graph/executor.py` | WorkflowRunner — orchestrates graph execution with HIL pauses | N/A |
| `tools/llm.py` | LLM call dispatch with retry & context compression | `services.llm.*` |
| `tools/loader.py` | Skill registry discovery & hot-reload | `workflow.skill_registry_path` |
| `feedback/chroma_client.py` | ChromaDB pattern storage/retrieval | `services.chroma.*` |
| `service/otel_instrumentor.py` | OpenTelemetry trace export | `services.otel.*` |
| `service/evaluator.py` | LLM-as-judge evaluator — context-aware phase scoring → Phoenix UI | `services.otel.*`, `services.llm.*` |
| `service/health.py` | Health check server + dependency verification | `services.observability.*` |
| `config/loader.py` | Three-tier config: `ENV > YAML > default` | N/A (meta) |

---

## Skills Per Workflow State

Each workflow phase chains specialized skills from `skills/` (34 registered). Skills are `SKILL.md` files — context templates that the LLM follows to produce specific outputs. A missing skill is silently skipped.

### Phase-Specific Skill Chains

| Phase | Skills Chained | Purpose |
|-------|----------------|---------|
| **DISCOVER** | `fabric-prompts` (requirement generation) → `interview-me` (HIL interrupt) → `coding-principles` (context refinement) | Auto-generates `requirement.md` via Fabric. Structured 9-question interview. Scans existing codebases. |
| **DEFINE** | `spec-driven-development` (spec) → `source-driven-development` + `api-and-interface-design` (parallel) | Generates structured specification. Parallel LLM calls for source analysis and API contract via `asyncio.gather()`. |
| **PLAN** | `planning-and-task-breakdown` → `doubt-driven-development` → `architecture-diagram-generator` (4 diagrams in parallel) | Implementation plan, architectural doubt resolution, and 4 parallel diagram generations. |
| **ARCH_REVIEW** | _(human gate — no skills called)_ | User reviews spec, plan, and Mermaid diagrams. Approve → BUILD, Reject → PLAN. |
| **BUILD** | `incremental-implementation` → `test-driven-development` (per task) → **deploy_gate** (health check) → OpenHands Agent UAT (`agent` mode default) → `security-and-hardening` → `requesting-code-review` → **SECURITY_GATE** | Per-task code gen with TDD (legacy subgraph). Docker build + health check. BUILD phase: OpenHands agent delegation via Gateway API. SECURITY_GATE: aggregate STRIDE security audit + code quality review. |
| **SEED_DATA** | `ai-workflow-data-seeding` | Test data generation. Model-driven when `arckit_data_model` is set (writes `seed_data_model`, deterministic, no LLM); otherwise a pass-through placeholder (`skipped_placeholder`). Forwards to VERIFY. |
| **VERIFY** | `pre-commit-review` (multi-axis code quality) + machine-checkable acceptance tests | Conditional gate (Decision 2 + W5): writes `verify_status` from `test_errors` / critical LLM findings / parsed acceptance tests. pass → SHIP; fail → BUILD (retry) or ERROR (budget exhausted / terminal gate error). LLM review text stays advisory. |
| **SHIP** | `observability-and-instrumentation` → `shipping-and-launch` → `production-deployment` → `git-workflow` | Deployment packaging: observability setup, launch checklist, cloud platform configuration (AWS/Azure/GCP), version tagging. |
| **REFLECT** | Self-improvement via ChromaDB pattern storage | Aggregates cycle metrics, queries historical patterns, generates config/guardrail diff proposals for next cycle. |

### Local Skills Registry (34 skills)

```
skills/
├── ai-workflow-data-seeding/SKILL.md             # SEED_DATA phase
├── api-and-interface-design/SKILL.md              # DEFINE phase
├── architecture-diagram-generator/SKILL.md        # PLAN phase
├── browser-testing-with-devtools/SKILL.md         # Standalone
├── ci-cd-and-automation/SKILL.md                  # Standalone
├── code-simplification/SKILL.md                   # Standalone (future VERIFY)
├── coding-principles/SKILL.md                     # DISCOVER phase (context refinement)
├── context-engineering/SKILL.md                   # Standalone
├── debugging-and-error-recovery/SKILL.md          # Standalone
├── deprecation-and-migration/SKILL.md             # Standalone
├── docker-compose-deployment/SKILL.md             # Standalone (local dev reference)
├── documentation-and-adrs/SKILL.md                # Standalone
├── doubt-driven-development/SKILL.md              # PLAN phase
├── fabric-prompts/SKILL.md                        # DISCOVER phase (prompt optimization)
├── frontend-ui-engineering/SKILL.md               # Standalone
├── git-workflow/SKILL.md                          # SHIP + REFLECT phases
├── git-workflow-and-versioning/SKILL.md           # Standalone
├── idea-refine/SKILL.md                           # DISCOVER phase
├── incremental-implementation/SKILL.md            # BUILD phase
├── interview-me/SKILL.md                          # DISCOVER phase (HIL)
├── observability-and-instrumentation/SKILL.md     # SHIP phase
├── performance-optimization/SKILL.md              # Standalone (future VERIFY)
├── planning-and-task-breakdown/SKILL.md           # PLAN phase
├── pre-commit-review/SKILL.md                     # VERIFY phase (multi-axis quality gate)
├── production-deployment/SKILL.md                 # SHIP phase
├── security-and-hardening/SKILL.md                # BUILD phase (SECURITY_GATE: STRIDE + quality)
├── shipping-and-launch/SKILL.md                   # SHIP phase
├── source-driven-development/SKILL.md             # DEFINE phase (parallel)
├── spec-driven-development/SKILL.md               # DEFINE phase (parallel)
├── systematic-debugging/SKILL.md                  # Standalone (future VERIFY)
├── test-driven-development/SKILL.md               # BUILD phase
├── uat-workflow/SKILL.md                          # BUILD phase (fallback)
├── using-agent-skills/SKILL.md                    # Standalone
└── writing-plans/SKILL.md                         # DEFINE + PLAN phases
```

**Total per cycle**: ~25–40 LLM calls (parallel calls in DEFINE and PLAN phases). BUILD loops (up to 2 retries) can increase this.

---

## How to Run It Locally

### Prerequisites

- **Docker** + **Docker Compose** (v2.20+)
- **LLM endpoint** (OpenAI-compatible, e.g., SGLang Qwen3.8-27B on `:8080`)

### Configuration

All external parameters are centralized in `config/config.yaml`. Override via environment variables or direct YAML edits:

```bash
# Quick override — no code changes needed
export LLM_BASE_URL="http://pop-os:8080/v1"
export LLM_MODEL="Qwen3.8-27B"
export LOG_LEVEL="info"
```

Or edit `config/config.yaml` directly:

```yaml
services:
  llm:
    base_url: http://pop-os:8080/v1
    model: Qwen3.8-27B
    temperature: 0.1
    max_tokens: 65535

observability:
  log_level: info
  port: 8081
```

### Option A: CLI (main.py)

The CLI (`main.py`) runs the same `WorkflowRunner` as the Web UI — identical node execution, a terminal UX layer instead of SSE. It supports interactive **and** headless modes:

```bash
# In a terminal — DISCOVER prompts at its two HIL gates
# (project setup + interview) plus the ARCH_REVIEW approval gate
python main.py --project my-proj

# Provide the spec/idea and/or an existing codebase up front
python main.py --project my-proj --spec "one-line idea" --context /path/to/code

# Headless / CI — skip every HIL gate; DISCOVER generates default
# interview notes from the spec, ARCH_REVIEW auto-approves
# (unless a pending ACHG change blocks it)
python main.py --project my-proj --spec "one-line idea" --auto-approve

# Improve a previously deployed product — reads storage/live.json
# and skips the interview
python main.py --project my-proj --improve

# Force interactive prompts even when stdin is not a TTY
# (IDE terminals, piped shells, CI sandboxes)
python main.py --project my-proj --interactive
```

**Non-TTY fail-safe:** when a HIL prompt is requested but `stdin` is not a TTY
(piped shell, CI runner), the CLI prints a visible warning and falls back to
auto-approve-style generated defaults instead of blocking on `input()` —
headless runs never hang. Use `--interactive` to override the fail-safe when
the terminal does support prompts despite `isatty()` reporting false.

Running it inside the container (rather than on the host) reuses the Docker
setup:

```bash
# Build and start the stack (the loop container also serves the
# Web UI + API; the CLI runs in the foreground of docker run)
docker compose up -d --build loop

# Run the CLI headless inside the container
docker run --rm loop_factory-loop python main.py --project my-proj --auto-approve

# Or exec into the running container
docker compose exec loop python main.py --project my-proj

# Monitor logs / health
docker compose logs -f loop
curl http://localhost:48081/health
```

### Option B: Web UI (Human-in-the-Loop)

Interactive mode with SSE event streaming, quality gates dashboard, and diagram rendering.

```bash
# Start the stack
docker compose up -d --build loop

# Open the UI
# Frontend: http://localhost:4080 (nginx :4080)
# API: http://localhost:48011
# Health: http://localhost:48081
```

### Docker Stack Services

| Service | Port | Purpose |
|---------|------|---------|
| `loop` | :4080 | nginx — static frontend (Web UI) |
| `loop` | :48011 | FastAPI backend — workflow API |
| `loop` | :48081 | Health check server |
| `chromadb` | :8000 (internal) | Pattern storage |
| `otel-collector` | :4318 | OpenTelemetry trace collection |
| `phoenix` | :46006 | Trace visualization + LLM evaluation UI (Arize Phoenix) |
| `promtail` | _(internal)_ | Log aggregation |
| `openhands` | :43005 (host) → :8000 (container) | OpenHands Agent Server — BUILD delegation |
| `canvas` | :43006 (host) → :8000 (container) | OpenHands Agent Canvas — all-in-one agent dashboard UI (optional) |

> **Note**: Prometheus and Grafana run as a separate Grafana stack on the host (`~/.hermes/grafana-stack/`), not in this Docker Compose file.

### Stopping & Restarting

```bash
# Stop everything
docker compose down

# Rebuild without cache (after code changes)
docker compose build --no-cache loop
docker compose up -d loop

# Full restart (preserves volumes)
docker compose stop
docker compose rm -f
docker compose up -d --build
```

> ⚠️ **Token Usage**: A full cycle makes ~25–40 LLM calls (with parallel calls in DEFINE and PLAN). Monitor your provider's usage dashboard during long runs.

---

## Key Components

- **Entry Points**: CLI (`main.py`) — interactive in a TTY, headless with `--auto-approve`, `--interactive` forces prompts on non-TTY — or Web UI (FastAPI `:48011`) for the dashboard-driven HIL workflow
- **LangGraph Engine**: `StateGraph` with 9 phase nodes, conditional routing via `route_phase()` in `edges.py`, in-node `interrupt()` for HIL pauses
- **State Management**: `WorkflowState` (~50 top-level keys) + `CycleMetrics` (9 fields) — pruned for token efficiency. All keys initialized in `graph/executor.py`
- **Skills System**: 34 `SKILL.md` files loaded by `tools/loader.py`, invoked via `tools/llm.py` with context optimization
- **HIL Bridge**: SSE event streaming between LangGraph executor and frontend; uses in-node `interrupt()` calls for DISCOVER double-pause and ARCH_REVIEW approval
- **Feedback Loop**: ChromaDB stores historical patterns across cycles; REFLECT phase queries and generates config diff proposals
- **Evaluation**: `service/evaluator.py` runs LLM-as-judge on DISCOVER, PLAN, and REVIEW outputs; results stream to Phoenix UI via OTel spans. Context-aware — the evaluator extracts project domain from the spec before scoring. Graceful degradation: eval failures never block the workflow.
- **Deployment**: Single Docker Compose stack (`loop` container = orchestrator + frontend + nginx)

---

## Deployment Guidance

### 1. Start with the CLI

For a first run, **use the CLI entry point (`main.py`, e.g. `python main.py --project my-proj --auto-approve` for headless, or bare `python main.py --project my-proj` in a terminal) before the Web UI**. The CLI exercises the core LangGraph node chain directly; the Web UI additionally runs the SSE event bridge and HIL-interrupt handling, which have known bugs being fixed in the webhook bridging between the bridge and the LangGraph nodes. Running the CLI first isolates engine issues from bridge issues and avoids chasing UI-layer regressions.

### 2. External LLM Endpoints

LEF talks to any **OpenAI-compatible** endpoint via `LLM_BASE_URL` / `LLM_MODEL` — the default SGLang local server is not a requirement. External providers work out of the box:

```bash
# OpenAI
export LLM_BASE_URL="https://api.openai.com/v1"
export LLM_MODEL="gpt-5"
export LLM_API_KEY="sk-..."

# Anthropic (via an OpenAI-compatible proxy such as LiteLLM)
export LLM_BASE_URL="http://localhost:4000/v1"
export LLM_MODEL="claude-sonnet-4-5"
```

> Note: Claude and other non-OpenAI providers are OpenAI-compatible only through a proxy layer (e.g., LiteLLM, OpenRouter). Native provider SDKs are not supported.

### 3. Observability

The **built-in observability stack** (OTel Collector → Arize Phoenix :46006, Promtail → host Grafana stack, as shown in the Deployment Architecture diagram) is the recommended default — no external accounts required. If you prefer a cloud provider (e.g., Datadog, Grafana Cloud, Honeycomb, SigNoz), you can point the OTel exporter and log pipeline at your cloud endpoints and omit the built-in containers.

### 4. RAM Requirements

Before deploying, verify that the host has enough RAM for **all** built-in containers simultaneously:

| Container | CPU limit | Memory limit |
|---|---|---|
| `loop` (orchestrator + nginx + FastAPI) | 2 | 3G |
| `openhands` (headless agent server, Gateway API) | 4 | 4G |
| `canvas` (OpenHands Agent Canvas UI — optional) | 4 | 4G |
| `chromadb` | _(no limit)_ | 512M |
| `otel-collector` | _(no limit)_ | 256M |
| `phoenix` | _(no limit)_ | 1G |
| `promtail` | _(no limit)_ | 128M |

**Stack total: ~13G** of container memory limits (more if `canvas` runs alongside `openhands` — they are independent agent servers), **plus the LLM server**: a local SGLang inference of a 27B model needs substantial additional RAM/VRAM. Verify the actual figures with `docker compose config` before deployment and size the host accordingly; a memory-constrained host will OOM-kill containers mid-run.

---

## Configuration

Three-tier priority: **Environment Variables** > **`config/config.yaml`** > **Built-in Defaults**.

All external parameters are centralized — zero hardcoded URLs, ports, or paths in production code.

```yaml
paths:
  project_name: test-proj-123
  workspace_dir: ./output
  skills_dir: skills
  storage_dir: ./storage
  guardrails_path: ./config/guardrails.yaml

services:
  llm:
    base_url: http://pop-os:8080/v1
    model: Qwen3.8-27B
  chroma:
    url: http://chromadb:8000
  loop_api:
    url: http://localhost:48011
  product:
    url: http://localhost:8010

workflow:
  hil_mode: auto
  max_retries: 2
  auto_approve: false

superApp:
  mode: agent
  openhands_url: http://openhands-server:8000
  openhands_port: 8000
  agent_conversations: 3
  agent_timeout_seconds: 3600

openhands:
  url: http://openhands-server:8000
  secret_key: ${OH_SECRET_KEY}
  workspace_path: /opt/workspace_base/output
  timeout: 3600
```

---

## Dependencies

```
langgraph, langchain-core, langgraph-checkpoint, langgraph-checkpoint-sqlite, aiosqlite (workflow engine + AsyncSqliteSaver)
pydantic, pyyaml, httpx (core utilities)
chromadb (pattern storage)
opentelemetry-api, opentelemetry-sdk, arize-phoenix (observability + evaluation)
uvicorn, fastapi (web UI)
```

Install: baked into Docker image via `docker compose up -d --build`.

---

## Evaluation

At phase-completion, `service/evaluator.py` runs LLM-as-judge on phase outputs. Each evaluation is context-aware — the LLM first extracts the project's domain from the spec, then scores against criteria tailored to that context. Results stream to the Phoenix UI at `localhost:46006` via OTel span attributes.

### Evaluators

| Evaluator | Phase | Dimensions |
|---|---|---|
| `spec_quality` | DISCOVER | `domain_fit`, `clarity`, `completeness`, `consistency`, `actionability` |
| `plan_score` | PLAN | `coverage`, `actionability`, `architecture`, `risk`, `domain_fit` |
| `review_score` | ARCH_REVIEW | `thoroughness`, `specificity`, `actionability`, `severity`, `domain_fit` |
| `build_score` | BUILD | `code_quality`, `test_coverage`, `security_posture`, `maintainability` |
| `ship_score` | SHIP | `config_completeness`, `resilience`, `observability`, `security_hardening` |

> All evaluators are non-blocking — eval failures never stop the workflow. `ship_score` exists in `service/evaluator.py` but is called at SHIP completion via `eval_ship()`.

### How It Works

1. Phase completes → `_run_phase_eval()` called in `graph/executor.py`
2. Evaluator sends context + output to LLM (`Qwen3.8-27B`)
3. LLM returns scores (0.0–1.0) with rationale
4. Results attached as OTel span attributes → Phoenix UI at `:46006`

Evaluations are **non-blocking** — if the LLM is unreachable or the eval times out, the workflow continues. Each eval adds ~3s per phase.

---

## Guardrails

Security-sensitive keywords (`auth`, `payment`, `billing`, `credential`, `secret`, `api_key`, `token`, etc.) trigger human approval. See `config/guardrails.yaml` for full thresholds and feedback rules.

Quality thresholds enforced per phase:

| Threshold | Default | Phase |
|---|---|---|
| `min_spec_confidence` | ≥ 0.9 | DEFINE |
| `max_arch_uncertainty` | ≤ 0.8 | PLAN |
| `max_security_findings` | 0 | BUILD |
| `max_review_revisions` | ≤ 2 | BUILD |
| `min_uat_pass_rate` | ≥ 0.95 | BUILD (via quality gates) |
| `max_latency_ms` | ≤ 500 | VERIFY (perf — placeholder) |
| `max_test_flakiness_rate` | ≤ 0.1 | VERIFY (debug — placeholder) |
