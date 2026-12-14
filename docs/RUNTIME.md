# Running CMEM Build

## Native skill host

Use `/cmem-build:cmem-build` in Claude Code after loading the plugin; other hosts can load `skills/cmem-build/SKILL.md` and sibling skills. Idea is conversational; the user and host decide whether to proceed. Intent is a short Markdown list of agreed human intentions. A request for a plan is not permission to execute it; a request for a PR is not permission to release it. A full build can continue through Childhood when authorized.

The runtime is Python 3.10+ with no third-party packages. Use absolute paths to the script and input files. The execution host owns all permissions, model selection and agent dispatch. The runner never changes Claude-Mem infrastructure. It keeps private build receipts outside the project by default under `~/.local/share/cmem-build/runs/`. Do not commit them to a public repository. Use `CMEM_BUILD_HOME` or `--home` for an isolated store.

## Run using Codex

Use an existing authenticated Codex CLI, with its configured model. No model credentials or API charges are provisioned by this package. The adapter starts a fresh `codex exec` context for each stage attempt and each independent review. Research, planning and reviews use read-only sandbox mode, implementation uses workspace-write. Network or deployment restrictions may block the build; never bypass them. Planning/research results are stored as receipts by the orchestrator. To prepare a plan file in a project when using read-only planning, the host can attach the plan receipt to Work State or materialize it separately. Configure a trusted host adapter for tasks that need other capabilities.

Set `CMEM_CODEX_MODEL` to use one model for the whole build. A nonempty `CMEM_CODEX_AGENT_MODEL` takes precedence for stage agents, and a nonempty `CMEM_CODEX_REVIEWER_MODEL` takes precedence for live, stage and learning reviews. Set `CMEM_CODEX_REASONING_EFFORT` independently for both roles. With no applicable override, Codex uses its configured value.

```sh
ROOT=/absolute/path/to/cmem-build
RUNNER="$ROOT/skills/cmem-build/scripts/cmem_build.py"
ADAPTER="$ROOT/skills/cmem-build/scripts/codex_adapter.py"
# request.md = original human request and relevant clarifications
# intent.md = agreed Markdown bullets
RUN=$(python3 "$RUNNER" init --request request.md --intent intent.md --cwd /path/to/target --endpoint childhood)
python3 "$RUNNER" run "$RUN" --agent "python3 '$ADAPTER' agent" --reviewer "python3 '$ADAPTER' reviewer"
python3 "$RUNNER" status "$RUN"
```

Endpoint choices: `research`, `make-plan`, `do`, `babysit`, `release`, `childhood`. Start with the agreed idea and Intent Spec; the six execution stages run in order, with proportional discovery and reuse of prior evidence. The runner does not force a user into a new human approval step if the endpoint is clear.

Codex emits events while working; the observer can run on those events. `codex exec` cannot accept an arbitrary mid-turn correction. The runner therefore carries a detected correction into the next fresh stage attempt, even if the agent reported complete. It does not falsely claim mid-tool steering. A cooperative bidirectional host can accept steering on its live input stream. The runner does not currently cancel an in-flight tool action.

## Native host / checkpoint mode

1. `prepare RUN` saves the exact task prompt and prints the stage request. Dispatch a fresh native agent with that prompt.
2. On a meaningful host event, `checkpoint RUN --input event.json`. On stage return, `finish RUN --input result.json`.
3. `review-input RUN` returns an evidence-grounded reviewer prompt. Dispatch it to a separate fresh agent. Save its JSON decision and call `review RUN --input decision.json`. Deliver any returned correction to the active agent if supported, otherwise use it at the next safe handoff. Only independent review can advance the stage.
4. When the authorized endpoint has been reached (or a blocked run is deliberately closed), use `learn RUN --reviewer '<trusted independent reviewer command>'` or provide a fresh reviewer's JSON via `learn RUN --input learning.json`.

The manually supplied review path trusts the host to have actually used an independent agent; the runner cannot attest to the host's model context. Native agents must not use this path to self-certify their own changes.

## Adapter contract

Commands are trusted operator configuration, never sourced from agent output. For each stage attempt the runner starts the agent process in the target project, sends one JSON line on stdin, and receives JSON lines on stdout. Use stderr for diagnostics.

Start message: `type: start`, `run_id`, `stage`, `attempt`, `dispatch_id`, `cwd`, `prompt` (exact assembled instructions). The agent may emit `type: event`, `kind: observation|checkpoint|artifact|finding|blocked|human-correction`, `summary`, optional `evidence` array. Each evidence item is `{ "kind": "test", "ref": "command or artifact reference", "description": "actual result" }`. The agent ends with one `type: result`, `status: complete|continue|blocked`, `summary`, `evidence`, and optional `steering_applied: true` only if all received steering was applied. Emit `continue` if more work remains. A cooperative adapter reads `type: steer`, `message` on stdin while active and reacts at safe boundaries. It must not wait indefinitely for a message; many events warrant no correction.

