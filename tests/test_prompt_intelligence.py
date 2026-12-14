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
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': ['x'], 'intent_version': 1}, 'text must be nonempty text'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': 'x', 'intent_version': {}}, 'positive integer'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept',
                         'reason': 7, 'assessments': {}}, 'reason must be nonempty text'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'unchanged', 'reason': 'x', 'evidence_ids': ['E1'],
                                   'pattern': 'p', 'hypothesis': ' ', 'next_test': 't'}, 'hypothesis must be nonempty text'),
            ('skill_revision', {'source': 'h', 'run_id': 'r', 'skill': 'do', 'base_sha256': 1, 'new_sha256': 'b'}, 'base_sha256 must be'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'propose', 'reason': 'x', 'evidence_ids': ['E1'], 'pattern': 'p',
                                   'hypothesis': 'h', 'next_test': 't', 'skill': 'do', 'base_sha256': True, 'new_sha256': ['b']}, 'base_sha256 must be'),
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

    def test_retry_returns_the_stored_row_for_any_id(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        for record_id in ('réessai', 'ascii-id'):
            first = pi.record(self.ledger, 'intention', record_id=record_id, at='2026-12-14T00:00:00+00:00', **fields)
            again = pi.record(self.ledger, 'intention', record_id=record_id, at='2026-12-14T09:00:00+00:00', **fields)
            self.assertEqual(again, first)
        self.assertEqual(len(pi.query(self.ledger)), 2)

    def test_query_ignores_an_unfinished_last_line(self):
        row = pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        with self.ledger.open('ab') as f:
            f.write(b'{"schema": 1, "id": "half')
        self.assertEqual(pi.query(self.ledger), [row])

    @unittest.skipUnless(pi.ledger.fcntl, 'POSIX file locks')
    def test_readers_wait_for_a_writer(self):
        import threading
        pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        fd = os.open(self.ledger, os.O_RDWR)
        pi.ledger.fcntl.flock(fd, pi.ledger.fcntl.LOCK_EX)
        done = threading.Event()
        threading.Thread(target=lambda: (pi.query(self.ledger), done.set()), daemon=True).start()
        self.assertFalse(done.wait(0.3))
        pi.ledger.fcntl.flock(fd, pi.ledger.fcntl.LOCK_UN); os.close(fd)
        self.assertTrue(done.wait(5))

    def test_retry_syncs_before_acknowledging(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        real_fsync = os.fsync
        failures = [OSError('sync failed'), OSError('sync failed again')]
        def flaky(fd):
            if failures:
                raise failures.pop(0)
            return real_fsync(fd)
        with patch.object(pi.ledger.os, 'fsync', side_effect=flaky) as fsync:
            for _ in range(2):
                with self.assertRaisesRegex(OSError, 'sync failed'):
                    pi.record(self.ledger, 'intention', record_id='queued-1', **fields)
            row = pi.record(self.ledger, 'intention', record_id='queued-1', **fields)
            self.assertEqual(fsync.call_count, 3)
        self.assertEqual([r['id'] for r in pi.query(self.ledger)], [row['id']])

    def test_windows_lock_is_taken_and_released(self):
        calls = []
        class FakeMsvcrt:
            LK_NBLCK, LK_UNLCK = 'lock', 'unlock'
            @staticmethod
            def locking(fd, mode, size):
                calls.append(mode)
        with patch.object(pi.ledger, 'fcntl', None), patch.object(pi.ledger, 'msvcrt', FakeMsvcrt):
            pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
            self.assertEqual(len(pi.query(self.ledger)), 1)
        self.assertEqual(calls, ['lock', 'unlock', 'lock', 'unlock'])
        # The lock is an OS byte-range lock on an ordinary file, so a dead process leaves nothing to clean up.
        self.assertTrue(Path(str(self.ledger) + '.lock').exists())

    def test_validation_rejects_what_cannot_be_written_as_strict_utf8_json(self):
        cases = [({'reason': 'bad \ud800 text', 'assessments': {}}, 'UTF-8|surrogate|encode'),
                 ({'reason': 'ok', 'assessments': {'I01': {'score': float('nan')}}}, 'JSON'),
                 ({'reason': 'ok', 'assessments': {'I01': {'score': float('inf')}}}, 'JSON')]
        for extra, message in cases:
            fields = {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept', **extra}
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.validate('verdict', fields)
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.record(self.ledger, 'verdict', **fields)
        self.assertFalse(self.ledger.exists() and self.ledger.read_text())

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

    def adopted_run(self, home):
        path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', home)
        state = runner.load(path)
        self.finish_stage(path, state)
        skill = runner.read_skill(path, 'research', state)
        runner.record_learning(path, state, {
            'decision': 'propose', 'skill': 'research', 'new_text': skill + '\nCite the observed outcome.\n', 'reason': 'Fixture.',
            'alternative': 'Unknown.', 'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'pillar_check': {'status': 'pass', 'reason': 'Fixture.'}})
        src = Path(self.tmp.name) / ('src-' + Path(home).name); (src / 'research').mkdir(parents=True)
        (src / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        runner.adopt(path, state, src)
        return path

    def assess_previous(self, earlier, home):
        later = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', home, earlier)
        state = runner.load(later)
        self.finish_stage(later, state)
        runner.record_learning(later, state, {
            'decision': 'unchanged', 'reason': 'Fixture.', 'alternative': 'Unknown.', 'next_test': 'Repeat.',
            'evidence_ids': [state['results'][0]['result']],
            'prior_assessment': {'status': 'inconclusive', 'reason': 'One run.', 'evidence_ids': []}})
        return later, runner.load(later)['previous_learning']['revision_id']

    def test_outcome_joins_its_revision_across_homes_and_for_legacy_runs(self):
        # A previous run under another CMEM_BUILD_HOME: its revision is copied under the same id.
        earlier = self.adopted_run(self.root / 'home-a')
        later, revision_id = self.assess_previous(earlier, self.root / 'home-b')
        self.assertEqual(revision_id, runner.load(earlier)['learning']['revision_record_id'])
        history = pi.skill_history(runner.ledger_path(later), 'research')
        self.assertEqual([r['id'] for r in history['revisions']], [revision_id])
        self.assertEqual([o['revision_id'] for o in history['outcomes']], [revision_id])
        # A pre-ledger run: no revision_record_id and no ledger record, so the adoption is recorded from its learning.
        legacy = self.adopted_run(self.root / 'home-c')
        state = runner.load(legacy); del state['learning']['revision_record_id']; runner.save(legacy, state)
        runner.ledger_path(legacy).unlink()
        later, revision_id = self.assess_previous(legacy, self.root / 'home-c')
        history = pi.skill_history(runner.ledger_path(later), 'research')
        self.assertEqual(history['revisions'][0]['run_id'], state['run_id'])
        self.assertEqual([o['revision_id'] for o in history['outcomes']], [revision_id])

    def test_learning_history_keeps_other_hosts_revisions_with_their_outcomes(self):
        path, state = self.start()
        self.finish_stage(path, state)
        ledger = runner.ledger_path(path)
        mine = pi.record(ledger, 'skill_revision', source='cmem-build', run_id=state['run_id'], skill='research', base_sha256='a', new_sha256='b')
        theirs = pi.record(ledger, 'skill_revision', source='other-host', run_id=state['run_id'], skill='research', base_sha256='c', new_sha256='d')
        for revision in (mine, theirs):
            pi.record(ledger, 'revision_outcome', source=revision['source'], run_id='later', revision_id=revision['id'], skill='research',
                      status='improved', reason='Fixture.', evidence_ids=[])
        history = runner.ledger_history(path, state)['research']
        self.assertEqual([r['id'] for r in history['revisions']], [theirs['id']])
        self.assertEqual([o['revision_id'] for o in history['outcomes']], [theirs['id']])

    def test_native_finish_records_each_live_intervention_disposition(self):
        for acknowledged, deferred, expected in ((True, False, 'applied'), (False, False, 'next-attempt'), (True, True, 'next-attempt')):
            with self.subTest(acknowledged=acknowledged, deferred=deferred):
                path, state = self.start()
                runner.prepare(path, state)
                runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Drift.',
                                                       'evidence': [{'kind': 'observation', 'ref': 'x', 'description': 'Drift.'}]})
                self.assertEqual(runner.apply_review(path, state, {'decision': 'steer', 'reason': 'Drift.', 'message': 'Cite it.',
                                                                   'assessments': []}), 'Cite it.')
                iv = state['steering'][-1]['id']
                runner.record_result(path, state, {'status': 'complete', 'summary': 'done', 'steering_applied': acknowledged,
                                                   'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]},
                                     {iv} if deferred else ())
                rows = [r for r in pi.query(runner.ledger_path(path), type='intervention', run_id=state['run_id'])
                        if r['intervention_event'] == iv]
                self.assertEqual([r['delivery'] for r in rows], ['recorded', expected])

    def cli(self, *args, payload=None):
        if payload is not None:
            body = self.root / 'cli-input.json'
            body.write_text(json.dumps(payload))
            args = args + ('--input', str(body))
        p = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def live_corrections(self, path, count):
        """Checkpoint and steer through the public commands; return the IDs the review responses carry."""
        ids = []
        for n in range(count):
            self.cli('checkpoint', str(path), payload={'kind': 'finding', 'summary': f'Drift {n}.',
                                                       'evidence': [{'kind': 'observation', 'ref': f'x{n}', 'description': 'Drift.'}]})
            out = self.cli('review', str(path), payload={'decision': 'steer', 'reason': f'Drift {n}.', 'message': f'Fix drift {n}.',
                                                         'assessments': []})
            self.assertEqual(out['steering'], f'Fix drift {n}.')
            ids.append(out['intervention_id'])
        return ids

    def test_native_finish_acknowledges_corrections_one_by_one(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        ids = self.live_corrections(path, 2)
        self.assertTrue(all(isinstance(i, str) for i in ids))
        self.cli('checkpoint', str(path), payload={'kind': 'finding', 'summary': 'Fine.'})
        self.assertIsNone(self.cli('review', str(path), payload={'decision': 'observe', 'reason': 'Aligned.', 'assessments': []})['intervention_id'])
        # The host delivered and applied only the first correction, so it lists that ID.
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': [ids[0]],
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
        self.assertEqual(final, {ids[0]: 'applied', ids[1]: 'next-attempt'})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
        with self.assertRaisesRegex(ValueError, 'steering_applied must be'):
            runner.steering_dispositions(state, {'steering_applied': 'yes'})

    def test_native_finish_true_covers_every_live_correction(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        ids = self.live_corrections(path, 2)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': True,
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
        self.assertEqual(final, {i: 'applied' for i in ids})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'complete')

    def test_next_attempt_prompt_carries_only_outstanding_corrections(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        ids = self.live_corrections(path, 5)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': ids[1:],
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        state = runner.load(path)
        evidence = runner.find_event(state, state['pending']['ref'])['evidence']
        self.cli('review', str(path), payload={'decision': 'revise', 'reason': 'Unfinished.', 'message': 'Finish the outstanding correction.',
                                               'assessments': [{'intent_id': i['id'], 'status': 'planned', 'evidence_ids': evidence,
                                                                'reason': 'fixture'} for i in runner.intents(state)]})
        prompt = self.cli('prepare', str(path))['prompt']
        context = json.loads(prompt.split('# Current build context\n', 1)[1].split('\n\nReturn a stage receipt', 1)[0])
        self.assertEqual([s['message'] for s in context['steering']], ['Fix drift 0.', 'Finish the outstanding correction.'])
        self.assertEqual(context['steering'][0]['id'], ids[0])
        self.assertNotIn('applied', context['steering'][0])

    def accept_or_revise(self, path, decision, message=None):
        state = runner.load(path)
        evidence = runner.find_event(state, state['pending']['ref'])['evidence']
        payload = {'decision': decision, 'reason': 'Fixture review.',
                   'assessments': [{'intent_id': i['id'], 'status': 'planned', 'evidence_ids': evidence, 'reason': 'fixture'}
                                   for i in runner.intents(state)]}
        if message: payload['message'] = message
        return self.cli('review', str(path), payload=payload)

    @staticmethod
    def prompt_steering(prompt):
        return json.loads(prompt.split('# Current build context\n', 1)[1].split('\n\nReturn a stage receipt', 1)[0])['steering']

    def test_every_outstanding_correction_reaches_the_next_attempt(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        ids = self.live_corrections(path, 5)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': False,
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        revise = self.accept_or_revise(path, 'revise', 'Finish the outstanding corrections.')['intervention_id']
        steering = self.prompt_steering(self.cli('prepare', str(path))['prompt'])
        self.assertEqual([s['id'] for s in steering], ids + [revise])
        delivered = runner.find_event(runner.load(path), runner.load(path)['inflight'])['steering']
        self.assertEqual(delivered, ids + [revise])

    def test_retry_acknowledges_corrections_its_prompt_carried(self):
        path, _ = self.start('make-plan')
        self.cli('prepare', str(path))
        live = self.live_corrections(path, 2)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': [live[1]],
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        revise = self.accept_or_revise(path, 'revise', 'Address the first drift.')['intervention_id']
        self.assertEqual([s['id'] for s in self.prompt_steering(self.cli('prepare', str(path))['prompt'])], [live[0], revise])
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': [live[0], revise],
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        rows = [(r['intervention_event'], r['delivery']) for r in pi.query(runner.ledger_path(path), type='intervention')]
        self.assertIn((live[0], 'applied'), rows)
        self.assertIn((revise, 'applied'), rows)
        self.assertEqual(sum(1 for r in rows if r[0] == live[0]), 3)  # recorded, next-attempt, applied
        self.accept_or_revise(path, 'accept')
        state = runner.load(path)
        self.assertEqual(runner.current_stage(state), 'make-plan')
        self.assertEqual(self.prompt_steering(self.cli('prepare', str(path))['prompt']), [])

    def test_retry_after_a_failed_save_finishes_adoption_once(self):
        for unrelated in (False, True):
            with self.subTest(unrelated=unrelated):
                root = self.root / ('unrelated' if unrelated else 'retry')
                path, state = self.start()
                self.finish_stage(path, state)
                skill = runner.read_skill(path, 'research', state)
                runner.record_learning(path, state, {
                    'decision': 'propose', 'skill': 'research', 'new_text': skill + '\nCite the observed outcome.\n', 'reason': 'Fixture.',
                    'alternative': 'Unknown.', 'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
                    'evidence_ids': [state['results'][0]['result']], 'pillar_check': {'status': 'pass', 'reason': 'Fixture.'}})
                src = root / 'src'; (src / 'research').mkdir(parents=True)
                target = src / 'research' / 'SKILL.md'
                target.write_text(skill, encoding='utf-8', newline='')
                real_save, calls = runner.save, []
                def flaky(p, s):
                    calls.append(1)
                    if len(calls) == 2:
                        raise OSError('disk full')
                    return real_save(p, s)
                with patch.object(runner, 'save', side_effect=flaky), self.assertRaisesRegex(OSError, 'disk full'):
                    runner.adopt(path, runner.load(path), src)
                self.assertEqual(target.read_text(encoding='utf-8'), skill + '\nCite the observed outcome.\n')
                if unrelated:
                    target.write_text('someone else changed this', encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'Refusing stale proposal'):
                        runner.adopt(path, runner.load(path), src)
                    continue
                runner.adopt(path, runner.load(path), src)
                learning = runner.load(path)['learning']
                self.assertTrue(learning['applied'])
                self.assertNotIn('adoption_pending', learning)
                revisions = pi.query(runner.ledger_path(path), type='skill_revision', run_id=learning.get('run_id') or runner.load(path)['run_id'])
                self.assertEqual([r['id'] for r in revisions], [learning['revision_record_id']])
                with self.assertRaisesRegex(ValueError, 'No unapplied proposal'):
                    runner.adopt(path, runner.load(path), src)

    def test_codex_adapter_acknowledges_only_corrections_its_prompt_carried(self):
        sys.path.insert(0, str(ROOT / 'tests'))
        from fake_codex import fake_codex
        adapter = [sys.executable, str(ROOT / 'skills/cmem-build/scripts/codex_adapter.py')]
        path, _ = self.start()
        change = {'type': 'item.completed', 'item': {'type': 'file_change', 'id': 'f1', 'changes': [{'path': 'notes.md', 'kind': 'add'}]}}
        with fake_codex(self.root, [change], FAKE_CODEX_LIVE_STEER='Cite the source.', FAKE_CODEX_ACK_STEERING='1') as log:
            p = subprocess.run([sys.executable, str(SCRIPT), 'run', str(path), '--agent', json.dumps(adapter + ['agent']),
                                '--reviewer', json.dumps(adapter + ['reviewer']), '--timeout', '60', '--review-timeout', '60'],
                               capture_output=True, text=True, timeout=180)
            carried = [json.loads(line)['carried'] for line in log.read_text(encoding='utf-8').splitlines()
                       if json.loads(line)['mode'] == 'ack']
        self.assertEqual(p.returncode, 0, p.stderr)
        state = runner.load(path)
        kinds = {e['id']: runner.find_event(state, e['review'])['review_type'] for e in state['events'] if e['kind'] == 'intervention'}
        live = [i for i, k in kinds.items() if k == 'live']
        stage = [i for i, k in kinds.items() if k == 'stage']
        self.assertEqual((len(live), len(stage)), (1, 1))
        # Attempt 1 never showed Codex the live correction; attempt 2's prompt carried it and the stage correction.
        self.assertEqual(carried, [[], [live[0], stage[0]]])
        rows = [(r['intervention_event'], r['delivery']) for r in pi.query(runner.ledger_path(path), type='intervention')]
        self.assertEqual([d for i, d in rows if i == live[0]][-2:], ['next-attempt', 'applied'])
        self.assertEqual([d for i, d in rows if i == stage[0]], ['next-attempt', 'applied'])
        self.assertNotIn('never-delivered', [i for i, _ in rows])
        self.assertTrue(all(s.get('applied') for s in state['steering']))
        self.assertEqual(state['status'], 'endpoint-reached')

    def proposal(self, path, state, new_text):
        runner.record_learning(path, state, {
            'decision': 'propose', 'skill': 'research', 'new_text': new_text, 'reason': 'Fixture.',
            'alternative': 'Unknown.', 'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'pillar_check': {'status': 'pass', 'reason': 'Fixture.'}})

    def test_legacy_crlf_adoption_recovers_after_a_failed_save(self):
        path, state = self.start()
        state.pop('pillars_sha256'); runner.save(path, state)  # a run from before pillar snapshots
        self.finish_stage(path, state)
        skill = runner.read_skill(path, 'research', state)
        revised = skill.replace('\n', '\r\n') + 'Cite the observed outcome.\r\n'
        self.proposal(path, state, revised)
        src = self.root / 'src'; (src / 'research').mkdir(parents=True)
        target = src / 'research' / 'SKILL.md'
        target.write_text(skill, encoding='utf-8', newline='')
        real_save, calls = runner.save, []
        def flaky(p, s):
            calls.append(1)
            if len(calls) == 2:
                raise OSError('disk full')
            return real_save(p, s)
        with patch.object(runner, 'save', side_effect=flaky), self.assertRaisesRegex(OSError, 'disk full'):
            runner.adopt(path, runner.load(path), src)
        written = target.read_bytes()
        self.assertEqual(written, runner.load(path)['learning']['after'].encode('utf-8'))
        self.assertIn(b'\r\n', written)
        runner.adopt(path, runner.load(path), src)
        learning = runner.load(path)['learning']
        self.assertTrue(learning['applied'])
        revisions = pi.query(runner.ledger_path(path), type='skill_revision', run_id=runner.load(path)['run_id'])
        self.assertEqual([r['id'] for r in revisions], [learning['revision_record_id']])

    def test_retry_repairs_learning_receipt_after_a_failed_write(self):
        path, state = self.start()
        self.finish_stage(path, state)
        skill = runner.read_skill(path, 'research', state)
        self.proposal(path, state, skill + '\nCite the observed outcome.\n')
        src = self.root / 'src'; (src / 'research').mkdir(parents=True)
        (src / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        real_atomic = runner.atomic
        def failing(p, text):
            if Path(p).name == 'learning.json':
                raise OSError('disk full')
            return real_atomic(p, text)
        with patch.object(runner, 'atomic', side_effect=failing), self.assertRaisesRegex(OSError, 'disk full'):
            runner.adopt(path, runner.load(path), src)
        self.assertFalse(json.loads((path / 'learning.json').read_text(encoding='utf-8'))['applied'])
        other = self.root / 'other'; (other / 'research').mkdir(parents=True)
        (other / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        p = subprocess.run([sys.executable, str(SCRIPT), 'apply', str(path), '--skill-root', str(other), '--approve'], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('Rerun apply with that skill root', p.stderr)
        self.assertFalse(json.loads((path / 'learning.json').read_text(encoding='utf-8'))['applied'])
        p = subprocess.run([sys.executable, str(SCRIPT), 'apply', str(path), '--skill-root', str(src), '--approve'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        receipt = json.loads((path / 'learning.json').read_text(encoding='utf-8'))
        self.assertTrue(receipt['applied'])
        revisions = pi.query(runner.ledger_path(path), type='skill_revision', run_id=runner.load(path)['run_id'])
        self.assertEqual([r['id'] for r in revisions], [receipt['revision_record_id']])
        with self.assertRaisesRegex(ValueError, 'No unapplied proposal'):
            runner.adopt(path, runner.load(path), src)

    def test_unacknowledged_prompt_correction_keeps_the_stage_open(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        revise = self.accept_or_revise(path, 'revise', 'Cite the source.')['intervention_id']
        self.assertEqual(self.cli('prepare', str(path))['steering_ids'], [revise])
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': [],
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
        with self.assertRaisesRegex(ValueError, 'non-complete agent result cannot be accepted'):
            runner.apply_review(path, state, {'decision': 'accept', 'reason': 'Looks done.', 'assessments': []})
        self.assertEqual(runner.load(path)['status'], 'active')
        self.assertEqual([s['id'] for s in runner.outstanding_steering(runner.load(path))], [revise])

    def test_intent_revision_supersedes_a_pending_correction(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        revise = self.accept_or_revise(path, 'revise', 'Include B.')['intervention_id']
        new_intent = self.root / 'intent-v2.md'
        new_intent.write_text('- Deliver the requested artifact without B.\n- Verify it independently.\n')
        p = subprocess.run([sys.executable, str(SCRIPT), 'revise-intent', str(path), '--intent', str(new_intent),
                            '--human-note', 'Exclude B after all.'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        start = self.cli('prepare', str(path))
        self.assertEqual(start['steering_ids'], [])
        self.assertEqual(self.prompt_steering(start['prompt']), [])
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done without B',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'complete')
        self.accept_or_revise(path, 'accept')
        self.assertEqual(runner.load(path)['status'], 'endpoint-reached')
        rows = [r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention') if r['intervention_event'] == revise]
        self.assertEqual(rows, ['next-attempt'])  # preserved, not falsely acknowledged

    def test_intent_revision_supersedes_an_unversioned_legacy_correction(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        self.accept_or_revise(path, 'revise', 'Include B.')
        state = runner.load(path)
        for s in state['steering']:
            s.pop('intent_version')  # the format older runners wrote
        runner.save(path, state)
        new_intent = self.root / 'intent-v2.md'
        new_intent.write_text('- Deliver the requested artifact without B.\n- Verify it independently.\n')
        p = subprocess.run([sys.executable, str(SCRIPT), 'revise-intent', str(path), '--intent', str(new_intent),
                            '--human-note', 'Exclude B after all.'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.cli('prepare', str(path))['steering_ids'], [])
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done without B',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        self.accept_or_revise(path, 'accept')
        self.assertEqual(runner.load(path)['status'], 'endpoint-reached')

    def test_acknowledgment_applies_to_a_retry_dispatched_by_an_older_runner(self):
        path, _ = self.start('make-plan')
        self.cli('prepare', str(path))
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done',
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        revise = self.accept_or_revise(path, 'revise', 'Cite the source.')['intervention_id']
        self.cli('prepare', str(path))
        state = runner.load(path)
        runner.find_event(state, state['inflight']).pop('steering')  # the dispatch format older runners wrote
        for s in state['steering']:
            s.pop('intent_version')
        runner.save(path, state)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'cited', 'steering_applied': True,
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        rows = [r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention') if r['intervention_event'] == revise]
        self.assertEqual(rows, ['next-attempt', 'applied'])
        self.accept_or_revise(path, 'accept')
        self.assertEqual(runner.current_stage(runner.load(path)), 'make-plan')
        self.assertEqual(self.cli('prepare', str(path))['steering_ids'], [])

    def test_receipt_crossing_a_live_correction_acknowledges_only_what_arrived(self):
        reviewer = [sys.executable, str(ROOT / 'tests/fixture_adapter.py'), 'reviewer']
        for mode, expected in (('ids', ['applied', 'next-attempt']), ('true', ['next-attempt', 'next-attempt'])):
            with self.subTest(mode=mode):
                path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'do', self.root / ('home-' + mode))
                state = runner.load(path); state['stage_index'] = runner.STAGES.index('do'); runner.save(path, state)
                agent = [sys.executable, str(ROOT / 'tests/crossing_adapter.py'), mode]
                with patch.object(runner, 'automated_review'):
                    runner.run_agent(path, state, agent, reviewer, 30, 30, 3)
                state = runner.load(path)
                live = [e['id'] for e in state['events'] if e['kind'] == 'intervention']
                self.assertEqual(len(live), 2)
                final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
                self.assertEqual([final[i] for i in live], expected)
                self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
                self.assertIn(live[1], [s['id'] for s in runner.outstanding_steering(state)])

    def test_failed_delivery_survives_a_reload(self):
        path, _ = self.start()
        self.cli('prepare', str(path))
        iv, = self.live_corrections(path, 1)
        state = runner.load(path)
        runner.mark_undelivered(state, iv)  # what run_agent saves when the steer write fails
        runner.save(path, state)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': True,
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
        final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
        self.assertEqual(final[iv], 'next-attempt')

    def adapter_attempt_with_unsent_correction(self, legacy):
        path, state = self.start()
        runner.prepare(path, state, adapter=not legacy)
        runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Drift.',
                                               'evidence': [{'kind': 'observation', 'ref': 'x', 'description': 'Drift.'}]})
        runner.apply_review(path, state, {'decision': 'steer', 'reason': 'Drift.', 'message': 'Cite it.', 'assessments': []})
        iv = state['steering'][-1]['id']
        if legacy:  # an older runner recorded the failed send as an event only
            runner.event(state, 'steering-deferred', stage='research', message='Cite it.')
            state['steering'][-1].pop('intent_version')
            runner.find_event(state, state['inflight']).pop('steering')
            runner.find_event(state, state['inflight']).pop('adapter')
        runner.save(path, state)  # interrupted here: the correction was never sent
        return path, iv

    def test_recovered_finish_keeps_an_unsent_adapter_correction_outstanding(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.tmp.cleanup(); self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
                (self.root / 'request.md').write_text('Create a verified synthetic artifact.')
                (self.root / 'intent.md').write_text('- Deliver the requested artifact.\n- Verify it independently.\n')
                path, iv = self.adapter_attempt_with_unsent_correction(legacy)
                self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': True,
                                                       'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
                state = runner.load(path)
                self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
                final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
                self.assertEqual(final[iv], 'next-attempt')
                self.accept_or_revise(path, 'revise', 'Address the correction.')
                self.assertIn(iv, self.cli('prepare', str(path))['steering_ids'])

    def test_init_holds_the_run_lock_through_its_first_ledger_flush(self):
        real, seen = pi.record, {}
        def paused(ledger, record_type, **kwargs):
            if 'proc' not in seen:
                run_dir = next((self.root / 'home' / 'runs').iterdir())
                seen['proc'] = subprocess.run([sys.executable, str(SCRIPT), 'prepare', str(run_dir)], capture_output=True, text=True)
            return real(ledger, record_type, **kwargs)
        with patch.object(runner.pi, 'record', side_effect=paused):
            path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', self.root / 'home')
        # A command during initialization is refused instead of having its dispatch overwritten.
        self.assertNotEqual(seen['proc'].returncode, 0)
        self.assertIn('Build is locked', seen['proc'].stderr)
        out = self.cli('prepare', str(path))
        state = runner.load(path)
        self.assertEqual(state['inflight'], out['dispatch_id'])
        self.assertIsNotNone(runner.find_event(state, out['dispatch_id']))

    def test_legacy_dispatch_interrupted_before_its_first_send(self):
        path, state = self.start()
        runner.prepare(path, state)
        dispatch = runner.find_event(state, state['inflight'])
        dispatch.pop('adapter'); dispatch.pop('steering')  # an older runner's dispatch: delivery mode unknown
        runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Drift.',
                                               'evidence': [{'kind': 'observation', 'ref': 'x', 'description': 'Drift.'}]})
        runner.apply_review(path, state, {'decision': 'steer', 'reason': 'Drift.', 'message': 'Cite it.', 'assessments': []})
        iv = state['steering'][-1]['id']
        runner.save(path, state)
        self.cli('finish', str(path), payload={'status': 'complete', 'summary': 'done', 'steering_applied': True,
                                               'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]})
        state = runner.load(path)
        self.assertEqual(runner.find_event(state, state['pending']['ref'])['status'], 'continue')
        final = {r['intervention_event']: r['delivery'] for r in pi.query(runner.ledger_path(path), type='intervention')}
        self.assertEqual(final[iv], 'next-attempt')
        self.accept_or_revise(path, 'revise', 'Address the correction.')
        self.assertIn(iv, self.cli('prepare', str(path))['steering_ids'])

    def test_legacy_receipt_repair_verifies_the_skill_root(self):
        path, state = self.start()
        self.finish_stage(path, state)
        skill = runner.read_skill(path, 'research', state)
        self.proposal(path, state, skill + '\nCite the observed outcome.\n')
        src = self.root / 'src'; (src / 'research').mkdir(parents=True)
        (src / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        real_atomic = runner.atomic
        def failing(p, text):
            if Path(p).name == 'learning.json':
                raise OSError('disk full')
            return real_atomic(p, text)
        with patch.object(runner, 'atomic', side_effect=failing), self.assertRaisesRegex(OSError, 'disk full'):
            runner.adopt(path, runner.load(path), src)
        state = runner.load(path); state['learning'].pop('adopted_target'); runner.save(path, state)  # a legacy applied record
        unchanged = self.root / 'unchanged'; (unchanged / 'research').mkdir(parents=True)
        (unchanged / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
        for root in (self.root / 'missing', unchanged):
            with self.subTest(root=root.name), self.assertRaisesRegex(ValueError, 'Cannot verify'):
                runner.adopt(path, runner.load(path), root)
        self.assertFalse(json.loads((path / 'learning.json').read_text(encoding='utf-8'))['applied'])
        runner.adopt(path, runner.load(path), src)
        self.assertTrue(json.loads((path / 'learning.json').read_text(encoding='utf-8'))['applied'])

    def test_codex_adapter_takes_correction_ids_from_the_start_message(self):
        sys.path.insert(0, str(ROOT / 'tests'))
        from fake_codex import fake_codex
        adapter = [sys.executable, str(ROOT / 'skills/cmem-build/scripts/codex_adapter.py'), 'agent']
        context = {'stage': 'research', 'steering': [{'id': 'E00042', 'stage': 'research', 'message': 'Cite it.'}]}
        prompt = ('# Research skill\n\nExample:\n\n# Current build context\n{}\n\n# Current build context\n'
                  + json.dumps(context) + '\n\nReturn a stage receipt.\n')
        start = {'type': 'start', 'run_id': 'r', 'stage': 'research', 'attempt': 2, 'dispatch_id': 'E00043',
                 'cwd': str(self.root), 'prompt': prompt, 'steering_ids': ['E00042']}
        with fake_codex(self.root, FAKE_CODEX_ACK_STEERING='1'):
            p = subprocess.run(adapter, input=json.dumps(start) + '\n', capture_output=True, text=True, timeout=60, cwd=self.root)
        self.assertEqual(p.returncode, 0, p.stderr)
        result = [json.loads(line) for line in p.stdout.splitlines() if json.loads(line).get('type') == 'result'][0]
        self.assertEqual(result['steering_applied'], ['E00042'])  # 'never-delivered' is dropped

    def test_adoption_recovery_is_bound_to_its_skill_root(self):
        path, state = self.start()
        self.finish_stage(path, state)
        skill = runner.read_skill(path, 'research', state)
        self.proposal(path, state, skill + '\nCite the observed outcome.\n')
        roots = []
        for name in ('a', 'b'):
            src = self.root / name; (src / 'research').mkdir(parents=True)
            (src / 'research' / 'SKILL.md').write_text(skill, encoding='utf-8', newline='')
            roots.append(src)
        real_save, calls = runner.save, []
        def flaky(p, s):
            calls.append(1)
            if len(calls) == 2:
                raise OSError('disk full')
            return real_save(p, s)
        with patch.object(runner, 'save', side_effect=flaky), self.assertRaisesRegex(OSError, 'disk full'):
            runner.adopt(path, runner.load(path), roots[0])
        with self.assertRaisesRegex(ValueError, 'adoption into .* is unfinished'):
            runner.adopt(path, runner.load(path), roots[1])
        self.assertEqual((roots[1] / 'research' / 'SKILL.md').read_text(encoding='utf-8'), skill)
        runner.adopt(path, runner.load(path), roots[0])
        learning = runner.load(path)['learning']
        self.assertTrue(learning['applied'])
        self.assertEqual(len(pi.query(runner.ledger_path(path), type='skill_revision', run_id=runner.load(path)['run_id'])), 1)

    def test_outcome_recorded_when_the_assessing_run_predates_revision_ids(self):
        earlier = self.adopted_run(self.root / 'home')
        later = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', self.root / 'home', earlier)
        state = runner.load(later)
        expected = state['previous_learning'].pop('revision_id')
        runner.save(later, state)
        self.finish_stage(later, state)
        runner.record_learning(later, state, {
            'decision': 'unchanged', 'reason': 'Fixture.', 'alternative': 'Unknown.', 'next_test': 'Repeat.',
            'evidence_ids': [state['results'][0]['result']],
            'prior_assessment': {'status': 'inconclusive', 'reason': 'One run.', 'evidence_ids': []}})
        outcome = pi.query(runner.ledger_path(later), type='revision_outcome')
        self.assertEqual([o['revision_id'] for o in outcome], [expected])

    def test_terminal_learning_storage_failures_fail_the_run(self):
        fixture = [sys.executable, str(ROOT / 'tests/fixture_adapter.py')]
        real_review = runner.automated_review
        def failing_append(path, state, reviewer, timeout, kind):
            if kind == 'learning':
                raise pi.LedgerError('append failed')
            return real_review(path, state, reviewer, timeout, kind)
        for target, effect, message in ((runner, {'automated_review': failing_append}, 'append failed'),
                                        (runner.pi, {'skill_history': pi.LedgerError('history unreadable')}, 'history unreadable')):
            with self.subTest(message=message):
                path, _ = self.start()
                name, value = next(iter(effect.items()))
                patcher = patch.object(target, name, value) if callable(value) else patch.object(target, name, side_effect=value)
                with patcher, self.assertRaisesRegex(pi.LedgerError, message):
                    runner.main(['run', str(path), '--agent', json.dumps(fixture + ['agent']), '--reviewer', json.dumps(fixture + ['reviewer']),
                                 '--timeout', '15', '--review-timeout', '15'])
                self.assertFalse([e for e in runner.load(path)['events'] if e['kind'] == 'learning-unavailable'])

    def test_live_review_storage_failure_is_not_masked(self):
        path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'do', self.root / 'home')
        state = runner.load(path); state['stage_index'] = runner.STAGES.index('do'); runner.save(path, state)
        fixture = [sys.executable, str(ROOT / 'tests/fixture_adapter.py')]
        real = pi.record
        def failing(ledger, record_type, **kwargs):
            if record_type == 'verdict' and kwargs.get('review_type') == 'live':
                raise pi.LedgerError('ledger unavailable')
            return real(ledger, record_type, **kwargs)
        with patch.object(runner.pi, 'record', side_effect=failing):
            with self.assertRaisesRegex(pi.LedgerError, 'ledger unavailable'):
                runner.run_agent(path, state, fixture + ['agent'], fixture + ['reviewer'], 30, 30, 3)
        saved = runner.load(path)
        self.assertEqual([(r['type'], r['fields'].get('review_type') or r['fields'].get('delivery')) for r in saved['ledger_outbox']],
                         [('verdict', 'live'), ('intervention', 'recorded')])
        self.assertFalse([e for e in saved['events'] if e['kind'] == 'live-review-unavailable'])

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
