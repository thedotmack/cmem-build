import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fake_codex import fake_codex


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts'
ADAPTER = [sys.executable, str(SCRIPTS / 'codex_adapter.py')]
RUNNER = [sys.executable, str(SCRIPTS / 'cmem_build.py')]


def command_events(cases):
    events = [{'type': 'thread.started', 'thread_id': 'thread'}]
    for ident, command, code in cases:
        events.append({'type': 'item.completed', 'item': {
            'type': 'command_execution', 'id': ident, 'command': command, 'exit_code': code}})
    return events


class CommandEventTest(unittest.TestCase):
    def test_classification_through_adapter(self):
        observations = [
            ('grep', "grep -E 'red|blue' file", 1),
            ('rg', '/usr/bin/rg absent', 1),
            ('egrep', "/bin/bash -lc 'egrep absent file'", 1),
            ('fgrep', ['sh', '-c', 'fgrep absent file'], 1),
            ('diff', 'diff old new', 1),
            ('test', 'test -e missing', 1),
            ('bracket', '[ -e missing ]', 1),
            ('ls', 'ls missing', 2),
            ('helper', 'rtk ls', 127),
            ('ls-missing', 'ls', 127),
        ]
        findings = [
            ('grep-error', 'grep pattern missing-file', 2),
            ('crash', 'grep pattern file', 139),
            ('compound', "/bin/bash -lc 'grep x file && make check'", 1),
            ('pipeline', 'ls missing|broken-helper', 127),
            ('multiline', 'grep x file\nfalse', 1),
            ('substitution', 'rg "$(make pattern)$" README.md', 1),
            ('variable', 'rg "$pattern" README.md', 1),
            ('anchor-compound', 'rg "TODO$" README.md && make check', 1),
            ('unknown', None, 1),
        ]
        skipped = [('success', 'test -f file', 0), ('duplicate', '/bin/grep other file', 1)]
        events = command_events(observations + findings + skipped)
        expected = {f'codex:thread:{ident}': kind
                    for kind, group in [('observation', observations), ('finding', findings)]
                    for ident, command, code in group}
        with tempfile.TemporaryDirectory() as tmp, fake_codex(Path(tmp), events):
            for _ in range(2):  # A new invocation must retain its first occurrence again.
                process = subprocess.run(ADAPTER + ['agent'], check=True, text=True,
                                         capture_output=True, timeout=10,
                                         input=json.dumps({'stage': 'do', 'prompt': 'fixture'}))
                rows = [json.loads(line) for line in process.stdout.splitlines()]
                self.assertEqual(rows[-1]['type'], 'result')
                self.assertEqual(len(rows) - 1, len(expected))
                self.assertEqual({e['evidence'][0]['ref']: e['kind'] for e in rows[:-1]}, expected)

    def test_live_budget_reserved_for_finding(self):
        events = command_events([
            ('grep-first', "/bin/bash -lc 'grep missing one'", 1),
            ('grep-repeat', '/usr/bin/grep missing two', 1),
            ('rg-anchor', 'rg "TODO$" README.md', 1),
            ('rtk', "/bin/bash -lc 'rtk ls'", 127),
            ('crash', 'grep x file', 139),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = root / 'request.md'
            intent = root / 'intent.md'
            request.write_text('Inspect the fixture.')
            intent.write_text('- Inspect the fixture.\n')
            with fake_codex(root, events) as log:
                init = subprocess.run(RUNNER + ['init', '--cwd', tmp, '--home', tmp,
                                      '--request', str(request), '--intent', str(intent),
                                      '--endpoint', 'make-plan'], check=True, text=True,
                                      capture_output=True, timeout=10)
                run_dir = Path(init.stdout.strip())
                subprocess.run(RUNNER + ['run', str(run_dir), '--max-attempts', '1',
                               '--live-budget', '1', '--agent', json.dumps(ADAPTER + ['agent']),
                               '--reviewer', json.dumps(ADAPTER + ['reviewer'])],
                               check=True, text=True, capture_output=True, timeout=15)
                modes = [json.loads(line)['mode'] for line in log.read_text().splitlines()]
                self.assertEqual(modes, ['agent', 'live', 'stage'])
            rows = json.loads((run_dir / 'state.json').read_text())['events']
            by_id = {row['id']: row for row in rows}
            observations = [e for e in rows if e['kind'] == 'observation']
            self.assertEqual([by_id[e['evidence'][0]]['ref'] for e in observations],
                             ['codex:thread:grep-first', 'codex:thread:rg-anchor', 'codex:thread:rtk'])
            for row, head, code in zip(observations, ('grep', 'rg', 'rtk'), ('1', '1', '127')):
                self.assertIn(head, row['summary'])
                self.assertIn(code, row['summary'])
            self.assertFalse(any(e.get('ref') == 'codex:thread:grep-repeat' for e in rows))
            reviews = [e for e in rows if e['kind'] == 'review']
            self.assertEqual([e['review_type'] for e in reviews], ['live', 'stage'])
            crash = by_id[reviews[0]['source']]
            self.assertEqual(crash['checkpoint_kind'], 'finding')
            self.assertEqual(by_id[crash['evidence'][0]]['ref'], 'codex:thread:crash')
            self.assertIn('139', crash['summary'])
            self.assertEqual(by_id[reviews[1]['source']]['kind'], 'stage-result')
