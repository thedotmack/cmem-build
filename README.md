<p align="center">
  <img src="https://imgflip.com/s/meme/Yo-Dawg-Heard-You.jpg" alt="Xzibit: Yo dawg" width="420">
</p>

<p align="center"><b>Yo dawg, I heard you like builds, so we put CMEM Build on CMEM Build so you can build while you build.</b></p>

# CMEM Build

One build skill, from idea to verified human intent. A standalone, versioned suite adapted from the Claude-Mem build flow.

**Idea → Intent → Research → Make Plan → Do → Babysit → Release → Childhood**

Prompt Intelligence runs alongside the build: inspect material events in fresh contexts, steer when useful, independently evaluate each intention at handoffs, and record one evidence-backed skill revision proposal after completion. Prompt Designer and Prompt Audit are used within that learning pass, not as recursive mandatory subprocesses.

## Start here

- [Pillars](PILLARS.md)
- [Bootstrap outline and original Intent Spec](docs/BOOTSTRAP.md)
- [Runtime and adapter guide](docs/RUNTIME.md)
- [Upstream provenance](docs/PROVENANCE.md)

Load this checkout as a standalone Claude Code plugin, e.g. `claude --plugin-dir /absolute/path/to/cmem-build`, then invoke `/cmem-build:cmem-build` with your objective. The stage skills can also be used individually. Use Python 3.10+ for the bundled runner. The included Codex adapter uses an existing authenticated CLI; native host subagents can use checkpoint mode. No service, new model subscription, or Claude-Mem schema change is required. Work State is used when available.

## Test

```sh
python3 -m unittest discover -s tests -v
```

The test fixture exercises actual subprocess dispatch, checkpoint steering, evidence-linked scoring, stage transitions, and proposal adoption without paid inference or external writes. It is synthetic, not a production build. See the runtime guide for host-specific limitations.

## Versioning and distribution

`skills/` is the reusable source; `.claude-plugin/plugin.json` is the standalone manifest. The Claude-Mem plugin can vendor a reviewed version of this directory, keeping the `cmem-build` orchestrator and sibling skill files together. Do not ship machine-local run receipts. This bootstrap has not replaced the existing Claude-Mem plugin skills.

Status: initial private bootstrap, not a public production release. Live steering depends on host support; the Codex adapter uses safe-checkpoint correction rather than in-flight interruption. The native Claude Code plugin has not been exercised on an authenticated Claude Code session in this bootstrap.
