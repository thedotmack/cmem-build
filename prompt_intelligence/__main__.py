"""Command line for the Prompt Intelligence ledger.

    python3 -m prompt_intelligence record TYPE --input record.json   (or - for stdin)
    python3 -m prompt_intelligence query [--type T] [--run-id R] [--skill S] [--limit N]
    python3 -m prompt_intelligence skill-history SKILL
    python3 -m prompt_intelligence skill-path

--ledger PATH (or PROMPT_INTELLIGENCE_LEDGER) selects the ledger file.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import ledger as pi


def main(argv=None):
    p = argparse.ArgumentParser(prog='prompt_intelligence', description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--ledger', default=str(pi.DEFAULT_LEDGER))
    sp = p.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('record'); r.add_argument('type', choices=list(pi.RECORD_TYPES)); r.add_argument('--input', required=True)
    q = sp.add_parser('query')
    q.add_argument('--type', choices=list(pi.RECORD_TYPES)); q.add_argument('--run-id'); q.add_argument('--skill')
    q.add_argument('--limit', type=int)
    h = sp.add_parser('skill-history'); h.add_argument('skill'); h.add_argument('--limit', type=int, default=10)
    sp.add_parser('skill-path')
    a = p.parse_args(argv)
    if a.cmd == 'record':
        text = sys.stdin.read() if a.input == '-' else Path(a.input).read_text(encoding='utf-8')
        try:
            fields = json.loads(text)
        except ValueError as err:
            raise pi.LedgerError(f'Input is not JSON: {err}') from err
        if not isinstance(fields, dict):
            raise pi.LedgerError('Input must be one JSON object.')
        out = pi.record(a.ledger, a.type, **fields)
    elif a.cmd == 'query':
        out = pi.query(a.ledger, type=a.type, run_id=a.run_id, skill=a.skill, limit=a.limit)
    elif a.cmd == 'skill-history':
        out = pi.skill_history(a.ledger, a.skill, a.limit)
    else:
        print(pi.SKILL_PATH)
        return
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (pi.LedgerError, OSError) as err:
        print(f'prompt_intelligence: {err}', file=sys.stderr)
        sys.exit(1)
