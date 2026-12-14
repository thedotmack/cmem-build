import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_run_id': 'r0', 'status': 'better',
                                  'reason': 'x', 'evidence_ids': []}, 'status must be'),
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
        pi.record(self.ledger, 'skill_revision', source='h', run_id='r1', skill='do', base_sha256='a', new_sha256='b')
        pi.record(self.ledger, 'revision_outcome', source='h', run_id='r2', revision_run_id='r1', status='improved',
                  reason='Fewer revisions.', evidence_ids=['E9'])
        pi.record(self.ledger, 'revision_outcome', source='h', run_id='r3', revision_run_id='other', status='regressed',
                  reason='Unrelated.', evidence_ids=['E2'])
        history = pi.skill_history(self.ledger, 'do')
        self.assertEqual(len(history['proposals']), 1)
        self.assertEqual(len(history['revisions']), 1)
        self.assertEqual([o['run_id'] for o in history['outcomes']], ['r2'])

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


def state_run(path):
    return runner.load(path)['run_id']


if __name__ == '__main__':
    unittest.main()
