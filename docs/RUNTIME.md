# Running CMEM Build

## Native skill host

Use `/cmem-build:cmem-build` in Claude Code after loading the plugin; other hosts can load `skills/cmem-build/SKILL.md` and sibling skills. Idea is conversational; the user and host decide whether to proceed. Intent is a short Markdown list of agreed human intentions. A request for a plan is not permission to execute it; a request for a PR is not permission to release it. A full build can continue through Childhood when authorized.

The runtime is Python 3.10+ with no third-party packages. Use absolute paths to the script and input files. The execution host owns all permissions, model selection and agent dispatch. The runner never changes Claude-Mem infrastructure. It keeps private build receipts outside the project by default under `~/.local/share/cmem-build/runs/`. Do not commit them to a public repository. Use `CMEM_BUILD_HOME` or `--home` for an isolated store.

## Run using Codex

Use an existing authenticated Codex CLI, with its configured model. No model credentials or API charges are provisioned by this package. The adapter starts a fresh `codex exec` context for each stage attempt and each independent review. Research, planning and reviews use read-only sandbox mode, implementation uses workspace-write. Network or deployment restrictions may block the build; never bypass them. Research and planning agents return the complete deliverable in `artifact` for the runner to save. The host can materialize the saved plan in the project separately. Configure a trusted host adapter for tasks that need other capabilities.

Set `CMEM_CODEX_MODEL` to use one model for the whole build. A nonempty `CMEM_CODEX_AGENT_MODEL` takes precedence for stage agents, and a nonempty `CMEM_CODEX_REVIEWER_MODEL` takes precedence for live, stage and learning reviews. Set `CMEM_CODEX_REASONING_EFFORT` independently for both roles. With no applicable override, Codex uses its configured value.

```sh
ROOT=/absolute/path/to/cmem-build
RUNNER="$ROOT/skills/cmem-build/scripts/cmem_build.py"
ADAPTER="$ROOT/skills/cmem-build/scripts/codex_adapter.py"
# request.md = original human request and relevant clarifications
# intent.md = agreed Markdown bullets
RUN=$(python3 "$RUNNER" init --request request.md --intent intent.md --cwd /path/to/target --endpoint childhood)
python3 "$RUNNER" run "$RUN" --claude-mem-host codex --agent "python3 '$ADAPTER' agent" --reviewer "python3 '$ADAPTER' reviewer"
python3 "$RUNNER" status "$RUN"
```

Each reviewer invocation has a 1200-second timeout. Set `CMEM_BUILD_REVIEW_TIMEOUT` to change the default, or pass `--review-timeout SECONDS` to `run` or `learn` to override it for that command. The agent’s `--timeout` runs during live reviews. At the deadline, the runner stops starting live reviews, retains checkpoints queued by then, and processes any timely receipt for stage review.

Endpoint choices: `research`, `make-plan`, `do`, `babysit`, `release`, `childhood`. Start with the agreed idea and Intent Spec; the six execution stages run in order, with proportional discovery and reuse of prior evidence. The runner does not force a user into a new human approval step if the endpoint is clear.

Codex emits events while working; the observer can run on those events. `codex exec` cannot accept an arbitrary mid-turn correction. The runner therefore carries a detected correction into the next fresh stage attempt, even if the agent reported complete. It does not falsely claim mid-tool steering. Codex reports in `steering_applied` the IDs of corrections its prompt carried that it applied; the adapter drops any other ID, so a live correction Codex never saw stays outstanding. A cooperative bidirectional host can accept steering on its live input stream. The runner does not currently cancel an in-flight tool action.

## Native host / checkpoint mode

