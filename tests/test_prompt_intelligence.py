import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prompt_intelligence as pi  # noqa: E402

SCRIPT = ROOT / 'skills/cmem-build/scripts/cmem_build.py'
SPEC = importlib.util.spec_from_file_location('cmem_build_pi', SCRIPT)
runner = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(runner)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / 'nested' / 'ledger.jsonl'

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_query_round_trip(self):
        pi.record(self.ledger, 'intention', source='host', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        row = pi.record(self.ledger, 'verdict', source='host', run_id='r1', stage='do', review_type='stage',
                        decision='accept', reason='Tests pass.', assessments={'I01': {'status': 'verified'}})
        pi.record(self.ledger, 'verdict', source='host', run_id='r2', stage='do', review_type='live',
                  decision='observe', reason='Aligned.', assessments={})
        self.assertEqual(row['schema'], pi.SCHEMA)
        self.assertEqual([r['id'] for r in pi.query(self.ledger, type='verdict', run_id='r1')], [row['id']])
        self.assertEqual(len(pi.query(self.ledger)), 3)
        self.assertEqual(pi.query(self.ledger, type='verdict', limit=1)[0]['run_id'], 'r2')
        self.assertEqual(pi.query(self.ledger, limit=0), [])
        self.assertEqual(pi.query(Path(self.tmp.name) / 'missing.jsonl'), [])
        if os.name == 'posix':
            self.assertEqual(self.ledger.stat().st_mode & 0o777, 0o600)

    def test_validation_rejects_bad_records_without_writing(self):
        cases = [
            ('nope', {'source': 'h', 'run_id': 'r'}, 'Unknown record type'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'intent_version': 1}, 'missing: text'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'maybe',
                         'reason': 'x', 'assessments': {}}, 'decision must be'),
            ('intervention', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'message': 'Fix it.', 'delivery': 'email'}, 'delivery'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'propose', 'reason': 'x', 'evidence_ids': ['E1'],
                                   'pattern': 'p', 'hypothesis': 'h', 'next_test': 't'}, 'proposed revision needs'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': 'v1', 'skill': 'do', 'status': 'better',
                                  'reason': 'x', 'evidence_ids': []}, 'status must be'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': [], 'skill': 'do', 'status': 'improved',
                                  'reason': 'x', 'evidence_ids': []}, 'revision_id must be a nonempty string'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': 'v1', 'skill': 'do', 'status': 'improved',
                                  'reason': 'x', 'evidence_ids': [3]}, 'evidence_ids must be a list of strings'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept',
                         'reason': 'x', 'assessments': []}, 'assessments must be an object'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': 't', 'intent_version': 1, 'id': 'x'}, 'set by the ledger'),
        ]
        for record_type, fields, message in cases:
            with self.subTest(record_type=record_type, message=message):
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.record(self.ledger, record_type, **fields)
        self.assertFalse(self.ledger.exists())

    def test_skill_history_links_revisions_to_outcomes(self):
        common = {'source': 'h', 'reason': 'x', 'evidence_ids': ['E1'], 'pattern': 'p', 'hypothesis': 'h', 'next_test': 't'}
        pi.record(self.ledger, 'learning_proposal', run_id='r1', decision='propose', skill='do', base_sha256='a', new_sha256='b', **common)
        revision = pi.record(self.ledger, 'skill_revision', source='h', run_id='r1', skill='do', base_sha256='a', new_sha256='b')
        # Another host reuses run id r1 for a research revision; its outcome must not attach to 'do'.
        other = pi.record(self.ledger, 'skill_revision', source='other-host', run_id='r1', skill='research', base_sha256='c', new_sha256='d')
        pi.record(self.ledger, 'revision_outcome', source='h', run_id='r2', revision_id=revision['id'], skill='do',
                  status='improved', reason='Fewer revisions.', evidence_ids=['E9'])
        pi.record(self.ledger, 'revision_outcome', source='other-host', run_id='r3', revision_id=other['id'], skill='research',
                  status='regressed', reason='Unrelated.', evidence_ids=['E2'])
        history = pi.skill_history(self.ledger, 'do')
        self.assertEqual(len(history['proposals']), 1)
        self.assertEqual([r['id'] for r in history['revisions']], [revision['id']])
        self.assertEqual([(o['run_id'], o['status']) for o in history['outcomes']], [('r2', 'improved')])

    def test_record_id_writes_once_and_torn_tail_is_dropped(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        first = pi.record(self.ledger, 'intention', record_id='fixed', at='2026-12-14T00:00:00+00:00', **fields)
        again = pi.record(self.ledger, 'intention', record_id='fixed', at='2026-12-14T00:00:00+00:00', **fields)
        self.assertEqual(first, again)
        self.assertEqual(len(pi.query(self.ledger)), 1)
        with self.ledger.open('ab') as f:
            f.write(b'{"schema": 1, "id": "torn"')  # an append interrupted mid-line
        pi.record(self.ledger, 'intention', **fields)
        rows = pi.query(self.ledger)
        self.assertEqual(len(rows), 2)
        self.assertNotIn('torn', [r['id'] for r in rows])

    def test_short_writes_complete_the_line(self):
        real_write = os.write
        with patch.object(pi.ledger.os, 'write', side_effect=lambda fd, data: real_write(fd, bytes(data[:1]))):
            row = pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        self.assertEqual(pi.query(self.ledger), [row])

    @unittest.skipUnless(os.name == 'posix', 'POSIX file modes')
    def test_existing_ledger_is_made_private(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_text('')
        self.ledger.chmod(0o644)
        pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        self.assertEqual(self.ledger.stat().st_mode & 0o777, 0o600)

    def test_cli_record_query_and_skill_path(self):
        env = {**os.environ, 'PYTHONPATH': str(ROOT)}
        cli = [sys.executable, '-m', 'prompt_intelligence', '--ledger', str(self.ledger)]
        body = json.dumps({'source': 'cli', 'run_id': 'r1', 'stage': 'do', 'message': 'Run the tests.', 'delivery': 'sent'})
        p = subprocess.run(cli + ['record', 'intervention', '--input', '-'], input=body, capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = subprocess.run(cli + ['query', '--type', 'intervention'], capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(json.loads(p.stdout)[0]['message'], 'Run the tests.')
        p = subprocess.run(cli + ['record', 'intervention', '--input', '-'], input='[]', capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(p.returncode, 1)
        self.assertIn('one JSON object', p.stderr)
        p = subprocess.run(cli + ['skill-path'], capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(Path(p.stdout.strip()), pi.SKILL_PATH)
        self.assertIn('\nname: prompt-intelligence\n', pi.skill_text())

    def test_package_is_independent_of_cmem_build(self):
        for source in (ROOT / 'prompt_intelligence').glob('*.py'):
            text = source.read_text(encoding='utf-8')
            self.assertNotIn('cmem_build', text, source)
            self.assertNotIn('codex_adapter', text, source)


class RunnerLedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        (self.root / 'request.md').write_text('Create a verified synthetic artifact.')
        (self.root / 'intent.md').write_text('- Deliver the requested artifact.\n- Verify it independently.\n')

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, endpoint='research'):
        path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, endpoint, self.root / 'home')
        return path, runner.load(path)

    def finish_stage(self, path, state, decision='accept'):
        runner.prepare(path, state)
        runner.record_result(path, state, {'status': 'complete', 'summary': 'fixture',
                                           'evidence': [{'kind': 'document', 'ref': 'fixture:result', 'description': 'fixture'}]})
        evidence = runner.find_event(state, state['pending']['ref'])['evidence']
        return runner.apply_review(path, state, {'decision': decision, 'reason': 'fixture review', 'message': 'Cite the source.',
                                                 'assessments': [{'intent_id': i['id'], 'status': 'planned', 'evidence_ids': evidence,
                                                                  'reason': 'fixture'} for i in runner.intents(state)]})

    def test_runner_writes_the_ledger_through_the_package(self):
        path, state = self.start()
        ledger = runner.ledger_path(path)
        self.assertEqual(ledger, (self.root / 'home' / 'prompt-intelligence' / 'ledger.jsonl').resolve())
        self.assertEqual([r['intent_id'] for r in pi.query(ledger, type='intention')], ['I01', 'I02'])
        self.assertEqual(self.finish_stage(path, state, 'revise'), 'Cite the source.')
        verdict = pi.query(ledger, type='verdict')[0]
        self.assertEqual((verdict['source'], verdict['decision'], verdict['stage']), ('cmem-build', 'revise', 'research'))
        self.assertEqual(set(verdict['assessments']), {'I01', 'I02'})
        intervention = pi.query(ledger, type='intervention')[0]
        self.assertEqual((intervention['delivery'], intervention['message']), ('next-attempt', 'Cite the source.'))
        prompt = runner.prepare(path, state)['prompt']
        self.assertIn("prior_results and steering come from this run's Prompt Intelligence ledger", prompt)
        self.assertIn('Session history and observations come from the Claude-Mem timeline in your context.', prompt)

    def test_learning_gets_other_runs_history_and_records_proposal_and_revision(self):
        earlier, state = self.start()
        self.finish_stage(earlier, state)
        skill = runner.read_skill(earlier, 'research', state)
        revised = skill + '\nCite the observed outcome.\n'
        record = runner.record_learning(earlier, state, {
            'decision': 'propose', 'skill': 'research', 'new_text': revised, 'reason': 'Fixture review.',
            'alternative': 'Unknown.', 'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'pillar_check': {'status': 'pass', 'reason': 'Fixture review.'}})
        ledger = runner.ledger_path(earlier)
        proposal = pi.query(ledger, type='learning_proposal')[0]
        self.assertEqual((proposal['skill'], proposal['new_sha256']), ('research', record['new_sha256']))
        skills = Path(self.tmp.name) / 'src'
        (skills / 'research').mkdir(parents=True)
        (skills / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        runner.adopt(earlier, state, skills)
        self.assertEqual(pi.query(ledger, type='skill_revision')[0]['new_sha256'], record['new_sha256'])

        later, state = self.start()
        self.finish_stage(later, state)
        history = runner.learning_payload(later, state)['ledger_history']
        self.assertEqual(list(history), ['research'])
        self.assertEqual([p['run_id'] for p in history['research']['proposals']], [state_run(earlier)])
        self.assertEqual(len(history['research']['revisions']), 1)

    def test_failed_ledger_append_is_replayed_once(self):
        path, state = self.start()
        ledger = runner.ledger_path(path)
        real = pi.record
        calls = []
        def failing(*args, **kwargs):
            calls.append(args[1])
            if args[1] == 'verdict' and calls.count('verdict') == 1:
                raise OSError('disk full')
            return real(*args, **kwargs)
        with patch.object(runner.pi, 'record', side_effect=failing):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.finish_stage(path, state)
        saved = runner.load(path)
        self.assertEqual(saved['status'], 'endpoint-reached')
        self.assertEqual([r['type'] for r in saved['ledger_outbox']], ['verdict'])
        self.assertEqual(pi.query(ledger, type='verdict'), [])
        # The next runner command finishes the queued write; a second flush adds nothing.
        subprocess.run([sys.executable, str(SCRIPT), 'resume', str(path)], capture_output=True, text=True)
        self.assertEqual(len(pi.query(ledger, type='verdict')), 1)
        self.assertEqual(runner.load(path)['ledger_outbox'], [])
        state = runner.load(path)
        state['ledger_outbox'] = saved['ledger_outbox']
        runner.flush_ledger(path, state)
        self.assertEqual(len(pi.query(ledger, type='verdict')), 1)

    def test_outcome_links_to_the_adopted_revision_record(self):
        earlier, state = self.start()
        self.finish_stage(earlier, state)
        skill = runner.read_skill(earlier, 'research', state)
        runner.record_learning(earlier, state, {
            'decision': 'propose', 'skill': 'research', 'new_text': skill + '\nCite the observed outcome.\n', 'reason': 'Fixture.',
            'alternative': 'Unknown.', 'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'pillar_check': {'status': 'pass', 'reason': 'Fixture.'}})
        src = Path(self.tmp.name) / 'src'; (src / 'research').mkdir(parents=True)
        (src / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        runner.adopt(earlier, state, src)
        revision_id = runner.load(earlier)['learning']['revision_record_id']
        later = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', self.root / 'home', earlier)
        state = runner.load(later)
        self.assertEqual(state['previous_learning']['revision_id'], revision_id)
        self.finish_stage(later, state)
        runner.record_learning(later, state, {
            'decision': 'unchanged', 'reason': 'Fixture.', 'alternative': 'Unknown.', 'next_test': 'Repeat.',
            'evidence_ids': [state['results'][0]['result']],
            'prior_assessment': {'status': 'inconclusive', 'reason': 'One run.', 'evidence_ids': []}})
        outcome = pi.query(runner.ledger_path(later), type='revision_outcome')[0]
        self.assertEqual((outcome['revision_id'], outcome['status']), (revision_id, 'inconclusive'))
        self.assertEqual(pi.skill_history(runner.ledger_path(later), 'research')['outcomes'], [outcome])


def state_run(path):
    return runner.load(path)['run_id']


if __name__ == '__main__':
    unittest.main()
