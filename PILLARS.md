# Pillars

Pillars are the legs CMEM Build stands on. They set requirements that go beyond style. Reject any change that violates a pillar, including a learning proposal from a run.

CMEM Build is an intent-driven, self-improving build plugin. Its skills, prompts, instructions and reviews steer agents.

## Pillar 1 — Deliberate prompt design

- **Commitment** — Every piece of text in this repository is a deliberate prompt and passes the [prompt audit](skills/prompt-audit/SKILL.md).
- **Why it matters** — An instruction can steer an agent away from the human’s intent, send it in circles, or lead it to report success before the work is done.
- **Rules out** — Merging or adopting unaudited text, including proposed skill revisions, runner and adapter prompts, reviewer instructions, documentation and the README itself.

Record what the audit checked, its findings and any correction with the change.

## Pillar 2 — Claude-Mem runs underneath

- **Commitment** — Claude-Mem runs normally in the background as the engine. It records observations itself, carries context across sessions and supplies the stage skills that run with it. Every stage and subagent, especially Make Plan and Do, starts with Claude-Mem timelines in its context.
- **Why it matters** — Agents start with real history. They can use earlier decisions and observations when planning and carrying out the work.
- **Rules out** — CMEM Build writing or pushing observations to Claude-Mem, implementing its own memory or cross-session handoff, or launching stage subagents without Claude-Mem context.

## Open items

[Issue #19](https://github.com/thedotmack/cmem-build/issues/19) tracks the remaining open items for Pillar 2.

Resolved: the [build skill](skills/cmem-build/SKILL.md) now names Claude-Mem as the required engine running underneath and no longer uses `work_state_write` and `work_state_read` as a tracker. The [runtime guide](docs/RUNTIME.md) now says Claude-Mem is required and already running in the host, and that no other service is added.

1. The runner carries `prior_results` and `steering` between attempts. The boundary between those within-run receipts and Claude-Mem’s cross-session memory needs clarification.
2. Whether a fresh `codex exec` stage subagent starts with Claude-Mem timelines depends on the host’s installation.
