"""Prompt Intelligence: a host-neutral ledger for prompt reviews and learning.

Interface:
    record(ledger, type, **fields)  append one validated record
    query(ledger, type=, run_id=, skill=, limit=)  read records back
    skill_history(ledger, skill)  proposals, revisions and outcomes for a skill
    skill_text() / SKILL_PATH  the reviewer skill that ships with the package
"""
from .ledger import (DEFAULT_LEDGER, DELIVERIES, OUTCOMES, RECORD_TYPES, SCHEMA, SKILL_PATH,
                     LedgerError, query, record, skill_history, skill_text, validate)

__all__ = ['DEFAULT_LEDGER', 'DELIVERIES', 'OUTCOMES', 'RECORD_TYPES', 'SCHEMA', 'SKILL_PATH',
           'LedgerError', 'query', 'record', 'skill_history', 'skill_text', 'validate']
