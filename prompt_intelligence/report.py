"""Show outcomes and evidence for the latest revision of one request."""
from __future__ import annotations

import argparse
import json
import sys

from .ledger import DEFAULT_LEDGER, LedgerError, query


def report(path, run_id, source=None):
    rows = [r for r in query(path, run_id=run_id) if source is None or r['source'] == source]
    sources = {r['source'] for r in rows}
    if len(sources) > 1:
        raise LedgerError("More than one source has this run ID. Select one with --source.")
    versions = [r['intent_version'] for r in rows if r['type'] == 'intention']
    if not versions:
        raise LedgerError("No intentions found for this run.")
    version = max(versions)
    current = {}
    for row in rows:
        if row['type'] == 'intention' and row['intent_version'] == version:
            current[row['intent_id']] = dict(text=row['text'], status='unreviewed', evidence_ids=[])
        elif row['type'] == 'verdict' and row.get('intent_version', version) == version:
            for key, assessment in row['assessments'].items():
                if key not in current or not isinstance(assessment, dict):
                    continue
                refs = assessment.get('evidence_ids')
                refs = [v for v in refs if isinstance(v, str) and v.strip()] if isinstance(refs, list) else []
                status = assessment.get('status') or 'unreviewed'
                if status == 'verified' and not refs:
                    status = 'missing evidence'
                current[key].update(status=status, evidence_ids=refs, stage=row['stage'],
                                    reason=assessment.get('reason') or row['reason'], verdict=row['id'])
    return dict(run_id=run_id, source=rows[0]['source'], intent_version=version, intentions=current)


def plain(value):
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in str(value)).split())


def render(data):
    lines = [f"Run {plain(data['run_id'])} · {plain(data['source'])} · intent v{data['intent_version']}"]
    for key, item in data['intentions'].items():
        lines.append(f"\n{plain(key)}  [{plain(item['status'])}]  {plain(item['text'])}")
        if 'reason' in item:
            lines.append(f"  {plain(item['stage'])} · {plain(item['reason'])}")
        if item['evidence_ids']:
            lines.append('  Evidence · ' + ', '.join(map(plain, item['evidence_ids'])))
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    parser.add_argument('--source')
    parser.add_argument('--ledger', default=DEFAULT_LEDGER)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        data = report(args.ledger, args.run_id, args.source)
    except (LedgerError, OSError) as error:
        sys.exit(plain(error))
    print(json.dumps(data, indent=2) if args.json else render(data))


if __name__ == '__main__':
    main()