The runner saves observations and their evidence without spending a live review. The Codex adapter recognizes these exits in direct commands and simple shell-wrapped commands, including leading environment assignments and literal search anchors such as `grep TODO$ README.md`.

| Exit code | Command |
| --- | --- |
| 1 | `grep`, `rg`, `egrep`, `fgrep`, `diff`, `test`, `[` |
| 2 | `ls` |
| 127 | `rtk` when the shell reports that `rtk` itself was not found |

For `rtk proxy COMMAND`, the adapter checks for a missing `rtk` first, then classifies and deduplicates other exits by the basename of `COMMAND`. Within each invocation, the adapter keeps the first observation for each basename and exit code in the table. For other failures, the first occurrence of each known basename and exit code produces a finding eligible for live review. Repeats retain their own Codex item references as observations. Failures with an ambiguous command head, including shell commands negated with `!`, remain eligible for review each time.

The reviewer is a separate process per invocation: one JSON payload on stdin, one JSON object on stdout, then exit. Live response: `decision: observe|steer`, `reason`, `message` (required if steering), `assessments`. Stage response: `decision: accept|revise|blocked`, `reason`, `message` (required if revising), `assessments`. Each assessment has `intent_id`, `status: unverified|planned|partial|verified|contradicted`, `evidence_ids` (runner event IDs), and `reason`. `accept` requires a current assessment for every intent and a complete agent receipt. Only actual execution evidence can support `verified`; plan coverage is distinct. A reviewer must inspect whether the referenced evidence truly establishes the intent, not simply repeat the agent's assertion. The runner checks structural provenance, not semantic truth.

Live calls are bounded (default three per attempt) and deduplicate identical material checkpoints; remaining checkpoints are kept for the final review. No polling of product state. An unavailable reviewer is a coverage gap, not successful verification. Stage review is mandatory. An accepted Childhood result with unmet intentions leaves the run blocked, not done. `status` reports verified count, percent and individual dispositions, including contradictions and unverified items.

## Work State integration

The skill mirrors concise stage checkpoints and linked work products through native `work_state_write` when available. Read the same named list when resuming in a fresh host conversation. Keep the build ID and receipt path attached. The runner's private receipts preserve precise prompts, provenance, reviews and learning; they are not another cloud work tracker. No mandatory new MCP service is created. The standalone Codex adapter has no automatic Claude-Mem write bridge: if tools are unavailable, the host must disclose the missing mirror rather than invent a receipt.

## Learning and skill releases

One learning decision per terminal run, no automatic rewrite during execution. The reviewer can return `decision: unchanged|propose`, `reason`, `evidence_ids`, `alternative`, `next_test`, and for a proposal `skill` (an executed stage), `new_text` (entire revised SKILL.md). Proposals also name the behavior pattern, causal hypothesis and exact original instruction excerpt. The runner stores original/revised text, hashes and an exact diff in `learning.json` plus the event history. `graph RUN` exports evidence, intent and intervention links. Learning does not authorize publishing a change.

Inspect the proposal, then explicitly adopt it into a source checkout:

```sh
python3 "$RUNNER" apply "$RUN" --skill-root "$ROOT/skills" --approve
```

A stale base hash, changed identity, duplicate adoption or protected skill target is rejected. Git review, tests, commit and versioned plugin release remain normal maintainer actions. A new run uses the new source; existing runs keep their snapshots. Pass `--previous-run /path/to/prior/run` when initializing a comparable build to link the adopted revision and its next test. The terminal reviewer must assess improvement, regression, inconclusive evidence or non-comparability; the runtime checks that the adopted version actually ran before allowing an improvement/regression claim. A regression can motivate a new proposal restoring prior wording. This is evidence-linked learning, not automatic publication or a guarantee of causality. Keep previous skill versions in Git. Do not publish private evidence or traces.

If a process fails during a stage, inspect its receipt history and project state before re-running; a side effect may have occurred without a receipt. After verifying the agent has stopped and reconciling any side effects, use `recover RUN --note 'verified reconciliation'` to clear the interrupted dispatch. The runner will not silently repeat an unreceipted stage. The single-owner lock prevents simultaneous dispatch within one run; a stale lock requires operator verification that no previous process is running. A blocked run that has not yet been reviewed for learning can be resumed with `resume RUN`; automatic learning is triggered only at the authorized endpoint. A deliberately closed blocked run can be reviewed using `learn`; after a terminal learning review, start a follow-up with the previous evidence. The runtime is not a distributed scheduler or a transactional release service.
