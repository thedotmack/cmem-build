import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'skills/cmem-build/scripts/cmem_build.py'
ADAPTER = ROOT / 'tests/fixture_adapter.py'
MALFORMED_OUTPUTS = [
    ({'stdout_bytes': [255]}, 'utf-8'),
    ({'stdout': '[' * 100_000 + '0' + ']' * 100_000}, 'recursion'),
]


def answer(data):
    return {'stdout': json.dumps(data)}


def assessment(intent, status, refs):
    return {'intent_id': intent, 'status': status, 'evidence_ids': refs, 'reason': 'Fixture assessment.'}


def stage_answer(*rows):
    return answer({'decision': 'accept', 'reason': 'Fixture review.', 'assessments': list(rows)})


class ReviewRecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / 'reviewer script.json'
        self.agent = json.dumps([sys.executable, str(ADAPTER), 'agent'])
        self.reviewer = json.dumps([sys.executable, str(ADAPTER), 'scripted-reviewer', str(self.script)])

    def cli(self, *args, success=True, env=None):
        proc = subprocess.run([sys.executable, RUNNER, *args], capture_output=True, text=True, timeout=15,
                              env={**os.environ, **(env or {})})
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        return proc

    def start(self, endpoint='research'):
        request = self.root / 'request.md'
        intent = self.root / 'intent.md'
        request.write_text('Deliver and verify the fixture.')
        intent.write_text('- Deliver the fixture.\n- Verify the fixture.\n')
        self.path = Path(self.cli('init', '--cwd', self.root, '--request', request, '--intent', intent,
                                  '--endpoint', endpoint, '--home', self.root).stdout.strip())

    def run_build(self, responses, *options, success=True):
        self.script.write_text(json.dumps(responses))
        return self.cli('run', self.path, '--agent', self.agent, '--reviewer', self.reviewer,
                        '--review-timeout', '5', *options, success=success)

    def manual(self, cmd, **data):
        infile = self.root / 'input.json'
        infile.write_text(json.dumps(data))
        return json.loads(self.cli(cmd, self.path, '--input', infile).stdout)

    def calls(self):
        return [json.loads(line) for line in self.script.with_suffix('.jsonl').read_text().splitlines()]

    def state(self):
        return json.loads((self.path / 'state.json').read_text())

    def assert_feedback(self, first_call, error_text):
        calls = self.calls()
        retry = calls[first_call + 1].copy()
        feedback = retry.pop('validation_error')
        self.assertIn(error_text, feedback)
        self.assertEqual(calls[first_call], retry)

    def assert_counts(self, **expected):
        kinds = [event['kind'] for event in self.state()['events']]
        for kind, count in expected.items():
            self.assertEqual(kinds.count(kind.replace('_', '-')), count, kind)

    def test_fresh_make_plan_review_corrects_verified_status(self):
        self.start('make-plan')
        self.run_build([None], '--max-attempts', '1')
        research_evidence = self.state()['results'][0]['evidence']
        wrong_status = stage_answer(assessment('I01', 'verified', research_evidence))
        self.run_build([None, wrong_status, None, None])
        self.assert_feedback(1, 'actual execution proof')
        self.assertEqual([c['type'] for c in self.calls()], ['stage', 'stage', 'stage', 'learning'])
        self.assertEqual(self.state()['status'], 'endpoint-reached')
        self.assert_counts(dispatch=2, stage_result=2, review=2, learning=1, review_rejected=0)

    def test_pending_checkpoint_citation_rejected_then_reloaded_without_redispatch(self):
        self.start()
        self.cli('prepare', self.path)
        checkpoint = self.manual('checkpoint', kind='checkpoint', summary='Work in progress.')['event']
        self.manual('review', decision='observe', reason='Continue.', assessments=[])
        receipt = self.manual('finish', status='complete', summary='Fixture finished.',
                              evidence=[{'kind': 'document', 'ref': 'fixture', 'description': 'Receipt.'}])['event']
        original = self.state()
        evidence = original['events'][-1]['evidence']
        invalid = stage_answer(assessment('I01', 'planned', evidence), assessment('I02', 'planned', [checkpoint]))
        failure = self.run_build([invalid, invalid], success=False)
        self.assert_feedback(0, checkpoint)
        saved = self.state()
        rejected = saved['events'].pop()
        # The run adds its own readiness check; compare everything else.
        saved['events'] = [e for e in saved['events'] if e['kind'] != 'claude-mem-ready']
        original['events'] = [e for e in original['events'] if e['kind'] != 'claude-mem-ready']
        self.assertEqual(saved, original)
        self.assertEqual(rejected['kind'], 'review-rejected')
        self.assertEqual(rejected['source'], receipt)
        self.assertEqual(rejected['review_type'], 'stage')
        self.assertEqual(rejected['reason'], self.calls()[1]['validation_error'])
        self.assertIn(rejected['reason'], failure.stderr)
        retry = shlex.split(failure.stderr.split('Retry with: ')[1])
        self.script.write_text(json.dumps([invalid, invalid, invalid, None, None]))
        self.assertEqual(Path(retry[1]), RUNNER)
        self.cli(*retry[2:])
        self.assert_feedback(2, checkpoint)
        self.assertEqual([call['type'] for call in self.calls()], ['stage'] * 4 + ['learning'])
        self.assertEqual(len(self.state()['results']), 1)
        self.assert_counts(dispatch=1, stage_result=1, review=2, learning=1, review_rejected=1)

    def test_automatic_learning_rejection_and_explicit_learn_recovery(self):
        self.start()
        invalid = answer({'decision': 'unchanged', 'reason': 'Fixture.', 'evidence_ids': ['imaginary']})
        failure = self.run_build([None, invalid, invalid], success=False)
        self.assert_feedback(1, 'imaginary')
        state = self.state()
        rejected = state['events'][-1]
        self.assertEqual((rejected['kind'], rejected['review_type']), ('review-rejected', 'learning'))
        self.assertNotIn('source', rejected)
        self.assertEqual(rejected['reason'], self.calls()[2]['validation_error'])
        self.assertIn(rejected['reason'], failure.stderr)
        self.assertEqual(state['status'], 'endpoint-reached')
        self.assertIsNone(state['learning'])
        self.assertFalse((self.path / 'learning.json').exists())
        retry = shlex.split(failure.stderr.split('Retry with: ')[1])
        self.assertEqual(retry[2:4], ['learn', str(self.path)])
        self.script.write_text(json.dumps([None, invalid, invalid, invalid, None]))
        self.cli(*retry[2:])
        self.assert_feedback(3, 'imaginary')
        self.assertEqual(len(self.calls()), 5)
        self.assert_counts(dispatch=1, stage_result=1, review=1, learning=1, review_rejected=1)
        self.assertEqual(self.state()['results'], state['results'])
        self.assertEqual(json.loads((self.path / 'learning.json').read_text()), self.state()['learning'])

    def test_learning_retry_keeps_a_claude_mem_host_given_on_the_command_line(self):
        self.start()
        flags_only = {'CMEM_BUILD_CLAUDE_MEM_HOST': '', 'CMEM_BUILD_CLAUDE_MEM_PROBE': ''}
        probe = claude_mem_fixture.ENV['CMEM_BUILD_CLAUDE_MEM_PROBE']
        invalid = answer({'decision': 'unchanged', 'reason': 'Fixture.', 'evidence_ids': ['imaginary']})
        self.script.write_text(json.dumps([None, invalid, invalid]))
        failure = self.cli('run', self.path, '--agent', self.agent, '--reviewer', self.reviewer, '--review-timeout', '5',
                           '--claude-mem-host', 'command', '--claude-mem-probe', probe, success=False, env=flags_only)
        retry = shlex.split(failure.stderr.split('Retry with: ')[1])
        self.assertEqual(retry[retry.index('--claude-mem-host') + 1], 'command')
        self.assertEqual(json.loads(retry[retry.index('--claude-mem-probe') + 1]), json.loads(probe))
        self.script.write_text(json.dumps([None, invalid, invalid, None]))
        self.cli(*retry[2:], env=flags_only)
        self.assertEqual(len(self.calls()), 4)
        self.assertIsNotNone(self.state()['learning'])

    def test_malformed_answers_retry_once(self):
        for invalid, error in [
            *MALFORMED_OUTPUTS,
            (answer({'decision': 'blocked', 'reason': '\ud800'}), 'review.reason must be encodable as UTF-8'),
            ({'stdout': '{'}, 'Expecting property name'),
            (answer([]), 'one JSON object'),
            (stage_answer(assessment([], 'planned', [])), 'intent_id'),
        ]:
            with self.subTest(error=error):
                self.start()
                self.script.with_suffix('.jsonl').unlink(missing_ok=True)
                self.run_build([invalid, None, None])
                self.assert_feedback(0, error)
                self.assert_counts(dispatch=1, review=1, learning=1, review_rejected=0)

    def test_repeated_malformed_learning_output_records_rejection(self):
        surrogate = answer({'decision': 'unchanged', 'reason': '\udfff', 'evidence_ids': ['E00001'],
                            'alternative': 'Limited sample.', 'next_test': 'Repeat the run.'})
        for invalid, error in [*MALFORMED_OUTPUTS, (surrogate, 'learning.reason must be encodable as UTF-8')]:
            with self.subTest(error=error):
                self.start()
                self.script.with_suffix('.jsonl').unlink(missing_ok=True)
                failure = self.run_build([None, invalid, invalid], success=False)
                self.assert_feedback(1, error)
                self.assertEqual(len(self.calls()), 3)
                state = self.state()
                rejected = state['events'][-1]
                self.assertEqual((rejected['kind'], rejected['review_type']), ('review-rejected', 'learning'))
                self.assertIn(error, rejected['reason'])
                self.assertIn(rejected['reason'], failure.stderr)
                self.assertIsNone(state['learning'])
                self.assertFalse((self.path / 'learning.json').exists())

    def test_reviewer_transport_failure_preserves_receipt_without_answer_retry(self):
        for invalid, error in [
            ({'exit': 7, 'stdout_bytes': [255]}, 'Reviewer exited 7'),
            ({'delay': 3, 'stdout': '{}'}, 'timed out'),
        ]:
            with self.subTest(error=error):
                self.start()
                self.script.with_suffix('.jsonl').unlink(missing_ok=True)
                failure = self.run_build([invalid], '--review-timeout', '1', success=False)
                self.assertIn(error, failure.stderr)
                self.assertEqual(len(self.calls()), 1)
                self.assertEqual(self.state()['pending']['type'], 'stage')
                self.assert_counts(dispatch=1, review=0, review_rejected=0)

    def test_corrupt_snapshot_fails_before_reviewer_invocation(self):
        self.start()
        self.cli('prepare', self.path)
        self.manual('finish', status='complete', summary='Fixture.',
                    evidence=[{'kind': 'document', 'ref': 'fixture', 'description': 'Receipt.'}])
        next((self.path / 'prompts').glob('*.md')).write_text('changed')
        failure = self.run_build([], success=False)
        self.assertIn('snapshot changed', failure.stderr)
        self.assertFalse(self.script.with_suffix('.jsonl').exists())
        self.assert_counts(dispatch=1, review=0, review_rejected=0)

    def test_learning_rechecks_snapshot_after_reviewer_returns(self):
        self.start()
        self.cli('prepare', self.path)
        self.manual('finish', status='complete', summary='Fixture.',
                    evidence=[{'kind': 'document', 'ref': 'fixture', 'description': 'Receipt.'}])
        refs = self.state()['events'][-1]['evidence']
        self.manual('review', decision='accept', reason='Receipt accepted.',
                    assessments=[assessment(i, 'planned', refs) for i in ('I01', 'I02')])
        response = answer({'decision': 'unchanged', 'reason': 'Reviewed.', 'evidence_ids': refs,
                           'alternative': 'Limited sample.', 'next_test': 'Inspect next run.'})
        response['change_snapshot'] = str(self.path / 'skills' / 'research.md')
        self.script.write_text(json.dumps([response]))
        failure = self.cli('learn', self.path, '--reviewer', self.reviewer, success=False)
        self.assertIn('snapshot changed: research', failure.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertIsNone(self.state()['learning'])
        self.assert_counts(dispatch=1, learning=0, review_rejected=0)
