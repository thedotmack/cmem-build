<p align="center">
  <img src="https://imgflip.com/s/meme/Yo-Dawg-Heard-You.jpg" alt="Xzibit: Yo dawg" width="420">
</p>

<p align="center"><b>Yo dawg, I heard you like builds, so we put CMEM Build on CMEM Build so you can build while you build.</b></p>

# CMEM Build

One build skill, from idea to verified human intent. A versioned suite adapted from the Claude-Mem build flow, running with Claude-Mem as its required engine.

**Idea → Intent → Research → Make Plan → Do → Babysit → Release → Childhood**

Prompt Intelligence inspects material events in fresh contexts, steers when useful and independently evaluates each intention at handoffs. After completion it proposes a skill revision only when the evidence justifies one. Prompt Designer and Prompt Audit are used within that learning pass, not as recursive mandatory subprocesses.

## Start here

- [Pillars](PILLARS.md)
- [Bootstrap outline and original Intent Spec](docs/BOOTSTRAP.md)
- [Runtime and adapter guide](docs/RUNTIME.md)
- [Upstream provenance](docs/PROVENANCE.md)
- [Prompt Intelligence ledger](prompt_intelligence/README.md)

Load this checkout as a standalone Claude Code plugin, e.g. `claude --plugin-dir /absolute/path/to/cmem-build`, then invoke `/cmem-build:cmem-build` with your objective. The stage skills can also be used individually. Use Python 3.10+ for the bundled runner. The included Codex adapter uses an existing authenticated CLI; native host subagents can use checkpoint mode. Claude-Mem is the required engine and runs in the host. It keeps observations and session context; CMEM Build doesn't duplicate them. CMEM Build owns and persists the Prompt Intelligence ledger of intentions, review verdicts, interventions, learning proposals and skill revisions with their outcomes. It adds no other service, needs no new model subscription, and changes no Claude-Mem schema.

## Test

```sh
python3 -m unittest discover -s tests -v
```

The test fixture exercises actual subprocess dispatch, checkpoint steering, evidence-linked scoring, stage transitions, and proposal adoption without paid inference or external writes. It is synthetic, not a production build. See the runtime guide for host-specific limitations.

## Prompt Intelligence

The ledger, report and reviewer skill now live in the [Prompt Intelligence repository](https://github.com/thedotmack/prompt-intelligence). This plugin bundles a [pinned copy](prompt-intelligence.lock) in `prompt_intelligence/` so the runner works without a separate package install. See the [update instructions](docs/RUNTIME.md#updating-prompt-intelligence).

## Versioning and distribution

`skills/` is the reusable source; `.claude-plugin/plugin.json` is the standalone manifest. The Claude-Mem plugin can vendor a reviewed version of `skills/`, `prompt_intelligence/` and the root `PILLARS.md` side by side, keeping the `cmem-build` orchestrator and sibling skill files together. The runner imports `prompt_intelligence` from beside `skills/` and fails to start without it. Without `PILLARS.md` beside `skills/`, runs take no pillar snapshot and proposals skip the pillar check. Do not ship machine-local run receipts. This bootstrap has not replaced the existing Claude-Mem plugin skills.

This is an early public version. Live steering depends on host support; the Codex adapter uses safe-checkpoint correction rather than in-flight interruption. The native Claude Code plugin has not been exercised on an authenticated Claude Code session in this bootstrap.
