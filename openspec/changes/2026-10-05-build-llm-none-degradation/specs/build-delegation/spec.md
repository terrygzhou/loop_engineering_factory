# build-delegation (delta)

## ADDED Requirements

### Requirement: BUILD subgraph degrades on LLM-`None` without crashing
When `invoke_skill` returns `None` for any LLM call in the local BUILD
subgraph (implementation, test generation, seed, security review, code
review), the owning node SHALL coerce the result to `""` (the Decision-3
"None → coerce" pattern) and append an entry to `state["errors"]` plus emit a
warning event, instead of propagating the `None` into a prompt string, a
`.strip()`/`[:n]` slice, or a `"\n".join` accumulation. The subgraph SHALL
complete its current item and route to the next node (or halt on the item's
retry budget) rather than raising `TypeError`/`AttributeError`. This matches
the degradation already required of the active-path nodes
(define/plan/ship/reflect/discover).

#### Scenario: Implementation call times out (N1)
- **WHEN** the "Implement backlog item #N" `invoke_skill` call fails fatal and
  returns `None` (e.g. exceeds the 180 s timeout after retries)
- **THEN** `item_code` is `""`, the test-generation call runs with an empty
  prior-code context, an entry is appended to `state["errors"]`, and the node
  returns normally (advancing or retrying the item) — no `TypeError` is raised
  and the run does not terminate at `phase: BUILD` with `error: TypeError`.

#### Scenario: Seed / review calls are None-unsafe (N2)
- **WHEN** the seed, security-audit, or pre-commit-review `invoke_skill` call
  returns `None`
- **THEN** the result is coerced to `""` before `.strip()` / `[:5000]` /
  `[:max_review_chars]` are applied, and no `AttributeError`/`TypeError`
  escapes the node.

## MODIFIED Requirements

### Requirement: LLM context preparation is None-tolerant
`prepare_context_for_llm` (and the helpers it calls, `estimate_tokens` and
`prune_context`) SHALL treat a `None` context value as the empty string so a
None can never reach a `len`/`re.findall`/`"\n".join` and crash the caller.
This is defense-in-depth behind the per-node coercion above.

#### Scenario: A `None` context value is passed
- **WHEN** a caller passes `None` (or a `None` value inside the `contexts`
  dict) to `prepare_context_for_llm`
- **THEN** the value is treated as `""` (zero tokens, pruned/skipped) and the
  function returns normally without raising `TypeError`.
