# Pillars

Pillars are the legs CMEM Build stands on. They set requirements that go beyond style. Reject any change that violates a pillar, including a learning proposal from a run.

CMEM Build is an intent-driven, self-improving build plugin. Its skills, prompts, instructions and reviews steer agents.

## Pillar 1 — Deliberate prompt design

- **Commitment** — Every piece of text in this repository is a deliberate prompt and passes the [prompt audit](skills/prompt-audit/SKILL.md).
- **Why it matters** — An instruction can steer an agent away from the human’s intent, send it in circles, or lead it to report success before the work is done.
- **Rules out** — Merging or adopting unaudited text, including proposed skill revisions, runner and adapter prompts, reviewer instructions, documentation and the README itself.

Before handing off an assignment, ask whether someone could follow every instruction and still leave the human's request unmet. Check the reverse too. Could an instruction push them past the requested stopping point? Correct the assignment where it defines success.

Record what the audit checked, its findings and any correction with the change.

## Pillar 2 — Claude-Mem runs underneath

- **Commitment** — Claude-Mem runs normally in the background as the engine. It records observations itself, carries session context across sessions and supplies the stage skills that run with it. Every stage and subagent, especially Make Plan and Do, starts with Claude-Mem timelines in its context. CMEM Build doesn't duplicate Claude-Mem's observations or session context. It owns and persists the Prompt Intelligence ledger, which Claude-Mem has no equivalent for: intentions, review verdicts, interventions, learning proposals and skill revisions with their outcomes.
- **Why it matters** — Agents start with real history. They can use earlier decisions and observations when planning and carrying out the work.
- **Rules out** — CMEM Build writing or pushing observations to Claude-Mem, copying Claude-Mem's observations or session context into its own store or handoff, or launching stage subagents without Claude-Mem context.

## Open items

[Issue #19](https://github.com/thedotmack/cmem-build/issues/19) tracked these items for Pillar 2.

Resolved: the [build skill](skills/cmem-build/SKILL.md) now names Claude-Mem as the required engine running underneath and no longer uses `work_state_write` and `work_state_read` as a tracker. The [runtime guide](docs/RUNTIME.md) now says Claude-Mem is required and already running in the host, and that no other service is added.

Resolved: `prior_results`, `steering`, reviews and assessments are the run's Prompt Intelligence ledger, and the [`prompt_intelligence` package](prompt_intelligence/README.md) persists that ledger across runs. None of it copies Claude-Mem's observations or session context.

Resolved: before a run dispatches a stage (`run` and `prepare`), the runner checks that Claude-Mem is running and that its timeline reaches stage agents on the named host. It starts a stage-agent session and a reviewer session the way the host's adapter does (built in for Codex; a launch probe for other hosts), and confirms in Claude-Mem's database that each received the Claude-Mem timeline and that Claude-Mem recorded the session and its tool events. A host whose launches it cannot verify (Claude Code, for now) stops before dispatch. If the check fails, the runner stops with the fix and starts no stage. See [Claude-Mem readiness](docs/RUNTIME.md#claude-mem-readiness).

No open items remain for Pillar 2.
