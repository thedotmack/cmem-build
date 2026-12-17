# Pillars

Pillars are the legs CMEM Build stands on. They set requirements that go beyond style. Reject any change that violates a pillar, including a learning proposal from a run.

CMEM Build is a set of intent-driven skill instructions. Any agent that reads skills can follow them, using its own tools and subagents.

## Pillar 1 — Deliberate prompt design

- **Commitment** — Every piece of text in this repository is a deliberate prompt and passes the [prompt audit](skills/prompt-audit/SKILL.md).
- **Why it matters** — An instruction can steer an agent away from the human's intent, send it in circles, or lead it to report success before the work is done.
- **Rules out** — Merging or adopting unaudited text, including proposed skill revisions, documentation and the README itself.

Record what the audit checked, its findings and any correction in the pull request description.

## Pillar 2 — Claude-Mem runs underneath

- **Commitment** — Claude-Mem runs in the background as the memory engine. It records observations and carries context between sessions on its own. Every stage can use the history it provides, especially Make Plan and Do. CMEM Build doesn't duplicate Claude-Mem's observations or session context.
- **Why it matters** — Agents start with real history. They can use earlier decisions and observations when planning and carrying out the work.
- **Rules out** — CMEM Build writing observations into Claude-Mem beyond what Claude-Mem's own instructions ask for, or copying Claude-Mem's observations or session context into its own records.

## Pillar 3 — Host-agnostic instructions

- **Commitment** — CMEM Build is instructions only. The agent running them, whether Claude Code, Codex or another host, does the work with its own tools, permissions, models and subagents.
- **Why it matters** — A skill that launches its own agents or requires its own runtime only works where that runtime works, and an agent ends up serving the runtime instead of the human.
- **Rules out** — Runners, adapters, services or scripts that dispatch agents, and wording written for one host that another host can't follow.