1. `prepare RUN --claude-mem-host <host>` checks [Claude-Mem readiness](#claude-mem-readiness), saves the exact task prompt and prints the stage request. Dispatch a fresh native agent with that prompt.
2. On a meaningful host event, `checkpoint RUN --input event.json`. On stage return, `finish RUN --input result.json`.
3. `review-input RUN` returns an evidence-grounded reviewer prompt. Dispatch it to a separate fresh agent. Save its JSON decision and call `review RUN --input decision.json`. The response carries the correction in `steering` and its `intervention_id`. Deliver both to the active agent if supported, otherwise use them at the next safe handoff. In the `finish` receipt, `steering_applied: true` covers every correction of the attempt, in its prompt or live; if any was held back or not applied, list the applied IDs instead. Only independent review can advance the stage.
4. When the authorized endpoint has been reached (or a blocked run is deliberately closed), use `learn RUN --claude-mem-host <host> --reviewer '<trusted independent reviewer command>'` or provide a fresh reviewer's JSON via `learn RUN --input learning.json`.

The manually supplied review path trusts the host to have actually used an independent agent; the runner cannot attest to the host's model context. Native agents must not use this path to self-certify their own changes.

## Adapter contract

Commands are trusted operator configuration, never sourced from agent output. For each stage attempt the runner starts the agent process in the target project, sends one JSON line on stdin, and receives JSON lines on stdout. Use stderr for diagnostics.

Start message: `type: start`, `run_id`, `stage`, `attempt`, `dispatch_id`, `cwd`, `prompt` (exact assembled instructions), `steering_ids` (the corrections the prompt carries). The agent may emit `type: event`, `kind: observation|checkpoint|artifact|finding|blocked|human-correction`, `summary`, optional `evidence` array. Each evidence item is `{ "kind": "test", "ref": "command or artifact reference", "description": "actual result" }`. The agent ends with one `type: result`, `status: complete|continue|blocked`, `summary`, `evidence`, and optional `steering_applied`: `true` only if every correction of this attempt (carried in its prompt or sent live) was applied, or a list of the `intervention` event IDs that were applied. A host that held back or skipped any correction must send the list. On the adapter stream, a live correction counts as applied only when its `intervention_id` is listed, because a receipt can cross a correction still in transit; there `true` covers only the corrections the prompt carried. A correction whose delivery failed, or that was never sent because the run was interrupted, is never counted as applied in that attempt, even when `finish` records the receipt after a reload. A live correction, or a correction for this stage that the prompt carried, that isn't acknowledged turns a `complete` receipt into `continue`, so the stage cannot be accepted, and the correction goes into the next attempt. Emit `continue` if more work remains. A cooperative adapter reads `type: steer`, `message`, `intervention_id` on stdin while active and reacts at safe boundaries. It must not wait indefinitely for a message; many events warrant no correction.

The result’s `summary` is limited to 12,000 characters. An optional `artifact` holds up to 400,000 characters of nonblank text. The runner saves its exact UTF-8 bytes to the run’s `artifacts/<attempt>-<stage>.md`. The `stage-result` event records the relative path in `artifact` and the file’s SHA-256 in `artifact_sha256`. The stage reviewer receives the full text in its top-level `artifact` field. Later stage prompts provide absolute artifact paths in `prior_results` so agents can open them from the project directory. Omitting the body or passing `null` produces the usual summary-and-evidence file. The Codex schema requires `null` for an absent body.

The Codex adapter skips leading `VAR=value` assignments in shell text and recursively unwraps `rtk proxy` and `bash` or `sh` with `-c` or `-lc` around one simple command. At each `rtk` it checks for a missing helper before inspecting the child.

| Exit code | Innermost executable or shell syntax | Event per adapter invocation |
| --- | --- | --- |
| 1 | `grep`, `rg`, `egrep`, `fgrep`, `diff`, `test`, `[` | One observation per executable basename |
| 2 | `ls` | One observation |
| 127 | `rtk` when the shell reports that `rtk` itself is missing | One observation |
| Any other failure | Includes ambiguous commands such as negation, pipelines, command lists, substitutions and unknown wrappers | Finding eligible for review on every occurrence |

The first observation for each basename and exit code retains its evidence and consumes no live review.

The runner starts a separate reviewer process for each invocation. The reviewer reads one JSON payload on stdin and returns one JSON object on stdout. For a live checkpoint, choose `observe` or `steer`. For a stage receipt, choose `accept`, `revise`, or `blocked`. Include `decision`, `reason`, and `assessments`. Both `steer` and `revise` require a nonempty correction in `message`, up to 6000 characters.

At initialization the runner snapshots the plugin’s `PILLARS.md` if present. For runs with pillars, live, stage and learning payloads include the run’s verified prompt-audit skill text in `audit` for Pillar 1. Native and Codex reviewers check each proposed change against the pillars and cite violations in `reason`. A live violation requires `steer`. A stage violation requires `revise` or `blocked`. If the recorded pillars snapshot is missing or modified, the runner refuses to prepare a review or adopt a proposal. Runs initialized without pillars keep their original review contract.

Each assessment includes `intent_id`, `status`, `evidence_ids`, and `reason`. The payload’s `valid_evidence_ids` lists all evidence events, including those older than the recent history window. Use only these IDs in assessments. Every status except `unverified` requires at least one. The payload’s `allowed_statuses` includes `unverified`, `planned`, `partial`, and `contradicted` during research and make-plan. Later stages also allow `verified` when actual execution evidence supports the intent. If a live or stage review payload omits `allowed_statuses`, the Codex adapter requires `stage` to derive them. To `accept` a stage, assess every current intent and confirm the agent returned a complete receipt. The runner checks the references. The reviewer judges whether the cited evidence establishes the intent.

If a stage or learning reviewer exits successfully with an invalid answer, including invalid UTF-8, unpaired surrogates in review text, or excessively nested JSON, the runner sends the same review context once more with the validation error. A second invalid answer records a `review-rejected` event and exits with an error and a retry command. For a pending stage, repeat the original `run` command to review the saved receipt before dispatching more work. For learning, use the printed retry command, or `learn RUN --claude-mem-host <host> --reviewer '<reviewer command>'`, to finish the review against the saved terminal outcome. The printed retry carries the host and probe of the run's last readiness check.

Live calls are bounded (default three per attempt) and deduplicate identical material checkpoints; remaining checkpoints are kept for the final review. No polling of product state. An unavailable reviewer is a coverage gap, not successful verification. Stage review is mandatory. An accepted Childhood result with unmet intentions leaves the run blocked, not done. `status` reports verified count, percent and individual dispositions, including contradictions and unverified items.

## Claude-Mem underneath

Claude-Mem is required. It is already running in the host, records observations on its own, supplies timelines to each stage and subagent, and carries session context from one session to the next. CMEM Build does not write observations to Claude-Mem, mirror checkpoints into it, or copy Claude-Mem's observations or session context into its own files. No service other than Claude-Mem is added.

## Claude-Mem readiness

Before `run` starts any agent or reviewer, before `learn --reviewer`, and on every `prepare`, the runner checks that Claude-Mem is running under the agents it will start. Name the host with `--claude-mem-host` or `CMEM_BUILD_CLAUDE_MEM_HOST`. If no host is named or any check fails, the runner prints what is missing and how to fix it, exits with an error and starts no stage. It records a passing check as a `claude-mem-ready` event. It never stores timeline text and never sends observations to Claude-Mem. It doesn't change the host's setup.

| Host | What the runner checks |
| --- | --- |
| `codex` | The worker answers `/api/health`. `$CODEX_HOME/config.toml` (default `~/.codex`) enables hooks, and `hooks.json` has Claude-Mem's `hook codex context`, `session-init` and `observation` hooks. Then the bundled adapter starts short Codex sessions through the same code it uses for this run: one stage agent for each sandbox the remaining stages up to the endpoint use (`read-only` for Research and Make Plan, `workspace-write` for later stages), with the agent model, and one `read-only` reviewer with the reviewer model. A Research-only run probes only read-only sessions; `learn --reviewer`, or a run that is no longer active (endpoint reached or blocked), probes only the reviewer. Each session runs a command, reads a file and reports the first row of the Claude-Mem timeline it was given. The runner confirms in Claude-Mem's database (`claude-mem.db` under `CLAUDE_MEM_DATA_DIR`, default `~/.claude-mem`) that the row exists in the session's project (or its parent project, for a worktree), and that Claude-Mem recorded the session and its tool events. The event lists, for each launch, the project, the timeline row id, the tool-event count and the observation count. |
| `command` | The worker answers `/api/health`. Then `--claude-mem-probe` (or `CMEM_BUILD_CLAUDE_MEM_PROBE`) gets `{"stages": [...]}` (the stages the run may still dispatch) on stdin, launches your host's stage agent (in each sandbox those stages use) and reviewer the way your adapter starts them, and prints one JSON line: `{"launches": [{"role": "agent", "readonly": false, "token": "...", "answer": {"context": "yes", "project": "...", "first_row_id": "#S12"}}, ...]}`. Each launch states its sandbox as a JSON boolean `readonly`. Each launch's prompt must contain its unique `token`, and `answer` is what that session reports about the Claude-Mem timeline it was given. The runner then confirms each launch in Claude-Mem's database exactly as for `codex`. |
| `claude-code` | Not supported yet: CMEM Build cannot launch Claude Code stage agents to prove the timeline reaches them, so the check stops with this message and starts nothing. Use `command` with a probe that launches your Claude Code agents, or `codex`. |

Every host that passes has had its launches verified: a context hook that answers is not enough. The probe must cover every agent the run may start: a stage agent in each sandbox the requested stages use, and a read-only reviewer, each in its own recorded session. If any is missing, any launch got no timeline, or Claude-Mem recorded no session or tool events for it, the run stops before dispatch.

The built-in Codex check vouches only for the bundled adapter commands (`python3 codex_adapter.py agent` and `reviewer`, with nothing wrapped around them), because the probe launches exactly those. Give the adapter by absolute path, run with the same Python that runs the runner (the probe uses it). A `run` that has nothing left to start (the endpoint is reached and reviewed) skips the check. `prepare`, which hands the prompt to a native subagent, is refused with host `codex` for the same reason: use host `command` with a probe that launches your native stage agent and reviewer. If `run` or `learn --reviewer` is given any other agent or reviewer command with host `codex`, it stops before dispatch; use host `command` with a probe that launches what you dispatch. The Codex probe uses the same `codex` on `PATH` as the adapter, so its sessions use your Codex login. It waits up to `CMEM_BUILD_CLAUDE_MEM_WAIT` seconds (default 300) for Claude-Mem to record each session. Claude-Mem's observer turns tool events into observations only when it finds them notable, so the check requires tool events and reports observations. A new project passes with `timeline: empty-project` until Claude-Mem has observed one session there.

The worker address comes from `CLAUDE_MEM_WORKER_URL`, then the port in Claude-Mem's `worker.pid` or `CLAUDE_MEM_WORKER_PORT` setting under `CLAUDE_MEM_DATA_DIR`. To set up Codex, use Claude-Mem's normal installer, `npx claude-mem install --ide codex-cli`.

To run the same Codex check as a test against this machine's real Claude-Mem: `CMEM_BUILD_LIVE_CLAUDE_MEM=1 python3 -m unittest discover -s tests -p 'test_claude_mem_readiness.py' -k live`.

## Prompt Intelligence ledger

CMEM Build owns and persists the Prompt Intelligence ledger, which Claude-Mem has no equivalent for. Within a run, the run's `state.json` holds it: intent versions, `review` and `intervention` events, per-intention `assessments`, `results`, `steering` and `learning`. Each stage prompt gives the agent the latest `prior_results` and the outstanding `steering` from it as evidence for the same run: every unapplied correction for the current stage and the latest five from other stages. The agent acknowledges a correction its prompt carried the same way as a live one, in `steering_applied`; an applied correction is not repeated. A correction made under an earlier intent version is superseded by `revise-intent`: it stays in the ledger but no longer reaches prompts or holds a stage open. If `apply` fails after writing the skill, rerunning it with the same skill root finishes the adoption and records one revision; another skill root is refused until then. Across runs, the runner appends intentions, verdicts, interventions, learning proposals, adopted skill revisions and revision outcomes to `prompt-intelligence/ledger.jsonl` under `CMEM_BUILD_HOME`. The learning review receives `ledger_history`: earlier proposals, revisions and outcomes from other runs for each executed stage skill. The runner queues each ledger record in `ledger_outbox` in the same state save as the change it describes, then appends it under its queued id. If an append fails, the next runner command that changes the run writes it, exactly once. With `--previous-run`, the runner first makes sure this home's ledger holds the adopted revision a new outcome points to. It copies the record from the previous run's ledger under the same id, or records the adoption from the previous run's saved learning if no ledger record exists.

The ledger is the separate [`prompt_intelligence` package](../prompt_intelligence/README.md), which ships with its reviewer skill. The runner uses only its public interface. Keep the package directory beside `skills/` when you copy or vendor the plugin. The ledger is private like the receipts; do not commit it.

### Updating Prompt Intelligence

Make changes to the package and its tests in [Prompt Intelligence](https://github.com/thedotmack/prompt-intelligence). Keep the CMEM Build runner and integration tests here. The full upstream commit ID in [prompt-intelligence.lock](../prompt-intelligence.lock) pins the bundled package. CI compares the committed directory with that exact upstream tree, including the reviewer skill.

To update, start from a clean checkout of CMEM Build. Replace `v0.1.0` with the reviewed tag and run these commands at the repository root.

```sh
git fetch --no-tags https://github.com/thedotmack/prompt-intelligence.git refs/tags/v0.1.0
git rev-parse 'FETCH_HEAD^{commit}' > prompt-intelligence.lock
git restore --source=FETCH_HEAD --staged --worktree -- prompt_intelligence/
git add prompt-intelligence.lock
git diff --cached
python3 -m unittest discover -s tests -v
```

Review the changes and commit the lock file and package together. Keep local ledgers outside the package.

## Learning and skill releases

For each release, set `[project].version` in `pyproject.toml` and `version` in `.claude-plugin/plugin.json` to the same value.

One learning decision per terminal run, no automatic rewrite during execution. The reviewer can return `decision: unchanged|propose`, `reason`, `evidence_ids`, `alternative`, `next_test`, and for a proposal `skill` (an executed stage), `new_text` (entire revised SKILL.md). Proposals also name the behavior pattern, causal hypothesis and exact original instruction excerpt. The runner stores original/revised text, hashes and an exact diff in `learning.json` plus the event history. `graph RUN` exports evidence, intent and intervention links. Learning does not authorize publishing a change.

Learning decisions must cite at least one relevant event ID from `history`. A blocked stage receipt or an intervention can support the decision. The runner recognizes LF, CRLF and CR line endings when checking the skill name in front matter. It rejects revisions that change only line endings or leading or trailing whitespace.

When the run has pillars, a proposal from either learning input path must include the reviewer’s `pillar_check` with `status` set to `pass` and a nonblank `reason` for the full `new_text`. Return `unchanged` if no compliant revision is justified. The runner binds the check to the SHA-256 of those exact UTF-8 bytes. Adoption requires a passing check with a matching digest, including for previously saved proposals.

Inspect the proposal, then explicitly adopt it into a source checkout:

```sh
python3 "$RUNNER" apply "$RUN" --skill-root "$ROOT/skills" --approve
```

The runner verifies skill snapshots, saved dispatch prompts and the target skill for `apply` against their recorded hashes. Legacy runs whose state lacks the `pillars_sha256` key normalize line endings to LF for these checks. New runs verify exact UTF-8 bytes, including runs initialized without a pillars file. With `--previous-run`, the runner compares the new skill snapshot to the adopted revision using the previous run’s hash rules.

A stale base hash, changed identity, duplicate adoption or protected skill target is rejected. Git review, tests, commit and versioned plugin release remain normal maintainer actions. A new run uses the new source; existing runs keep their snapshots. Pass `--previous-run /path/to/prior/run` when initializing a comparable build to link the adopted revision and its next test. The terminal reviewer must assess improvement, regression, inconclusive evidence or non-comparability; the runtime checks that the adopted version actually ran before allowing an improvement/regression claim. A regression can motivate a new proposal restoring prior wording. This is evidence-linked learning, not automatic publication or a guarantee of causality. Keep previous skill versions in Git. Do not publish private evidence or traces.

If a process fails during a stage, inspect its receipt history and project state before re-running; a side effect may have occurred without a receipt. After verifying the agent has stopped and reconciling any side effects, use `recover RUN --note 'verified reconciliation'` to clear the interrupted dispatch. The runner will not silently repeat an unreceipted stage. The single-owner lock prevents simultaneous dispatch within one run; a stale lock requires operator verification that no previous process is running. A blocked run that has not yet been reviewed for learning can be resumed with `resume RUN`; automatic learning is triggered only at the authorized endpoint. A deliberately closed blocked run can be reviewed using `learn`; after a terminal learning review, start a follow-up with the previous evidence. The runtime is not a distributed scheduler or a transactional release service.
