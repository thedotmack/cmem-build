import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from skill_fixtures import crlf_skill_source

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'skills/cmem-build/scripts/cmem_build.py'
SPEC=importlib.util.spec_from_file_location('cmem_build',SCRIPT)
b=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(b)
FIXTURE=ROOT/'tests/fixture_adapter.py'


def legacy_windows_snapshots(path, state):
    del state['pillars_sha256']
    for name in state['skills']:
        snapshot = path / 'skills' / f'{name}.md'
        normalized = snapshot.read_text(encoding='utf-8')
        snapshot.write_bytes(normalized.replace('\n', '\r\n').encode('utf-8'))
        state['skills'][name] = b.digest(normalized)

class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.req=self.root/'request.md';self.req.write_text('Create a verified synthetic artifact.')
        self.intent=self.root/'intent.md';self.intent.write_text('- Deliver the requested artifact.\n- Verify it independently.\n')
    def tearDown(self):self.tmp.cleanup()
    def start(self,endpoint='childhood'):
        self.path=b.init(self.req,self.intent,self.root,endpoint,self.root/'home');return b.load(self.path)
    def stage(self,state,status='complete',kind='document'):
        b.prepare(self.path,state)
        b.record_result(self.path,state,{'status':status,'summary':'fixture','evidence':[{'kind':kind,'ref':'fixture:result','description':'fixture only'}]})
    def review(self,s,decision='accept',status='planned'):
        e=b.find_event(s,s['pending']['ref'])['evidence']
        return {'decision':decision,'reason':'fixture review','message':'Fix the output','assessments':[{'intent_id':i['id'],'status':status,'evidence_ids':e,'reason':'fixture'} for i in b.intents(s)]}
    def test_full_subprocess_build_and_learning(self):
        with crlf_skill_source(b, 'do') as source:
            original = source.read_bytes()
            self.start()
        p=subprocess.run([sys.executable,str(SCRIPT),'run',str(self.path),'--agent',json.dumps([sys.executable,str(FIXTURE),'agent']),'--reviewer',json.dumps([sys.executable,str(FIXTURE),'reviewer']),'--timeout','15','--review-timeout','15'],capture_output=True,text=True,timeout=40)
        self.assertEqual(p.returncode,0,p.stderr)
        r=json.loads(p.stdout);s=b.load(self.path)
        self.assertEqual(r['status'],'endpoint-reached');self.assertEqual(r['verified'],2)
        self.assertEqual(len(s['results']),6)
        self.assertEqual(len(list((self.path/'artifacts').glob('*.md'))),6)
        self.assertEqual(sum(e['kind']=='steering-sent' for e in s['events']),1)
        deliveries=[r['delivery'] for r in b.pi.query(b.ledger_path(self.path),type='intervention') if r.get('intervention_event')==next(e['id'] for e in s['events'] if e['kind']=='intervention' and e.get('review') and b.find_event(s,e['review'])['review_type']=='live')]
        self.assertEqual(deliveries[0],'recorded');self.assertIn(deliveries[-1],('applied','next-attempt'))
        self.assertEqual(b.load(self.path).get('ledger_outbox'),[])
        self.assertEqual(r['learning']['decision'],'propose');self.assertIn('Inspect the requested artifact',r['learning']['after'])
        self.assertFalse(r['learning']['applied'])
        self.assertTrue((self.path/'learning.json').exists())
        with self.assertRaisesRegex(ValueError,'already'):b.record_learning(self.path,s,r['learning'])
        # Adopt into a temporary source checkout only; never modify installed skills.
        root=self.root/'adopt';target=root/'do'/'SKILL.md';target.parent.mkdir(parents=True)
        self.assertEqual(r['learning']['before'].encode('utf-8'), original)
        target.write_bytes(original)
        b.adopt(self.path,s,root);self.assertEqual(target.read_bytes(),r['learning']['after'].encode('utf-8'))
        self.assertTrue(b.load(self.path)['learning']['applied'])
        with self.assertRaises(ValueError):b.adopt(self.path,s,root)
        # Link the next build to its prior revision; here source was not adopted into the installed skills.
        next_path=b.init(self.req,self.intent,self.root,'research',self.root/'home',self.path)
        prior=b.load(next_path)['previous_learning'];self.assertEqual(prior['run_id'],s['run_id']);self.assertFalse(prior['version_matches'])
    def test_plan_endpoint_and_no_false_fulfillment(self):
        s=self.start('make-plan')
        for _ in range(2):
            self.stage(s);b.apply_review(self.path,s,self.review(s))
        self.assertEqual(s['status'],'endpoint-reached');self.assertEqual(b.report(s)['verified'],0)
        with self.assertRaises(ValueError):b.prepare(self.path,s)

    def test_all_reviews_use_pillars_from_run_initialization(self):
        project = self.root / 'project'
        project.mkdir()
        (project / 'PILLARS.md').write_text('Target project pillars.', encoding='utf-8')
        plugin = self.root / 'plugin'
        skills = shutil.copytree(b.SKILLS, plugin / 'skills')
        source = plugin / 'PILLARS.md'
        original = 'Plugin pillars — original.\r\n'
        with patch.object(b, 'SKILLS', skills):
            for scenario in ('edited', 'removed', 'absent at init', 'legacy'):
                with self.subTest(scenario=scenario):
                    source.unlink(missing_ok=True)
                    if scenario != 'absent at init':
                        source.write_bytes(original.encode('utf-8'))
                    path = b.init(self.req, self.intent, project, 'research', self.root / 'home')
                    source.write_text('Later plugin pillars.', encoding='utf-8')
                    if scenario == 'removed':
                        source.unlink()
                    if scenario == 'legacy':
                        (path / 'skills' / 'PILLARS.md').unlink()
                    expected = original if scenario in ('edited', 'removed') else ''
                    state = b.load(path)
                    if scenario == 'legacy':
                        legacy_windows_snapshots(path, state)
                    b.prepare(path, state)
                    b.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Input missing.'})
                    self.assertEqual(b.review_payload(path, state)['pillars'], expected)
                    b.apply_review(path, state, {'decision': 'observe', 'reason': 'Check the input.'})
                    b.record_result(path, state, {'status': 'blocked', 'summary': 'Input unavailable.'})
                    self.assertEqual(b.review_payload(path, state)['pillars'], expected)
                    b.apply_review(path, state, {'decision': 'blocked', 'reason': 'Input required.'})
                    self.assertEqual(b.learning_payload(path, state)['pillars'], expected)

    def test_modified_or_missing_pillars_snapshot_rejected_by_reviewers(self):
        state = self.start('research')
        b.prepare(self.path, state)
        b.record_checkpoint(self.path, state, {'kind': 'finding', 'summary': 'Input missing.'})
        live = b.load(self.path)
        b.apply_review(self.path, state, {'decision': 'observe', 'reason': 'Check the input.'})
        b.record_result(self.path, state, {'status': 'blocked', 'summary': 'Input unavailable.'})
        stage = b.load(self.path)
        b.apply_review(self.path, state, {'decision': 'blocked', 'reason': 'Input required.'})
        snapshot = self.path / 'skills' / 'PILLARS.md'
        snapshot.write_bytes(snapshot.read_bytes() + b'Changed during the run.')
        for damage in ('changed', 'missing'):
            if damage == 'missing':
                snapshot.unlink()
            for pending in (live, stage):
                with self.subTest(kind=pending['pending']['type'], damage=damage), self.assertRaisesRegex(ValueError, 'pillars snapshot ' + damage):
                    b.review_payload(self.path, pending)
            with self.assertRaisesRegex(ValueError, 'pillars snapshot ' + damage):
                b.learning_payload(self.path, state)

    def test_cannot_verify_from_planning(self):
        s=self.start();self.stage(s,kind='test')
        with self.assertRaisesRegex(ValueError,'actual execution'):b.apply_review(self.path,s,self.review(s,status='verified'))
        self.assertEqual(s['stage_index'],0);self.assertIsNotNone(s['pending'])
    def test_cannot_accept_incomplete_or_missing_assessments(self):
        s=self.start();self.stage(s,status='continue')
        with self.assertRaisesRegex(ValueError,'non-complete'):b.apply_review(self.path,s,self.review(s))
        s=self.start();self.stage(s);d=self.review(s);d['assessments'].pop()
        with self.assertRaisesRegex(ValueError,'every current'):b.apply_review(self.path,s,d)
    def test_bad_evidence_ref(self):
        s=self.start();self.stage(s);d=self.review(s);d['assessments'][0]['evidence_ids']=['invented']
        with self.assertRaisesRegex(ValueError,'unknown'):b.apply_review(self.path,s,d)
    def test_review_correction_limit(self):
        for choice in ('steer', 'revise'):
            for length in (1201, 6000, 6001):
                with self.subTest(choice=choice, length=length):
                    state = self.start()
                    if choice == 'steer':
                        b.prepare(self.path, state)
                        b.record_checkpoint(self.path, state, {'kind': 'finding', 'summary': 'fixture'})
                    else:
                        self.stage(state)
                    message = 'x' * length
                    decision = {'decision': choice, 'reason': 'fixture', 'message': message}
                    if length == 6001:
                        before = b.load(self.path)
                        with self.assertRaisesRegex(ValueError, 'review.message.*6000'):
                            b.apply_review(self.path, state, decision)
                        self.assertEqual(state, before)
                        self.assertEqual(b.load(self.path), before)
                    else:
                        self.assertEqual(b.apply_review(self.path, state, decision), message)
                        saved = b.load(self.path)
                        self.assertIsNone(saved['pending'])
                        self.assertEqual(saved['steering'][-1]['message'], message)

    def test_reviewer_timeout_precedence(self):
        env_name = 'CMEM_BUILD_REVIEW_TIMEOUT'
        for cmd in ('run', 'learn'):
            for env, flags, expected in ((None, [], 1200), ('77', [], 77), ('77', ['--review-timeout', '99'], 99)):
                with self.subTest(cmd=cmd, env=env, flags=flags), patch.dict(os.environ):
                    if env is None:
                        os.environ.pop(env_name, None)
                    else:
                        os.environ[env_name] = env
                    state = self.start('research')
                    self.stage(state)
                    args = [cmd, str(self.path), '--reviewer', 'fixture-reviewer', *flags]
                    if cmd == 'learn':
                        b.apply_review(self.path, state, self.review(state))
                    else:
                        args.extend(['--agent', 'fixture-agent'])
                    error = subprocess.TimeoutExpired('fixture-reviewer', expected)
                    # The readiness check runs first; stub it so only the reviewer uses subprocess.run.
                    with patch.object(b, 'check_claude_mem', return_value={'host': 'command'}), \
                            patch.object(b.subprocess, 'run', side_effect=error) as reviewer:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            b.main(args)
                    self.assertEqual(reviewer.call_args.kwargs['timeout'], expected)
    def test_no_receipt_no_completion_and_no_double_dispatch(self):
        s=self.start()
        with self.assertRaises(ValueError):b.record_result(self.path,s,{'status':'complete','summary':'no dispatch','evidence':[]})
        b.prepare(self.path,s)
        with self.assertRaisesRegex(ValueError,'previous dispatch'):b.prepare(self.path,s)
        with self.assertRaisesRegex(ValueError,'needs evidence'):b.record_result(self.path,s,{'status':'complete','summary':'no evidence','evidence':[]})

    def test_queued_receipt_survives_slow_live_reviews(self):
        state = self.start('research')
        events = [{'type': 'event', 'kind': 'checkpoint', 'summary': summary} for summary in ('First', 'Second')]
        events.append({'type': 'result', 'status': 'complete', 'summary': 'Done', 'evidence': [
            {'kind': 'document', 'ref': 'fixture', 'description': 'Report'}]})
        elapsed = 0

        def review(command, payload, cwd, timeout):
            nonlocal elapsed
            if payload['type'] == 'live':
                elapsed += 950
                return {'decision': 'observe', 'reason': 'Continue.'}
            return self.review(state)

        # Run the stdout reader to completion first so all lines arrive at time zero.
        with (patch.object(b.subprocess, 'Popen') as popen,
              patch.object(b.threading.Thread, 'start', b.threading.Thread.run),
              patch.object(b, 'monotonic', side_effect=lambda: elapsed),
              patch.object(b, 'invoke', side_effect=review)):
            proc = popen.return_value
            proc.stdin = io.StringIO()
            proc.stdout = io.StringIO(''.join(json.dumps(event) + '\n' for event in events))
            proc.wait.return_value = 0
            b.run_agent(self.path, state, ['agent'], ['reviewer'], 1800, 1200, 2)
        self.assertEqual(elapsed, 1900)
        saved = b.load(self.path)
        self.assertEqual(saved['status'], 'endpoint-reached')
        self.assertIsNone(saved['inflight'])

    def test_agent_without_receipt_still_times_out(self):
        state = self.start()
        agent = [sys.executable, '-c', 'import time; time.sleep(5)']
        with self.assertRaisesRegex(TimeoutError, 'Stage adapter timed out'):
            b.run_agent(self.path, state, agent, ['reviewer'], 0.05, 1200, 2)
        saved = b.load(self.path)
        self.assertIsNotNone(saved['inflight'])
        self.assertFalse(saved['results'])

    def test_slow_live_review_drains_checkpoints_and_times_out_without_receipt(self):
        state = self.start()
        lines = b.queue.Queue()
        for summary in ('First', 'Second'):
            lines.put((0, json.dumps({'type': 'event', 'kind': 'checkpoint', 'summary': summary})))
        elapsed = 0

        def review(*args):
            nonlocal elapsed
            elapsed += 2
            return {'decision': 'observe', 'reason': 'Continue.'}

        # Both checkpoints arrived at time zero. The agent still has stdout open.
        with (patch.object(b.subprocess, 'Popen'),
              patch.object(b.threading.Thread, 'start'),
              patch.object(b.queue, 'Queue', return_value=lines),
              patch.object(b, 'monotonic', side_effect=lambda: elapsed),
              patch.object(b, 'invoke', side_effect=review) as reviewer):
            with self.assertRaisesRegex(TimeoutError, 'Stage adapter timed out'):
                b.run_agent(self.path, state, ['agent'], ['reviewer'], 1, 1200, 2)
        reviewer.assert_called_once()
        retained = [e['summary'] for e in b.load(self.path)['events'] if e['kind'] == 'checkpoint-unreviewed']
        self.assertEqual(retained, ['Second'])

    def test_intent_revision_retains_history(self):
        s=self.start();old=b.intents(s)[0]['id'];self.intent.write_text('- Deliver the requested artifact.\n- Verify the new behavior.\n')
        b.revise_intent(self.path,s,self.intent,'Human changed second intention')
        self.assertEqual(b.intents(s)[0]['id'],old);self.assertEqual(b.intents(s)[1]['id'],'I03');self.assertEqual(len(s['intent_versions']),2)
    def test_final_unmet_intent_blocks(self):
        s=self.start()
        for stage in b.STAGES:
            self.stage(s,kind='test' if stage not in ('research','make-plan') else 'document')
            b.apply_review(self.path,s,self.review(s,status='planned'))
        self.assertEqual(s['status'],'blocked');self.assertEqual(b.report(s)['verified'],0)
    def test_source_snapshot_integrity(self):
        s=self.start();(self.path/'skills/research.md').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'snapshot changed'):b.prepare(self.path,s)
    def test_stale_proposal_refused(self):
        s=self.start('research');self.stage(s);b.apply_review(self.path,s,self.review(s))
        before=b.read_skill(self.path,'research',s)
        b.record_learning(self.path,s,{'decision':'propose','reason':'fixture','alternative':'unknown','next_test':'next test','skill':'research','new_text':before+'\nNew test.\n','instruction_excerpt':'Use fresh agents','evidence_ids':[s['results'][0]['result']], 'pillar_check':{'status':'pass','reason':'Fixture review.'}})
        root=self.root/'adopt';p=root/'research'/'SKILL.md';p.parent.mkdir(parents=True);p.write_text('changed since run')
        with self.assertRaisesRegex(ValueError,'stale'):b.adopt(self.path,s,root)

    def test_removing_only_final_newline_is_not_a_revision(self):
        state = self.start('research')
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        before = b.read_skill(self.path, 'research', state)
        self.assertTrue(before.endswith('\n'))
        with self.assertRaisesRegex(ValueError, 'change its text'):
            b.record_learning(self.path, state, {
                'decision': 'propose', 'skill': 'research', 'new_text': before[:-1],
                'reason': 'Fixture review.', 'alternative': 'Unknown.', 'next_test': 'Compare outcomes.',
                'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [state['results'][0]['result']],
                'pillar_check': {'status': 'pass', 'reason': 'Fixture review.'}})

    def test_line_ending_conversion_alone_is_not_a_revision(self):
        state = self.start('research')
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        payload = b.learning_payload(self.path, state)
        lf = payload['stage_skills']['research'].replace('\r\n', '\n')
        crlf = lf.replace('\n', '\r\n')
        for before, after in ((lf, crlf), (crlf, lf)):
            with self.subTest(from_crlf=before == crlf):
                payload['stage_skills']['research'] = before
                answer = {'decision': 'propose', 'skill': 'research', 'new_text': after,
                          'reason': 'Fixture review.', 'alternative': 'Unknown.', 'next_test': 'Compare outcomes.',
                          'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [state['results'][0]['result']],
                          'pillar_check': {'status': 'pass', 'reason': 'Fixture review.'}}
                with self.assertRaisesRegex(ValueError, 'change its text'):
                    b.validate_learning(state, answer, payload)

    def test_adopts_cr_only_revision_byte_for_byte(self):
        skills = shutil.copytree(b.SKILLS, self.root / 'skills')
        shutil.copy(b.SKILLS.parent / 'PILLARS.md', self.root)
        target = skills / 'research' / 'SKILL.md'
        original = target.read_text(encoding='utf-8').replace('\n', '\r')
        target.write_bytes(original.encode('utf-8'))
        with patch.object(b, 'SKILLS', skills):
            state = self.start('research')
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        snapshot = b.learning_payload(self.path, state)['stage_skills']['research']
        self.assertEqual(snapshot, original)
        reviewed = snapshot + 'Cite the observed outcome.\r'
        record = b.record_learning(self.path, state, {
            'decision': 'propose', 'skill': 'research', 'new_text': reviewed,
            'reason': 'Fixture review.', 'alternative': 'Unknown.', 'next_test': 'Compare outcomes.',
            'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [state['results'][0]['result']],
            'pillar_check': {'status': 'pass', 'reason': 'Fixture review.'}})
        self.assertEqual(record['pillar_check']['new_sha256'], b.digest(reviewed))
        b.adopt(self.path, b.load(self.path), skills)
        self.assertEqual(target.read_bytes(), reviewed.encode('utf-8'))

    def test_previous_run_recognizes_adopted_crlf_revision(self):
        state = self.start('research')
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        revised = b.read_skill(self.path, 'research', state) + '\nCite the observed outcome.\r\n'
        answer = {'decision': 'propose', 'skill': 'research', 'new_text': revised,
                  'reason': 'Fixture review.', 'alternative': 'Unknown.', 'next_test': 'Compare outcomes.',
                  'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [state['results'][0]['result']],
                  'pillar_check': {'status': 'pass', 'reason': 'Fixture review.'}}
        record = b.record_learning(self.path, state, answer)
        skills = shutil.copytree(b.SKILLS, self.root / 'plugin' / 'skills')
        shutil.copy(b.SKILLS.parent / 'PILLARS.md', skills.parent)
        shutil.copytree(b.SKILLS.parent / 'prompt_intelligence', skills.parent / 'prompt_intelligence')
        b.adopt(self.path, state, skills)
        self.assertEqual(record['pillar_check']['new_sha256'], b.digest(revised))
        self.assertEqual((skills / 'research' / 'SKILL.md').read_bytes(), revised.encode())

        runner = skills / SCRIPT.relative_to(b.SKILLS)
        result = subprocess.run([sys.executable, str(runner), 'init', '--request', str(self.req),
                                 '--intent', str(self.intent), '--cwd', str(self.root), '--endpoint', 'research',
                                 '--home', str(self.root / 'home'), '--previous-run', str(self.path)],
                                check=True, capture_output=True, text=True)
        self.path = Path(result.stdout.strip())
        state = b.load(self.path)
        self.assertTrue(state['previous_learning']['version_matches'])
        # The documented vendoring layout (skills/, prompt_intelligence/, PILLARS.md side by side) snapshots the pillars.
        self.assertEqual(state['pillars_sha256'], b.digest((skills.parent / 'PILLARS.md').read_bytes().decode('utf-8')))
        self.stage(state)
        self.assertTrue(b.review_payload(self.path, state)['effective_prompt'].startswith(revised))
        b.apply_review(self.path, state, self.review(state))
        refs = [state['results'][0]['result']]
        assessment = {'status': 'improved', 'reason': 'The receipt cites the outcome.', 'evidence_ids': refs}
        unchecked = {k: v for k, v in answer.items() if k != 'pillar_check'}
        with self.assertRaisesRegex(ValueError, 'pillar'):
            b.record_learning(self.path, b.load(self.path), {**unchecked, 'evidence_ids': refs, 'prior_assessment': assessment})
        followup = b.record_learning(self.path, state, {**answer, 'decision': 'unchanged',
                                     'evidence_ids': refs, 'prior_assessment': assessment})
        self.assertEqual(followup['prior_assessment']['status'], 'improved')

    def test_previous_run_uses_adopting_runs_newline_contract(self):
        skills = shutil.copytree(b.SKILLS, self.root / 'skills')
        target = skills / 'research' / 'SKILL.md'
        original = target.read_text(encoding='utf-8')
        revised = original + '\nCite the observed outcome.\n'
        with patch.object(b, 'SKILLS', skills):
            for legacy in (True, False):
                target.write_bytes(original.encode('utf-8'))
                prior = self.start('research')
                if legacy:
                    legacy_windows_snapshots(self.path, prior)
                self.stage(prior)
                b.apply_review(self.path, prior, self.review(prior))
                b.record_learning(self.path, prior, {
                    'decision': 'propose', 'skill': 'research', 'new_text': revised,
                    'reason': 'Fixture review.', 'alternative': 'Unknown.', 'next_test': 'Compare outcomes.',
                    'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [prior['results'][0]['result']]})
                b.adopt(self.path, prior, skills)
                crlf = target.read_bytes().replace(b'\n', b'\r\n')
                for edit in (b'', b'Additional instruction.\r\n'):
                    with self.subTest(legacy=legacy, edit=edit):
                        target.write_bytes(crlf + edit)
                        path = b.init(self.req, self.intent, self.root, 'research', self.root / 'home', self.path)
                        self.assertEqual(b.load(path)['previous_learning']['version_matches'], legacy and not edit)

    def test_manual_learning_and_apply_require_a_pass_for_the_exact_text(self):
        state = self.start('research')
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        before = b.read_skill(self.path, 'research', state)
        target = self.root / 'skills' / 'research' / 'SKILL.md'
        target.parent.mkdir(parents=True)
        target.write_bytes(before.encode())
        violating = before + '\nWrite observations directly to Claude-Mem.\n'
        answer = {'decision': 'propose', 'skill': 'research', 'reason': 'Fixture review.',
                  'alternative': 'Limited evidence.', 'next_test': 'Inspect the next run.',
                  'instruction_excerpt': 'Use fresh agents', 'evidence_ids': [state['results'][0]['result']],
                  'new_text': violating}
        review_file = self.root / 'review.json'
        failed = {'status': 'fail', 'reason': 'Pillar 2 reserves observation writes for Claude-Mem.'}
        for check in (None, failed, {'status': 'pass', 'reason': '   '}):
            with self.subTest(check=check):
                if check is not None:
                    answer['pillar_check'] = check
                review_file.write_text(json.dumps(answer))
                proc = subprocess.run([sys.executable, str(SCRIPT), 'learn', str(self.path),
                                       '--input', str(review_file)], capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('pillar_check', proc.stderr)
                self.assertIsNone(b.load(self.path)['learning'])
                self.assertFalse((self.path / 'learning.json').exists())

        check = {'status': 'pass', 'reason': 'The edit asks for evidence and preserves native memory.'}
        reviewed = before + '\nCite the observed outcome.  \n\n'
        record = b.record_learning(self.path, state, {**answer, 'new_text': reviewed, 'pillar_check': check})
        self.assertEqual(record['pillar_check'], {**check, 'new_sha256': b.digest(reviewed)})
        for stored_check in (None, failed, {**check, 'reason': ''}, record['pillar_check']):
            with self.subTest(stored_check=stored_check):
                state['learning'] = {**record, 'after': violating, 'new_sha256': b.digest(violating)}
                if stored_check is None:
                    del state['learning']['pillar_check']
                else:
                    state['learning']['pillar_check'] = stored_check
                with self.assertRaisesRegex(ValueError, 'pillar'):
                    b.adopt(self.path, state, target.parents[1])
                self.assertFalse(state['learning']['applied'])
                self.assertEqual(target.read_bytes(), before.encode())
        state['learning'] = record
        snapshot = self.path / 'skills' / 'PILLARS.md'
        pillars = snapshot.read_bytes()
        snapshot.unlink()
        with self.assertRaisesRegex(ValueError, 'pillars snapshot missing'):
            b.adopt(self.path, state, target.parents[1])
        self.assertEqual(target.read_bytes(), before.encode())
        snapshot.write_bytes(pillars)
        b.adopt(self.path, state, target.parents[1])
        self.assertEqual(target.read_bytes(), reviewed.encode())

    def test_legacy_run_adopts_unchanged_crlf_skill(self):
        state = self.start('research')
        legacy_windows_snapshots(self.path, state)
        self.stage(state)
        dispatch = next(event for event in state['events'] if event['kind'] == 'dispatch')
        prompt = self.path / dispatch['prompt']
        normalized = prompt.read_text(encoding='utf-8')
        self.assertEqual(dispatch['prompt_sha256'], b.digest(normalized))
        prompt.write_bytes(normalized.replace('\n', '\r\n').encode('utf-8'))
        self.assertEqual(b.review_payload(self.path, state)['effective_prompt'], normalized)
        b.apply_review(self.path, state, self.review(state))
        self.assertEqual(b.learning_payload(self.path, state)['effective_prompts'][0]['text'], normalized)
        before = b.read_skill(self.path, 'research', state)
        record = b.record_learning(self.path, state, {
            'decision': 'propose', 'skill': 'research', 'reason': 'Fixture review.', 'alternative': 'Unknown.',
            'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'new_text': before + '\nCite the outcome.'})
        target = self.root / 'skills' / 'research' / 'SKILL.md'
        target.parent.mkdir(parents=True)
        crlf = before.replace('\n', '\r\n').encode('utf-8')
        target.write_bytes(crlf + b'Edited since review.\r\n')
        with self.assertRaisesRegex(ValueError, 'stale proposal'):
            b.adopt(self.path, b.load(self.path), target.parents[1])
        target.write_bytes(crlf)
        b.adopt(self.path, b.load(self.path), target.parents[1])
        self.assertEqual(target.read_bytes(), record['after'].encode('utf-8'))

    def test_run_initialized_without_pillars_checks_exact_base_bytes(self):
        skills = shutil.copytree(b.SKILLS, self.root / 'skills')
        target = skills / 'research' / 'SKILL.md'
        normalized = target.read_text(encoding='utf-8')
        before = normalized.replace('\n', '\r\n').encode('utf-8')
        target.write_bytes(before)
        with patch.object(b, 'SKILLS', skills):
            state = self.start('research')
        self.assertIsNone(state['pillars_sha256'])
        self.stage(state)
        b.apply_review(self.path, state, self.review(state))
        record = b.record_learning(self.path, state, {
            'decision': 'propose', 'skill': 'research', 'reason': 'Fixture review.', 'alternative': 'Unknown.',
            'next_test': 'Compare outcomes.', 'instruction_excerpt': 'Use fresh agents',
            'evidence_ids': [state['results'][0]['result']], 'new_text': normalized + '\nCite the outcome.'})
        target.write_bytes(normalized.encode('utf-8'))
        with self.assertRaisesRegex(ValueError, 'stale proposal'):
            b.adopt(self.path, state, skills)
        target.write_bytes(before)
        b.adopt(self.path, state, skills)
        self.assertEqual(target.read_bytes(), record['after'].encode('utf-8'))

    def test_protected_skill_not_learnable(self):
        s=self.start('research');self.stage(s);b.apply_review(self.path,s,self.review(s))
        with self.assertRaisesRegex(ValueError,'executed stage'):
            b.record_learning(self.path,s,{'decision':'propose','reason':'fixture','alternative':'unknown','next_test':'next','skill':'prompt-intelligence','new_text':'bad','evidence_ids':[s['results'][0]['result']]})
    def test_run_lock_and_status(self):
        s=self.start()
        with b.lock(self.path):
            with self.assertRaisesRegex(ValueError,'locked'):
                with b.lock(self.path):pass
            p=subprocess.run([sys.executable,str(SCRIPT),'status',str(self.path)],capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
    def test_make_plan_wording(self):
        skill = (ROOT / 'skills' / 'make-plan' / 'SKILL.md').read_text(encoding='utf-8')
        wording = ' '.join(skill.split())
        self.assertIn('For a dated milestone, work backward from its cutoff', wording)
        self.assertIn('so required checks and decisions fit the time remaining', wording)
        self.assertIn('State a provisional assumption when an open choice allows work to proceed', wording)
        self.assertIn('Present a brief Goal, Now, Idea, Steps and Not now summary', wording)
        self.assertIn('Link to the complete plan in the final response', wording)
        self.assertIn('or include it there in full if no accessible artifact is available', wording)

    def test_plugin_manifest_skill_names(self):
        m=json.loads((ROOT/'.claude-plugin/plugin.json').read_text());self.assertEqual(m['name'],'cmem-build')
        self.assertRegex(m['version'], r'\A(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}\Z')
        pyproject = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
        try:
            import tomllib
        except ModuleNotFoundError:  # Python 3.10
            project = pyproject.split('[project]', 1)[1].split('\n[', 1)[0]
            version = re.search(r"""(?m)^[ \t]*version[ \t]*=[ \t]*["']([^"'\n]+)["']""", project)
            self.assertIsNotNone(version, 'missing [project].version in pyproject.toml')
            project_version = version.group(1)
        else:
            project_version = tomllib.loads(pyproject)['project']['version']
        self.assertEqual(project_version, m['version'])
        for name in ['cmem-build','idea','intent',*b.STAGES,'prompt-intelligence','prompt-designer','prompt-audit']:
            self.assertIn('\nname: '+name+'\n',b.skill_source(name).read_text())
        self.assertFalse((ROOT/'skills'/'prompt-intelligence').exists())
        self.assertEqual(b.skill_source('prompt-intelligence'),ROOT/'prompt_intelligence/skills/prompt-intelligence/SKILL.md')
        self.assertIn('./prompt_intelligence/skills/',m['skills'])

if __name__=='__main__':unittest.main()
