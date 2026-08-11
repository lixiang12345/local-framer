# Design Agent Capability Contract

Status: implementation in progress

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

### DA-001: Turn coordinator and enforced Plan gate

- Add project turn lock, monotonic `turnId`, explicit state transitions, and
  server-side plan approval routing between the Agent and Canvas clients.
- Reject writes while a required Plan is pending.
- Acceptance: a second mutating turn receives a structured busy response; a
  rejected plan produces no committed tree change; a plan cannot be bypassed by
  using a separate Agent WebSocket.

### DA-002: Atomic turn journal and recovery

- Journal baseline, every committed operation, version, error, cancellation,
  and rollback result.
- Roll back on timeout, provider failure, cancellation, and disconnect; broadcast
  a fresh snapshot after rollback.
- Acceptance: injected failure after a write restores the exact baseline and the
  canvas converges to the rollback version.

### DA-003: Durable sessions and resumable conversation

- Persist bounded user/assistant messages, decisions, tool summaries, and active
  turn state. Restore the session after refresh.
- Keep model context bounded with summaries and current canvas context.
- Acceptance: a follow-up prompt can refer to a prior decision; refresh during a
  review restores the review card without replaying writes.

### DA-004: Completion gate and visual evidence

- Track required reads, layout freshness per breakpoint, audit status, screenshot
  metadata, and changed nodes.
- Convert stale/missing evidence into `review_required` or a structured retry,
  never a successful `agent.done`.
- Acceptance: a fake model that only writes nodes cannot complete a visual turn;
  a model with fresh evidence can.

### DA-005: Review, retry, cancel, and rollback UX

- Add visible Stop, Retry, Accept changes, Revert turn, and evidence summary
  controls. Preserve conversation and turn status on reconnect.
- Acceptance: every terminal state is actionable and no busy state survives a
  disconnect or cancellation.

### DA-006: Active page and design-agent context correctness

- Introduce explicit page identity in the agent context and render only the
  active page. Keep layer selection scoped to that page.
- Acceptance: switching pages never edits or screenshots a different page, and
  a new session starts with a valid active page.

### DA-007: Scenario evaluation harness

- Add deterministic fake-provider scenarios for landing page, dashboard, mobile
  screen, multi-page prototype, reference-image redesign, and failed turns.
- Assert tool ordering, approval enforcement, visual evidence, responsive
  coverage, rollback, and user-visible terminal events.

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

## Handoff

The contract is implementation-ready for DA-001 through DA-007. Implement in
that order, keeping each item behind focused unit/integration tests and one
browser-level acceptance test.
