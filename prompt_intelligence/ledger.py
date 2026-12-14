"""Durable Prompt Intelligence ledger.

The ledger is an append-only JSON Lines file. Each line is one record of one
of the types in RECORD_TYPES. A host records what its Prompt Intelligence
reviewer saw and decided, and queries it within a run or across runs.

The ledger does not hold session history or observations. The host's memory
engine (for example Claude-Mem) keeps those.

This module depends on the Python standard library only.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import time
import uuid

try:  # POSIX advisory lock
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
try:  # Windows byte-range lock; the OS releases it when the process exits
    import msvcrt
except ImportError:
    msvcrt = None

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
    'revision_outcome': ('revision_id', 'skill', 'status', 'reason', 'evidence_ids'),
}
DECISIONS = {
    'verdict': ('observe', 'steer', 'accept', 'revise', 'blocked'),
    'learning_proposal': ('unchanged', 'propose'),
}
DELIVERIES = ('recorded', 'sent', 'deferred', 'next-attempt', 'applied')
OUTCOMES = ('improved', 'regressed', 'inconclusive', 'not-comparable')
MAX_TEXT = 400_000
# Text fields each record type must carry as nonempty strings.
TEXT_FIELDS = {
    'intention': ('text',),
    'verdict': ('review_type', 'reason'),
    'intervention': ('message',),
    'learning_proposal': ('reason', 'pattern', 'hypothesis', 'next_test'),
    'skill_revision': ('base_sha256', 'new_sha256'),
    'revision_outcome': ('reason',),
}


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


def _id(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise LedgerError(f'{field} must be a nonempty string of at most 200 characters.')
    return value


def validate(record_type: str, fields: dict, *, record_id: str | None = None, at: str | None = None) -> dict:
    """Return a complete record for record_type, or raise LedgerError.

    record_id and at let a host that queued the record earlier write it later
    with the same identity; record() then writes it at most once.
    """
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
    for key in ('source', 'run_id', 'skill', 'revision_id', 'intent_id', 'stage'):
        if key in fields and fields[key] is not None:
            _id(fields[key], key)
    for key in TEXT_FIELDS[record_type]:
        _text(fields[key], key)
    if record_type == 'intention' and (isinstance(fields['intent_version'], bool)
                                       or not isinstance(fields['intent_version'], int) or fields['intent_version'] < 1):
        raise LedgerError('intent_version must be a positive integer.')
    if record_type in DECISIONS and fields['decision'] not in DECISIONS[record_type]:
        raise LedgerError(f'{record_type} decision must be one of: {", ".join(DECISIONS[record_type])}.')
    if record_type == 'intervention':
        if fields['delivery'] not in DELIVERIES:
            raise LedgerError(f'intervention delivery must be one of: {", ".join(DELIVERIES)}.')
    if record_type == 'revision_outcome' and fields['status'] not in OUTCOMES:
        raise LedgerError(f'revision_outcome status must be one of: {", ".join(OUTCOMES)}.')
    if record_type == 'learning_proposal' and fields['decision'] == 'propose':
        missing = [k for k in ('skill', 'base_sha256', 'new_sha256') if not fields.get(k)]
        if missing:
            raise LedgerError(f'A proposed revision needs: {", ".join(missing)}.')
        _text(fields['base_sha256'], 'base_sha256')
        _text(fields['new_sha256'], 'new_sha256')
    if 'evidence_ids' in fields and (not isinstance(fields['evidence_ids'], list)
                                     or not all(isinstance(x, str) for x in fields['evidence_ids'])):
        raise LedgerError('evidence_ids must be a list of strings.')
    if record_type == 'verdict' and not isinstance(fields['assessments'], dict):
        raise LedgerError('assessments must be an object keyed by intention id.')
    record = {'schema': SCHEMA, 'id': _id(record_id, 'record_id') if record_id is not None else uuid.uuid4().hex,
              'at': _text(at, 'at') if at is not None else _now(), 'type': record_type, **fields}
    try:
        # Exactly what record() appends: strict JSON (no NaN or Infinity) encoded as UTF-8.
        json.dumps(record, ensure_ascii=False, allow_nan=False, sort_keys=True).encode('utf-8')
    except (TypeError, ValueError) as err:
        raise LedgerError(f'Record is not JSON-serializable: {err}') from err
    return record


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise LedgerError('The ledger write made no progress.')
        view = view[written:]


def _drop_torn_tail(fd):
    """Remove a partial last line left by an interrupted append."""
    size = os.lseek(fd, 0, os.SEEK_END)
    if size == 0:
        return
    os.lseek(fd, size - 1, os.SEEK_SET)
    if os.read(fd, 1) == b'\n':
        return
    keep, chunk = 0, 65536
    pos = size
    while pos > 0:
        start = max(0, pos - chunk)
        os.lseek(fd, start, os.SEEK_SET)
        block = os.read(fd, pos - start)
        cut = block.rfind(b'\n')
        if cut >= 0:
            keep = start + cut + 1
            break
        pos = start
    os.ftruncate(fd, keep)


def _stored(fd, record_id):
    """Return the stored row with this id, comparing parsed ids."""
    os.lseek(fd, 0, os.SEEK_SET)
    with os.fdopen(os.dup(fd), 'r', encoding='utf-8') as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get('id') == record_id:
                return row
    return None


@contextlib.contextmanager
def _locked(path, fd, exclusive):
    """Hold the ledger lock. The OS releases it if the process dies, so no lock goes stale.

    POSIX uses flock (shared for readers). Windows locks the first byte of a
    sidecar file with msvcrt, exclusively for readers and writers alike.
    """
    if fcntl:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
        return
    if not msvcrt:
        raise LedgerError('No file lock is available on this platform.')
    lock_fd = os.open(str(path) + '.lock', os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                os.lseek(lock_fd, 0, os.SEEK_SET)
                msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise LedgerError(f'Timed out waiting for the ledger lock on {path}.')
                time.sleep(0.05)
        try:
            yield
        finally:
            os.lseek(lock_fd, 0, os.SEEK_SET)
            msvcrt.locking(lock_fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(lock_fd)


def record(ledger, record_type: str, *, record_id: str | None = None, at: str | None = None, **fields) -> dict:
    """Validate and append one complete line. Returns the stored record.

    With record_id, a record already stored under that id is returned and not written again.
    """
    row = validate(record_type, fields, record_id=record_id, at=at)
    path = Path(ledger).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True) + '\n').encode('utf-8')
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        with _locked(path, fd, exclusive=True):
            if os.name == 'posix' and os.fstat(fd).st_mode & 0o077:
                try:
                    os.fchmod(fd, 0o600)
                except OSError as err:
                    raise LedgerError(f'{path} is readable by others and its mode cannot be set to 0600: {err}') from err
            _drop_torn_tail(fd)
            if record_id is not None:
                stored = _stored(fd, record_id)
                if stored is not None:
                    os.fsync(fd)  # an earlier attempt may have written the line but failed to sync it
                    return stored
            os.lseek(fd, 0, os.SEEK_END)
            _write_all(fd, line)
            os.fsync(fd)
    finally:
        os.close(fd)
    return row


def query(ledger, *, type: str | None = None, run_id: str | None = None,
          skill: str | None = None, limit: int | None = None) -> list[dict]:
    """Return matching records, oldest first. limit keeps the newest N.

    Reads under a shared lock and ignores a last line that has no newline yet.
    """
    path = Path(ledger).expanduser()
    if type is not None and type not in RECORD_TYPES:
        raise LedgerError(f'Unknown record type {type!r}.')
    if not path.exists():
        return []
    fd = os.open(path, os.O_RDONLY)
    try:
        with _locked(path, fd, exclusive=False):
            with os.fdopen(os.dup(fd), 'rb') as f:
                data = f.read()
    finally:
        os.close(fd)
    rows = []
    lines = data.split(b'\n')
    for number, raw in enumerate(lines[:-1], 1):  # the last piece is empty or a torn, unfinished line
        if not raw.strip():
            continue
        try:
            row = json.loads(raw.decode('utf-8'))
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
    """Return the newest proposals, adopted revisions and their outcomes for one skill.

    An outcome belongs to a revision through the revision record's id, so runs
    that share a run_id across hosts cannot mix their outcomes.
    """
    revisions = query(ledger, type='skill_revision', skill=skill, limit=limit)
    revision_ids = {r['id'] for r in revisions}
    outcomes = [o for o in query(ledger, type='revision_outcome', skill=skill) if o.get('revision_id') in revision_ids]
    return {'skill': skill,
            'proposals': query(ledger, type='learning_proposal', skill=skill, limit=limit),
            'revisions': revisions,
            'outcomes': outcomes[-limit:]}
