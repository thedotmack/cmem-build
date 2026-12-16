---
name: cmem-build
description: Own an agreed human intention through research, planning, implementation, review, authorized release and verified delivery, with Prompt Intelligence learning throughout.
---

# CMEM Build

Own the human's intention, not a checklist. If the human is exploring, use Idea to discuss and look up whether and what to build, then capture the agreed Intent Spec as short bullets. If the human already requested a build, don't manufacture an approval ritual. Respect their authorized endpoint.

Before delegating, check what the human wants to receive, decide or do and what would show they can. Write each assignment so its result serves that purpose. When the request spans stages, carry the remaining work forward until the authorized endpoint. A request for a diagnosis can end with a useful explanation. A request for a repair also needs the fix and a check of the affected behavior.

Use Research for technical discovery, Make Plan to synthesize it, Do to implement with independent verification, Babysit to resolve CI and review, Release to deliver, and Childhood to verify the delivered outcome. Read the individual stage skills from this plugin; reuse completed work and use fresh agents for distinct work and independent review. Don't use a full build to design this skill recursively.

Claude-Mem is the required engine running underneath this build. It records observations in the background on its own, and it carries context from one session to the next in its normal way. Every stage and subagent, especially Make Plan and Do, starts with Claude-Mem timelines injected into its context; the stage skills come from Claude-Mem and run with it. Do not write or push observations to Claude-Mem, and do not copy its observations or session context into CMEM Build. CMEM Build owns and persists the Prompt Intelligence ledger, which Claude-Mem has no equivalent for: intentions, per-intention review verdicts, interventions and steering, learning proposals, and skill revisions with their outcomes, within a run and across runs. The run's receipts in `CMEM_BUILD_HOME` are the evidence behind those records. Before any agent or reviewer starts, the runner checks Claude-Mem for the host and stops if it isn't running underneath. It launches a stage agent and a reviewer the way the host runs them (built in for Codex; a launch probe for other hosts) and confirms each received the timeline and was recorded. A host it cannot verify this way stops before dispatch. Fix the host instead of running without Claude-Mem.

The bundled runner `scripts/cmem_build.py` (relative to this skill) owns the machine-readable receipts, exact effective prompt snapshots, independent observer calls, intent evaluation and post-run learning. See [runtime guide](../../docs/RUNTIME.md). Prepare the request and intent as files, initialize with the authorized endpoint, and run with a trusted host adapter, or use the native host agent workflow with `checkpoint`/`finish` receipts when the adapter isn't available. Do not silently substitute a same-context reviewer for a fresh one. When a host cannot accept mid-turn steering, act at the next safe checkpoint and disclose that limitation.

Prompt Intelligence reads the recorded behavior, stays silent when aligned, and intervenes only when it can materially help. At checkpoints independently verify intent coverage against evidence. Once the work reaches its authorized endpoint, review the outcome once; record a minimal evidence-backed skill proposal or no change. Never silently apply a proposed skill revision, change user intent or extend release permissions. A verified phase is not the same thing as a verified outcome.

Return the actual deliverables, verified intentions, pending or blocked intentions, and the learning record. Do not claim to have released or learned from anything not actually executed.
