# Design Agent Capability Contract

Status: implementation in progress — DA-001/DA-002/DA-004 landed (through
`12744b5`, 2026-08-11). Next: DA-008, then DA-005.

## Capability

For a single project, a designer can describe a web page, application screen, or
interactive prototype in natural language (optionally with reference images).
The Design Agent reads the current canvas and design brief, proposes a plan for
structural work, waits for approval when required, applies atomic changes, checks
real browser layout and screenshots, fixes the result across the requested
breakpoints, and leaves a reviewable turn that can be accepted, retried, or
rolled back.

The user-visible promise is: **every completed turn is inspectable, reversible,
and backed by fresh visual evidence**.

## Fixed Constraints

- The canvas tree, protocol schema, Agent tools, and browser renderer remain one
  contract. No second write path is introduced.
- Structural or destructive work must pass a server-enforced Plan approval gate.
  A prompt instruction alone is not a gate.
- All writes from one Agent turn are one logical transaction. A timeout, model
  error, cancellation, client disconnect, or failed completion gate cannot leave
  an unlabelled partial turn.
- `canvas.audit`, fresh `canvas.getLayout` evidence, and a final screenshot are
  completion evidence for visual turns. Missing or stale evidence is not success.
- A turn is scoped to one project and one active page. Page selection must never
  silently change the tree being rendered or edited.
- Conversation context is durable by project/session and can be resumed after a
  browser refresh. The current canvas remains the source of truth for visual
  state; chat history stores intent, decisions, and tool outcomes.
- Model-provided references and assets are bounded, validated, and attributable.
- This capability is local-first in this phase. Publishing, custom domains,
  Analytics, localization, team collaboration, and external deployment are
  explicit non-goals.

## Actors And Surfaces

| Actor | Surface | Responsibility |
| --- | --- | --- |
| Designer | Agent panel | Prompt, reference images, answers, plan approval, turn review |
| Designer | Canvas | Selection, visual inspection, direct edits, breakpoint review |
| Agent | `/ws/agent` | Stream text/thinking/activity, request input, execute tools |
| Canvas client | `/ws/canvas` | Snapshot/delta sync, layout reports, screenshot responses |
| Turn coordinator | Server | Session, lock, plan gate, transaction, completion gate |
| Design evaluator | Server + browser | Audit, measured layout, screenshots, evidence record |

## Turn State Machine

```text
idle
  -> preparing -> awaiting_plan -> executing -> verifying
  -> review_ready -> accepted

awaiting_plan -> cancelled | rejected
executing -> cancelled | failed
verifying -> failed | review_ready
failed -> rolled_back | recoverable_error
```

Invariants:

1. At most one mutating turn runs per project.
2. `awaiting_plan` cannot execute a write tool.
3. Every state transition emits a resumable event with `sessionId` and `turnId`.
4. `review_ready` contains the baseline version, final version, changed node
   IDs, audit result, layout evidence, and screenshot metadata.
5. `agent.done` is emitted only after `review_ready` is stored.

## Agent Tool Contract

### Required reads before a visual write

- `design.brief.get`
- injected bounded canvas outline and selected/recent node detail
- `canvas.styles` when the project already has a visual system
- `canvas.getLayout` after the first render and after each changed breakpoint

### Required verification for a completed visual turn

- `canvas.audit` with `status=complete` and no errors
- fresh layout report for the active breakpoint
- `canvas.screenshot` for the full page, plus risky sections when needed
- persisted evidence attached to the turn review

### Approval policy

Plan is mandatory for any turn that creates/deletes pages, changes more than one
section, deletes nodes, changes global tokens, changes responsive structure, or
creates/rewrites interactions. Cosmetic edits to an explicitly selected node may
skip Plan but still enter the same verification and review lifecycle.

## Data And Interface Implications

- Add durable `AgentSession`, `AgentTurn`, `TurnEvent`, and `TurnEvidence`
  records. Store only bounded prompt content, tool arguments/results, hashes,
  node IDs, and image metadata; never persist raw provider secrets.
- Add a project-scoped turn lock and optimistic `baseVersion` checks for writes.
- Add explicit `plan.accept`, `plan.reject`, `turn.cancel`, `turn.review`, and
  `turn.rollback` messages to the Agent WebSocket protocol.
- Keep existing `canvas.apply_ops` atomic behavior and make the turn coordinator
  the only path allowed to commit Agent writes.
