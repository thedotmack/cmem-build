# Prompt Intelligence ledger

A small, host-neutral package for the Prompt Intelligence reviewer's records. It is standard-library Python 3.10+ and imports nothing from CMEM Build. CMEM Build is one host; Claude-Mem or any other host can use it the same way.

## What it records

Each record is one JSON line in an append-only ledger file. Every record has `schema`, `id`, `at`, `type`, `source` (the host that wrote it) and `run_id`, plus the fields for its type:

| Type | Required fields | Meaning |
| --- | --- | --- |
| `intention` | `intent_id`, `text`, `intent_version` | One agreed human intention, per intent version |
| `verdict` | `stage`, `review_type`, `decision`, `reason`, `assessments` | One review decision with its per-intention assessments |
| `intervention` | `stage`, `message`, `delivery` | A correction and how it reached the agent: `recorded`, `sent`, `deferred`, `next-attempt` or `applied`. Later records with the same `intervention_event` update the delivery |
| `learning_proposal` | `decision`, `reason`, `evidence_ids`, `pattern`, `hypothesis`, `next_test` | The once-per-run learning decision; a proposal also needs `skill`, `base_sha256`, `new_sha256` |
| `skill_revision` | `skill`, `base_sha256`, `new_sha256` | A proposal a human adopted |
| `revision_outcome` | `revision_id`, `skill`, `status`, `reason`, `evidence_ids` | A later run's verdict on the `skill_revision` record whose `id` is `revision_id`: `improved`, `regressed`, `inconclusive` or `not-comparable` |

The ledger holds review and learning records only. It does not hold session history or observations; the host's memory engine keeps those. Keep the ledger file private. It can quote prompts, corrections and diffs.

## Interface

```python
import prompt_intelligence as pi

pi.record(ledger_path, 'verdict', source='my-host', run_id='r1', stage='do', review_type='stage',
          decision='accept', reason='The previous client read the new export unchanged.',
          assessments={'I01': {'status': 'verified', 'evidence_ids': ['compatibility-run-42']}})
pi.query(ledger_path, type='verdict', run_id='r1')        # oldest first; limit= keeps the newest N
pi.skill_history(ledger_path, 'do')                       # proposals, revisions and outcomes for one skill
pi.SKILL_PATH                                             # the reviewer skill shipped with the package
```

`record` validates before it writes and raises `LedgerError` for a bad record, including any value that is not strict JSON (NaN, Infinity) or valid UTF-8 (an unpaired surrogate). It writes each record as one complete line under a POSIX file lock where one is available, drops a partial last line left by an interrupted append, and sets the file to mode 0600. Pass `record_id=` (and `at=`) to write a record you queued earlier: a record already stored under that id is returned as stored and not written again, so a host can retry safely. `query` reads under a shared lock and ignores a last line that is not finished yet.

## Command line

```sh
python3 -m prompt_intelligence --ledger /path/ledger.jsonl record verdict --input verdict.json   # or --input - for stdin
python3 -m prompt_intelligence --ledger /path/ledger.jsonl query --type verdict --run-id r1
python3 -m prompt_intelligence --ledger /path/ledger.jsonl skill-history do
python3 -m prompt_intelligence skill-path
```

Without `--ledger`, the path comes from `PROMPT_INTELLIGENCE_LEDGER`, then `~/.local/share/prompt-intelligence/ledger.jsonl`.

## Plugging in another host

1. Load [the reviewer skill](skills/prompt-intelligence/SKILL.md) into a fresh-context reviewer. Supply the original request, the proposed assignment and its authorized scope as early as possible so the reviewer can catch a misleading definition of done.
2. Record each intention when the human agrees to it, each review decision as a `verdict`, and each correction as an `intervention`.
3. After the run, record the learning decision. Record a `skill_revision` only when a human adopts the proposal, and a `revision_outcome` when a later comparable run assesses it.
4. Before the next learning review, give the reviewer `skill_history` for the skills that ran, so it builds on earlier proposals and outcomes.

CMEM Build does this in `skills/cmem-build/scripts/cmem_build.py` and keeps one ledger per `CMEM_BUILD_HOME` at `prompt-intelligence/ledger.jsonl`.

Ship this directory beside `skills/`. The CMEM Build runner imports it from the plugin root.

## What did the build actually deliver?

From the directory containing this package, run the following with Python 3.10 or newer.

```sh
python3 -m prompt_intelligence.report RUN_ID --ledger /path/to/ledger.jsonl
```

The report shows the latest intent version, the last assessment of each intention, its reason and the evidence IDs. Add `--json` for the underlying records or `--source HOST` when two hosts use the same run ID. A verified assessment without an evidence ID displays as missing evidence. An ID is a reference for you to check. This command never calls a model, fetches the referenced evidence or applies a proposed skill change.

Publish all intentions together on each revision. A verdict without an explicit intent version applies to the most recently recorded intentions in ledger order. Pass the original version with delayed verdicts. Keep reports private because they include request text.
