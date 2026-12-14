# Bootstrap outline

This is intentionally not a recursive /make-plan exercise.

- Preserve the existing build methodology, extracting collaborative Idea, Intent Spec and technical Research. Keep each stage independently usable.
- Create a small orchestrator that carries the original human intent and authorized endpoint across fresh agents. Run with Claude-Mem as the required engine underneath; do not change its implementation or duplicate its observations and session context. CMEM Build owns and persists the Prompt Intelligence ledger.
- Capture effective prompts and evidence; observe meaningful execution events, send narrowly scoped steering to capable hosts, and independently evaluate intent at checkpoints.
- Learn once from a finished or blocked run; record hypotheses, evidence, exact proposed diffs, and next-run tests. Adopt stage-skill changes explicitly and preserve history.
- Exercise routing, persistence, evidence gates, drift correction, and learning using a deterministic fixture adapter. Provide a real host adapter without embedding API keys or requiring a new inference subscription.

## Intent Spec

- A single build command can carry an agreed idea through its authorized endpoint.
- Idea stays collaborative and lightweight; technical discovery happens separately from planning.
- Human intentions are simple, traceable, versioned bullets, independently evaluated against actual outcomes.
- Each stage is focused and can use a fresh context; independent verification remains intact.
- Prompt Intelligence observes and steers the active workflow, then learns from recorded outcomes without recursively rewriting itself.
- The skill suite is independently maintainable and can be distributed as a Claude-Mem plugin or standalone plugin.

No publication, release of Claude-Mem itself, or change to its infrastructure is part of this bootstrap. The first version is private-by-default.