- Add a completion-gate result to `agent.done`: `turnId`, `status`, `version`,
  `changedNodeIds`, `evidence`, and `reviewRequired`.

## Execution Backlog

Each item carries a status line. `Landed` means the acceptance test exists and
passes in `tests/`; `Open` means no implementation yet.

### DA-001: Turn coordinator and enforced Plan gate — Landed (`8175790`, `46f532b`)

- Add project turn lock, monotonic `turnId`, explicit state transitions, and
  server-side plan approval routing between the Agent and Canvas clients.
- Reject writes while a required Plan is pending.
- Acceptance: a second mutating turn receives a structured busy response; a
  rejected plan produces no committed tree change; a plan cannot be bypassed by
  using a separate Agent WebSocket.
- Shipped: `TurnCoordinator` (`server/main.py`) owns the project lock and the
  monotonic `turnId`; `_transition_turn` emits `turn.state`; plan approval waits
  on the paused Agent socket (`_receive_plan_decision`, inbound
  `{type:"plan",decision:"accept"|"reject"}`) instead of the canvas registry;
  `_enforce_agent_write_gate` raises `CommandError(-32020)` for structural writes
  without an approved plan, with `_COSMETIC_UPDATE_PREFIXES` as the documented
  exemption.

### DA-002: Atomic turn journal and recovery — Landed in-process (`8175790`, `46f532b`)

- Journal baseline, every committed operation, version, error, cancellation,
  and rollback result.
- Roll back on timeout, provider failure, cancellation, and disconnect; broadcast
  a fresh snapshot after rollback.
- Acceptance: injected failure after a write restores the exact baseline and the
  canvas converges to the rollback version.
- Shipped: `TurnCoordinator.begin/record_operation/record_evidence/record_rollback`
  with `_bounded_journal_value` capping retained payloads; a failed turn restores
  the baseline tree and broadcasts a fresh snapshot at the rollback version.
- Remaining: the journal lives in memory (`coordinator.journal` /
  `last_journal`). Crash recovery across a process restart is deferred to DA-003,
  which introduces the durable records this journal should be written into.

### DA-003: Durable sessions and resumable conversation — Open

- Persist bounded user/assistant messages, decisions, tool summaries, and active
  turn state. Restore the session after refresh.
- Keep model context bounded with summaries and current canvas context.
- Acceptance: a follow-up prompt can refer to a prior decision; refresh during a
  review restores the review card without replaying writes.
- Today: `/ws/agent` accepts only `{type:"prompt"}` and `{type:"plan"}`, and chat
  history lives in `AgentPanel` React state. A refresh loses the conversation and
  any pending review card.

### DA-004: Completion gate and visual evidence — Landed (`5d725a6`)

- Track required reads, layout freshness per breakpoint, audit status, screenshot
  metadata, and changed nodes.
- Convert stale/missing evidence into `review_required` or a structured retry,
  never a successful `agent.done`.
- Acceptance: a fake model that only writes nodes cannot complete a visual turn;
  a model with fresh evidence can.
- Shipped: `_completion_gate` measures every piece of evidence at `store.version`
  — a clean `canvas.audit` plus a non-stale `canvas.getLayout` and a
  current-version `canvas.screenshot`. Read-only turns pass untouched.
  `_GATE_RETRY_LIMIT = 2` injects structured Chinese retry prompts; after that the
  turn finishes with `reviewRequired: true` and keeps its changes rather than
  rolling back, and `AgentPanel` surfaces the failure list.
- Known hole: browser evidence is only required when `browser_attached =
  bool(_canvas_sockets)`. A headless run (MCP, CI, a closed tab) therefore
  completes on the deterministic audit alone, with no pixels ever inspected. That
  is DA-008.

### DA-005: Review, retry, cancel, and rollback UX — Open

- Add visible Stop, Retry, Accept changes, Revert turn, and evidence summary
  controls. Preserve conversation and turn status on reconnect.
- Acceptance: every terminal state is actionable and no busy state survives a
  disconnect or cancellation.
- Today: the server already emits `review_ready` with the full review payload,
  but nothing consumes it — the panel has no Stop/Retry/Revert affordance and the
  protocol has no inbound `turn.cancel` / `turn.review` / `turn.rollback`. A
  designer who dislikes a landed turn has to undo by hand.

### DA-006: Active page and design-agent context correctness — Open

- Introduce explicit page identity in the agent context and render only the
  active page. Keep layer selection scoped to that page.
