<p align="center">
  <img src="https://imgflip.com/s/meme/Yo-Dawg-Heard-You.jpg" alt="Xzibit: Yo dawg" width="420">
</p>

<p align="center"><b>Yo dawg, I heard you like builds, so we put CMEM Build on CMEM Build so you can build while you build.</b></p>

# CMEM Build

Skill instructions for Claude Code, Codex and any other agent that reads `SKILL.md` files. They take one agreed idea all the way to verified delivery:

**Idea → Intent → Research → Make Plan → Do → Babysit → Release → Childhood**

There is no runner, server or adapter. The agent you already use reads the skills and does the work with its own tools and its own subagents. Claude-Mem runs underneath as the memory engine.

Prompt Intelligence runs throughout. It watches for drift from the human's intention, checks each intention against evidence at stage handoffs, and at the end proposes at most one skill revision, which a human decides whether to adopt.

## Install

Claude Code: load the repository as a plugin, then run `/cmem-build:cmem-build` with your objective.

```sh
claude --plugin-dir /absolute/path/to/cmem-build
```

Codex: link the skill folders into your Codex skills folder, then ask Codex to use the `cmem-build` skill.

```sh
for skill in /absolute/path/to/cmem-build/skills/*/; do ln -s "$skill" ~/.agents/skills/; done
```

Other agents: point the agent at `skills/cmem-build/SKILL.md`. Keep the `skills/` folders side by side, because the build skill links to its stage skills by relative path.

Every stage skill also works on its own.

## Skills

| Skill | What it does |
|---|---|
| [cmem-build](skills/cmem-build/SKILL.md) | Carries the intention through the stages to the authorized endpoint |
| [idea](skills/idea/SKILL.md) | Explores whether and what to build, with the human |
| [intent](skills/intent/SKILL.md) | Captures the agreed result as short, checkable bullets |
| [research](skills/research/SKILL.md) | Gathers technical evidence |
| [make-plan](skills/make-plan/SKILL.md) | Turns research into phases |
| [do](skills/do/SKILL.md) | Implements and verifies each phase |
| [babysit](skills/babysit/SKILL.md) | Takes a pull request through review and CI |
| [release](skills/release/SKILL.md) | Delivers through the project's release path |
| [childhood](skills/childhood/SKILL.md) | Verifies what users actually received |
| [prompt-intelligence](skills/prompt-intelligence/SKILL.md) | Watches for drift and learns once from the result |
| [prompt-designer](skills/prompt-designer/SKILL.md) | Writes or minimally revises a prompt |
| [prompt-audit](skills/prompt-audit/SKILL.md) | Audits how instructions will actually behave |

## More

- [Pillars](PILLARS.md)
- [Upstream provenance](docs/PROVENANCE.md)
