# EYW-389 — Watchdog review for EYW-388 (test loop factory)

Date: 2026-10-02 (AEST) · Watchdog agent: Chief Engineer (592f5d12) · Run: 790b4568
Stopped fingerprint: `task_watchdog_stop:2e2e0c47b44a79887fc5ea09abaae472b1ffca3e15742f11f0141de5d38d728a`

## Subtree state
| Leaf | Status | Notes |
|---|---|---|
| EYW-388 "test loop factory" | `blocked` (statusVersion 2) | parent of this watchdog issue; assignee QA Engineer (a72740e5) |
| EYW-389 (this issue) | `in_progress` → `in_review` | watchdog review; only non-watchdog descendant |

No other descendants exist (EYW-388 has no other children; EYW-389 has none).

## Verification of the stopped leaf (EYW-388)
1. **No recorded work product.** EYW-388 has zero comments, zero documents, zero pending
   interactions, and no `blockedByIssueIds`/unblock descriptor. The deliverable —
   "Rebuild and deploy locally … using arckit output artefacts from
   `ev_group/arckit/projects/001-gloryev-digital-transformation/`" — has no shipped
   artefact in the loop-factory workspace `output/` (nothing written after 2026-09-16;
   no dir newer than today).
2. **The run that produced the stop was a loop, not a blocker.**
   Run `6740bcab` (QA Engineer, `opencode_local`, 11:18→12:56 UTC, ~98 min,
   ~14.6M input tokens / 31.6K output) ended `stopReason=cancelled`,
   `timeoutFired=false`, `livenessState=failed`
   ("Run ended with cancelled (cancelled)"). It posted nothing to the thread for its
   whole lifetime — the "block" has no first-class reason; it is a terminal state with
   an unexplained cause.
3. **Recovery is exhausted.** Execution-recovery settled the run to `blocked` twice
   (12:56:45, 12:57:00) with `replay: not_authorized, outcome: blocked`
   (recoveryActionIds `f08cedd0…`, `5faa9305…`). `execution.phase=recovery_needed`,
   `permittedActions=[inspect_run]`, "Automatic recovery stopped. Recorded work is
   preserved; actions with unverified outcomes will not be repeated."
4. **Verdict:** the stopped leaf is NOT complete and has no live continuation path.
   It must be restored by a deliberate restart/reassignment decision, which for a
   user-created test-scope task belongs to the issue owner (user
   `3ZksgFC9rW5OURAIaguAKh2Kck6yWgg7`), not the watchdog.

## Bugs / defects recorded (per watchdog instruction "record bugs if any")
- **B1 (ops, medium):** Legacy `opencode_local` runs can sit ~98 min on a test task
  consuming ~14.6M input tokens with zero thread output and no self-reporting stop
  reason, then end `cancelled`. The thread gives no record of *why* it stopped.
  Mitigation: heartbeat/comment cadence rules for long QA runs; stop-reason logging.
- **B2 (platform, observation — no product-bug follow-up created):** After a legacy
  run is cancelled, execution-recovery settles to `blocked` with `replay=not_authorized`
  and leaves only `inspect_run` permitted; no agent-readable route exists to fetch the
  run log/transcript (verified: no `/runs/{id}/*` sub-routes; board-level environment
  routes are board-only). The watchdog had to reconstruct the stop cause from
  activity records. Flagged for board review; not a confirmed product bug, so no
  out-of-tree follow-up was created.
- **B3 (issue hygiene, low):** EYW-388 was blocked without a first-class blocker
  record (`blockedByIssueIds`/unblock descriptor), so the blocked state has no named
  unblock owner or action. Remediated by this review (comments on EYW-388 + EYW-389
  naming owner + decision required).

## Live path restored
- EYW-388: left `blocked` in a valid waiting posture — a structured decision
  (`ask_user_questions`, continuation `wake_assignee_on_accept`) was posted on EYW-389
  asking the owner to choose: (a) restart with a fresh run, (b) cancel as superseded
  test, or (c) reassign. Watchdog will resume on acceptance.
- No nested watchdog created. No out-of-tree mutations made.

## Watchdog run summary
Stopped subtree verified; stopped leaf confirmed incomplete; live continuation path
restored via owner decision; EYW-389 → `in_review` (pending owner answer).

## Update (2026-10-03 07:20 AEST) — owner decision executed
- Owner resolved the decision card with **Restart** (interaction aaba5722, 2026-10-02 23:15 UTC).
- EYW-388 transitioned `blocked` → `in_progress`; fresh QA Engineer run `2a540f4f`
  auto-started and is executing the deliverable. Execution-policy stages
  (EA Lead review → CEO approval) remain in force.
- Anti-stall guard noted for the new run (finding B1): comment cadence every ~30 min
  and a recorded stop reason before run end.
- EYW-389 closed `done`: stopped subtree verified, live path restored and confirmed running.