- Acceptance: switching pages never edits or screenshots a different page, and
  a new session starts with a valid active page.
- Today: `page.list/create/rename/remove` treat root's top-level children as
  pages, but there is no active-page concept anywhere in the turn context, so the
  agent sees and screenshots every page at once.

### DA-007: Scenario evaluation harness — Open

- Add deterministic fake-provider scenarios for landing page, dashboard, mobile
  screen, multi-page prototype, reference-image redesign, and failed turns.
- Assert tool ordering, approval enforcement, visual evidence, responsive
  coverage, rollback, and user-visible terminal events.

### DA-008: Server-side headless visual evidence — Open (next)

The gap DA-004 left open: when no canvas client is attached, the completion gate
demands no pixels, so the "backed by fresh visual evidence" promise silently
degrades to "passed a deterministic audit".

- Render the active page server-side for evidence when `browser_attached` is
  false, reusing the existing export SSR path rather than adding a second
  renderer. The headless browser is driven over CDP (`Page.navigate` →
  `Page.captureScreenshot`), the same technique `docs/` verification uses.
- Report the geometry from that render as `canvas.getLayout`-shaped evidence so
  one gate code path covers both modes; tag evidence with its `source`
  (`browser` | `headless`) and keep `browserAttached` in the review payload.
- Degrade honestly: if no headless browser is available, the turn finishes with
  `reviewRequired: true` and an explicit "no visual evidence obtainable" failure
  instead of a clean pass.
- Acceptance: a mutating turn driven entirely over MCP with zero canvas sockets
  either produces a screenshot at the final version or reports
  `reviewRequired: true`; it can never report a clean visual completion with no
  pixels.

### DA-009: Minimal design token layer — Open (deferred by the designer)

Deliberately not selected during the 2026-08-11 quality pass; recorded so the
next session does not rediscover it as a gap. A small palette/spacing/type token
set that `design.applyTokens` and the audit both read, so "make the CTA match the
brand" stops being a per-node hex edit.

## Quality Rules Landed Alongside The Lifecycle

The 2026-08-11 pass (`5d725a6`) added the first two output-quality gates that the
completion gate enforces, plus the editor chrome work in `12744b5`:

- `cta-collides-with-container` (error, `src/local_framer/quality.py`): a
  button-like node whose solid fill is within 10% of its nearest painted
  ancestor's fill and that has no visible border. Catches the invisible CTA.
- Missing/failed image sources degrade to `MediaPlaceholder`
  (`canvas/src/renderer.tsx`) — a brand-tinted composed surface with the alt
  label — instead of a broken-image box.
- `SYSTEM_PROMPT` constraints (`src/local_framer/tools.py`): one photographic
  register per page; every Image carries `altText` plus a fill; never place a CTA
  fill on a same-color container.

## Non-Goals

- Hosting, deployment, custom domains, analytics, localization, team presence,
  comments, billing, and permissions.
- Arbitrary application code generation and package installation. Those require
  a separate sandboxed code-agent capability after the design-agent lifecycle is
  stable.

## Open Questions

- Should cosmetic selected-node edits also require explicit user acceptance, or
  only structural Agent turns?
- How many screenshots and breakpoints are required for each page type?
- Should a review auto-accept after a timeout in local-only mode, or always wait
  for the designer?
- When a headless turn (DA-008) cannot obtain any visual evidence, is
  `reviewRequired: true` enough, or should the turn roll back instead?

## Handoff

DA-001, DA-002 (in-process), and DA-004 have landed. Recommended next order:

1. **DA-008** — closes the hole DA-004 knowingly left; the "fresh visual
   evidence" promise is currently false for headless runs.
2. **DA-005** — the server already ships the `review_ready` payload; this is
   mostly client work to make terminal states actionable.
3. **DA-003** — durable records, which DA-002's in-memory journal should then be
   persisted into.
4. **DA-006**, then **DA-007** as the regression net over everything above.

Keep each item behind focused unit/integration tests plus one browser-level
acceptance test. Run the backend suite as `.venv/bin/python -m pytest tests -q`
(repo-root `pytest` collection is broken by `scripts/test_agent_conn.py`, which
executes and exits at import). Frontend: `cd canvas && npx tsc --noEmit && npx
vitest run`. For editor-chrome changes, take before/after screenshots over CDP —
`tsc`/`vitest` cannot see a 2000px form wall or a missing-glyph box.
