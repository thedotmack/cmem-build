import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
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


def command_events(cases, outputs=None):
    events = [{'type': 'thread.started', 'thread_id': 'thread'}]
    for ident, command, code in cases:
        events.append({'type': 'item.completed', 'item': {
            'type': 'command_execution', 'id': ident, 'command': command, 'exit_code': code,
            'aggregated_output': (outputs or {}).get(ident, '')}})
    return events


class CommandEventTest(unittest.TestCase):
    def test_classification_through_adapter(self):
        observations = [
            ('grep', "grep -E 'red|blue' file", 1),
            ('rg', '/usr/bin/rg absent', 1),
            ('egrep', ['/bin/bash', '-lc', "CI=1 rtk proxy sh -c 'LANG=C egrep absent file'"], 1),
            ('fgrep', ['sh', '-c', 'fgrep absent file'], 1),
            ('diff', 'diff old new', 1),
            ('test', 'test -e missing', 1),
            ('bracket', '[ -e missing ]', 1),
            ('ls', 'ls missing', 2),
            ('helper', 'rtk ls', 127),
        ]
        findings = [
            ('ls-missing', 'ls', 127),
            ('required', 'npm test', 127),
            ('quoted-executable', "'LC_ALL=C' grep missing", 1),
            ('literal-argv', ['LANG=C', 'grep', 'missing'], 1),
            ('grep-error', 'grep pattern missing-file', 2),
            ('crash', 'grep pattern file', 139),
            ('compound', "/bin/bash -lc 'grep x file && make check'", 1),
            ('pipeline', 'ls missing|broken-helper', 127),
            ('multiline', 'grep x file\nfalse', 1),
            ('substitution', 'rg "$(make pattern)$" README.md', 1),
            ('variable', 'rg "$pattern" README.md', 1),
            ('inner-variable', r'rtk proxy sh -c "grep \$pattern file"', 1),
            ('anchor-compound', 'rg "TODO$" README.md && make check', 1),
            ('unknown', None, 1),
        ]
        for ident, script in [
            ('negated', '! test -d .'),
            ('pipeline', 'grep x file | test -d .'),
            ('and', 'grep x file && make check'),
            ('or', 'grep x file || make check'),
            ('semicolon', 'grep x file; make check'),
            ('substitution', 'grep "$(make pattern)" file'),
            ('backticks', 'grep `make pattern` file'),
            ('unknown-wrapper', 'exec grep x file'),
            ('malformed', "grep 'x"),
        ]:
            command = ['rtk', 'proxy', '/bin/bash', '-lc', script]
            for attempt in (1, 2):
                findings.append((f'proxy-{ident}-{attempt}', command, 1))
        skipped = [
            ('success', 'test -f file', 0),
            ('duplicate', '/bin/grep other file', 1),
            ('nested-repeat', "CI=1 rtk proxy rtk proxy sh -c 'LANG=C /bin/egrep other file'", 1),
        ]
        events = command_events(observations + findings + skipped,
                                {'helper': 'sh: 1: rtk: not found\n'})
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

    def run_with_budget(self, cases, budget, outputs=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = root / 'request.md'
            intent = root / 'intent.md'
            request.write_text('Inspect the fixture.')
            intent.write_text('- Inspect the fixture.\n')
            with fake_codex(root, command_events(cases, outputs)) as log:
                init = subprocess.run(RUNNER + ['init', '--cwd', tmp, '--home', tmp,
                                      '--request', str(request), '--intent', str(intent),
                                      '--endpoint', 'make-plan'], check=True, text=True,
                                      capture_output=True, timeout=10)
                run_dir = Path(init.stdout.strip())
                subprocess.run(RUNNER + ['run', str(run_dir), '--max-attempts', '1',
                               '--live-budget', str(budget), '--agent', json.dumps(ADAPTER + ['agent']),
                               '--reviewer', json.dumps(ADAPTER + ['reviewer'])],
                               check=True, text=True, capture_output=True, timeout=15)
                modes = [json.loads(line)['mode'] for line in log.read_text().splitlines()]
            return modes, json.loads((run_dir / 'state.json').read_text())['events']

    def test_live_budget_reserved_for_finding(self):
        modes, rows = self.run_with_budget([
            ('grep-first', 'grep TODO$ README.md', 1),
            ('grep-repeat', "/bin/bash -lc 'LC_ALL=C grep TODO$ README.md'", 1),
            ('rg-anchor', 'LANG=C LABEL="two words" rg "TODO$" README.md', 1),
            ('rtk', "/bin/bash -lc 'rtk ls'", 127),
            ('crash', 'grep x file', 139),
        ], budget=1, outputs={'rtk': '/bin/bash: line 1: rtk: command not found\n'})
        self.assertEqual(modes, ['agent', 'live', 'stage'])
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

    def test_rtk_proxy_reserves_live_review_for_failing_child(self):
        modes, rows = self.run_with_budget([
            ('grep', "/bin/bash -lc 'rtk proxy grep TODO README.md'", 1),
            ('grep-repeat', 'grep TODO other.md', 1),
            ('unittest', 'rtk proxy python -m unittest', 1),
            ('retry', ['python', '-m', 'unittest'], 1),
        ], budget=1)
        self.assertEqual(modes, ['agent', 'live', 'stage'])
        by_id = {row['id']: row for row in rows}
        observations = [e for e in rows if e['kind'] == 'observation']
        self.assertEqual([by_id[e['evidence'][0]]['ref'] for e in observations],
                         ['codex:thread:grep'])
        unreviewed, = [e for e in rows if e['kind'] == 'checkpoint-unreviewed']
        self.assertEqual(by_id[unreviewed['evidence'][0]]['ref'], 'codex:thread:retry')
        review, = [e for e in rows if e.get('review_type') == 'live']
        finding = by_id[review['source']]
        self.assertEqual(finding['checkpoint_kind'], 'finding')
        self.assertEqual(by_id[finding['evidence'][0]]['ref'], 'codex:thread:unittest')

    def test_proxy_shell_reserves_only_live_review_for_failed_assertion(self):
        modes, rows = self.run_with_budget([
            ('search', "rtk proxy bash -lc 'grep -q CMEM /dev/null'", 1),
            ('assertion', "rtk proxy bash -lc '! test -d .'", 1),
        ], budget=1)
        self.assertEqual(modes, ['agent', 'live', 'stage'])
        by_id = {row['id']: row for row in rows}
        observation, = [e for e in rows if e['kind'] == 'observation']
        self.assertEqual(by_id[observation['evidence'][0]]['ref'], 'codex:thread:search')
        review, = [e for e in rows if e.get('review_type') == 'live']
        finding = by_id[review['source']]
        self.assertEqual(finding['checkpoint_kind'], 'finding')
        self.assertEqual(by_id[finding['evidence'][0]]['ref'], 'codex:thread:assertion')

    def test_missing_rtk_and_missing_child_share_an_exit_code(self):
        command = 'rtk proxy npm test'
        modes, rows = self.run_with_budget([
            ('helper', command, 127),
            ('child', command, 127),
            ('helper-repeat', 'rtk proxy grep TODO README.md', 127),
        ], budget=1, outputs={
            'helper': 'bash: line 1: rtk: command not found\n',
            'child': 'sh: 1: npm: not found\n',
            'helper-repeat': 'zsh:1: command not found: rtk\n',
        })
        self.assertEqual(modes, ['agent', 'live', 'stage'])
        by_id = {row['id']: row for row in rows}
        observation, = [e for e in rows if e['kind'] == 'observation']
        self.assertEqual(by_id[observation['evidence'][0]]['ref'], 'codex:thread:helper')
        review, = [e for e in rows if e.get('review_type') == 'live']
        finding = by_id[review['source']]
        self.assertEqual(finding['checkpoint_kind'], 'finding')
        self.assertEqual(by_id[finding['evidence'][0]]['ref'], 'codex:thread:child')
        self.assertFalse(any(e.get('ref') == 'codex:thread:helper-repeat' for e in rows))

    def test_failed_negated_assertions_each_reach_live_review(self):
        modes, rows = self.run_with_budget([
            ('directory', '/bin/bash -lc "! test -d ."', 1),
            ('content', '/bin/bash -lc "! grep -q CMEM README.md"', 1),
        ], budget=2)
        self.assertEqual(modes, ['agent', 'live', 'live', 'stage'])
        by_id = {row['id']: row for row in rows}
        reviewed = [by_id[e['source']] for e in rows if e.get('review_type') == 'live']
        self.assertEqual([(e['checkpoint_kind'], by_id[e['evidence'][0]]['ref']) for e in reviewed],
                         [('finding', 'codex:thread:directory'), ('finding', 'codex:thread:content')])

    def test_retried_findings_each_reach_live_review(self):
        modes, rows = self.run_with_budget([
            ('first', 'make check', 2),
            ('retry', "/bin/bash -lc 'CI=1 /usr/bin/make check'", 2),
        ], budget=2)
        self.assertEqual(modes, ['agent', 'live', 'live', 'stage'])
        by_id = {row['id']: row for row in rows}
        reviewed = [by_id[e['source']] for e in rows if e.get('review_type') == 'live']
        self.assertEqual([by_id[e['evidence'][0]]['ref'] for e in reviewed],
                         ['codex:thread:first', 'codex:thread:retry'])
