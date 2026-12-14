"""Durable Prompt Intelligence ledger.

The ledger is an append-only JSON Lines file. Each line is one record of one
of the types in RECORD_TYPES. A host records what its Prompt Intelligence
reviewer saw and decided, and queries it within a run or across runs.

The ledger does not hold session history or observations. The host's memory
engine (for example Claude-Mem) keeps those.

This module depends on the Python standard library only.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import uuid

try:  # POSIX advisory lock; other platforms append without it.
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

SCHEMA = 1
SKILL_PATH = Path(__file__).resolve().parent / 'skills' / 'prompt-intelligence' / 'SKILL.md'
DEFAULT_LEDGER = Path(os.environ.get('PROMPT_INTELLIGENCE_LEDGER')
                      or Path.home() / '.local/share/prompt-intelligence/ledger.jsonl')

# Required fields per record type. Every record also carries schema, id, at,
# source (the host that wrote it) and run_id.
RECORD_TYPES = {
    'intention': ('intent_id', 'text', 'intent_version'),
    'verdict': ('stage', 'review_type', 'decision', 'reason', 'assessments'),
    'intervention': ('stage', 'message', 'delivery'),
    'learning_proposal': ('decision', 'reason', 'evidence_ids', 'pattern', 'hypothesis', 'next_test'),
    'skill_revision': ('skill', 'base_sha256', 'new_sha256'),
    'revision_outcome': ('revision_run_id', 'status', 'reason', 'evidence_ids'),
}
DECISIONS = {
    'verdict': ('observe', 'steer', 'accept', 'revise', 'blocked'),
    'learning_proposal': ('unchanged', 'propose'),
}
DELIVERIES = ('recorded', 'sent', 'deferred', 'next-attempt')
OUTCOMES = ('improved', 'regressed', 'inconclusive', 'not-comparable')
MAX_TEXT = 400_000


class LedgerError(ValueError):
    """A record failed validation or the ledger file is unreadable."""


def skill_text() -> str:
    """Return the Prompt Intelligence reviewer skill that ships with this package."""
    return SKILL_PATH.read_text(encoding='utf-8')


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise LedgerError(f'{field} must be nonempty text of at most {MAX_TEXT} characters.')
    return value


def validate(record_type: str, fields: dict) -> dict:
    """Return a complete record for record_type, or raise LedgerError."""
    if record_type not in RECORD_TYPES:
        raise LedgerError(f'Unknown record type {record_type!r}. Use one of: {", ".join(RECORD_TYPES)}.')
    if not isinstance(fields, dict):
        raise LedgerError('Record fields must be a JSON object.')
    reserved = {'schema', 'id', 'at', 'type'} & set(fields)
    if reserved:
        raise LedgerError(f'Fields {sorted(reserved)} are set by the ledger.')
    missing = [k for k in ('source', 'run_id', *RECORD_TYPES[record_type]) if fields.get(k) in (None, '')]
    if missing:
        raise LedgerError(f'{record_type} record is missing: {", ".join(missing)}.')
    _text(fields['source'], 'source')
    _text(fields['run_id'], 'run_id')
    if record_type in DECISIONS and fields['decision'] not in DECISIONS[record_type]:
        raise LedgerError(f'{record_type} decision must be one of: {", ".join(DECISIONS[record_type])}.')
    if record_type == 'intervention':
        _text(fields['message'], 'message')
        if fields['delivery'] not in DELIVERIES:
            raise LedgerError(f'intervention delivery must be one of: {", ".join(DELIVERIES)}.')
    if record_type == 'revision_outcome' and fields['status'] not in OUTCOMES:
        raise LedgerError(f'revision_outcome status must be one of: {", ".join(OUTCOMES)}.')
    if record_type == 'learning_proposal' and fields['decision'] == 'propose':
        missing = [k for k in ('skill', 'base_sha256', 'new_sha256') if not fields.get(k)]
        if missing:
            raise LedgerError(f'A proposed revision needs: {", ".join(missing)}.')
    for key in ('evidence_ids',):
        if key in fields and not isinstance(fields[key], list):
            raise LedgerError(f'{key} must be a list.')
    record = {'schema': SCHEMA, 'id': uuid.uuid4().hex, 'at': _now(), 'type': record_type, **fields}
    try:
        json.dumps(record, ensure_ascii=False)
    except (TypeError, ValueError) as err:
        raise LedgerError(f'Record is not JSON-serializable: {err}') from err
    return record


def record(ledger, record_type: str, **fields) -> dict:
    """Validate and append one record. Returns the stored record."""
    row = validate(record_type, fields)
    path = Path(ledger).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n'
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, line.encode('utf-8'))
        os.fsync(fd)
    finally:
        os.close(fd)
    return row


def query(ledger, *, type: str | None = None, run_id: str | None = None,
          skill: str | None = None, limit: int | None = None) -> list[dict]:
    """Return matching records, oldest first. limit keeps the newest N."""
    path = Path(ledger).expanduser()
    if type is not None and type not in RECORD_TYPES:
        raise LedgerError(f'Unknown record type {type!r}.')
    if not path.exists():
        return []
    rows = []
    with path.open(encoding='utf-8') as f:
        for number, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as err:
                raise LedgerError(f'{path}:{number} is not valid JSON: {err}') from err
            if type is not None and row.get('type') != type:
                continue
            if run_id is not None and row.get('run_id') != run_id:
                continue
            if skill is not None and row.get('skill') != skill:
                continue
            rows.append(row)
    if limit is not None:
        rows = rows[-limit:] if limit > 0 else []
    return rows


def skill_history(ledger, skill: str, limit: int = 10) -> dict:
    """Return the newest proposals, adopted revisions and their outcomes for one skill."""
    revisions = query(ledger, type='skill_revision', skill=skill, limit=limit)
    revised_runs = {r['run_id'] for r in revisions}
    outcomes = [o for o in query(ledger, type='revision_outcome') if o['revision_run_id'] in revised_runs]
    return {'skill': skill,
            'proposals': query(ledger, type='learning_proposal', skill=skill, limit=limit),
            'revisions': revisions,
            'outcomes': outcomes[-limit:]}
