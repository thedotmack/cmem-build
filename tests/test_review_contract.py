import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from skill_fixtures import crlf_skill_source


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts'


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_script('cmem_build')
adapter = load_script('codex_adapter')
PLANNING_STATUSES = {'unverified', 'planned', 'partial', 'contradicted'}


def capture_prompt(payload):
    with (patch.object(sys, 'argv', ['codex_adapter.py', 'reviewer']),
          patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))),
          patch.object(sys, 'stdout', io.StringIO()),
          patch.object(adapter, 'execute', return_value={}) as execute):
        adapter.main()
    execute.assert_called_once()
    rules, data = execute.call_args.args[0].split('\n', 1)
    return rules, json.loads(data)


class ReviewContractTest(unittest.TestCase):
    def start_run(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        request, intent = root/'request.md', root/'intent.md'
        request.write_text('Produce an artifact.')
        intent.write_text('- Deliver the artifact.\n')
        path = runner.init(request, intent, root, 'do', root/'home')
        return path, runner.load(path)

    def test_all_evidence_ids_survive_history_window(self):
        path, state = self.start_run()
        runner.prepare(path, state)
        rows = [{'kind': 'document', 'ref': f'file-{i}', 'description': 'Report'} for i in range(32)]
        result = runner.record_result(path, state, {'status': 'complete', 'summary': 'Reports', 'evidence': rows})
        payload = runner.review_payload(path, state)
        all_ids = runner.find_event(state, result)['evidence']
        self.assertNotIn(all_ids[0], [e['id'] for e in payload['evidence_and_history']])
        self.assertEqual(payload['valid_evidence_ids'], all_ids)
        self.assertEqual(capture_prompt(payload)[1]['valid_evidence_ids'], all_ids)

    def test_checkpoint_without_evidence(self):
        path, state = self.start_run()
        runner.prepare(path, state)
        checkpoint = runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Initial finding'})
        payload = runner.review_payload(path, state)
        self.assertEqual(payload['event']['id'], checkpoint)
        self.assertEqual(payload['valid_evidence_ids'], [])
        rules, prompt_data = capture_prompt(payload)
        self.assertEqual(prompt_data['valid_evidence_ids'], [])
        self.assertIn('cite only IDs from valid_evidence_ids', rules)
        self.assertIn('Every status except unverified needs evidence', rules)

    def test_stage_statuses_in_payload_and_prompt(self):
        path, state = self.start_run()
        for stage in ('research', 'make-plan', 'do'):
            with self.subTest(stage=stage):
                prompt = runner.prepare(path, state)['prompt']
                instructions, context = prompt.split('# Current build context\n', 1)
                self.assertIn('what this stage must deliver', instructions)
                self.assertEqual(json.JSONDecoder().raw_decode(context)[0]['authorized_endpoint'], 'do')
                runner.record_result(path, state, {'status': 'complete', 'summary': 'Report', 'evidence': [
                    {'kind': 'document', 'ref': stage, 'description': 'Report'}]})
                payload = runner.review_payload(path, state)
                expected = PLANNING_STATUSES | ({'verified'} if stage == 'do' else set())
                self.assertEqual(set(payload['allowed_statuses']), expected)
                rules, prompt_data = capture_prompt(payload)
                self.assertEqual(prompt_data['effective_prompt'], prompt)
                self.assertEqual(set(prompt_data['allowed_statuses']), expected)
                self.assertIn('unavailable during research and make-plan', rules)
                runner.apply_review(path, state, {'decision': 'accept', 'reason': 'Reviewed', 'assessments': [
                    {'intent_id': 'I01', 'status': 'planned', 'evidence_ids': payload['event']['evidence'],
                     'reason': 'Documented'}]})

    def test_learning_preserves_the_requested_stopping_point(self):
        path, state = self.start_run()
        runner.prepare(path, state)
        runner.record_result(path, state, {'status': 'blocked', 'summary': 'Source unavailable.'})
        runner.apply_review(path, state, {'decision': 'blocked', 'reason': 'Missing input.'})
        _, data = capture_prompt(runner.learning_payload(path, state))
        self.assertEqual(data['outcome'], 'blocked')
        self.assertEqual(data['endpoint'], 'do')
        self.assertEqual(data['original_request'].strip(), 'Produce an artifact.')
        self.assertEqual(data['review_skill'], runner.pi.skill_text())

    def test_legacy_review_payloads(self):
        history = [{'id': 'E00001', 'kind': 'evidence'}, {'id': 'E00002', 'kind': 'checkpoint'}]
        for kind, stage in [('live', 'do'), ('stage', 'make-plan')]:
            with self.subTest(kind=kind):
                payload = {'type': kind, 'stage': stage, 'evidence_and_history': history}
                rules, prompt_data = capture_prompt(payload)
                self.assertEqual(prompt_data['valid_evidence_ids'], ['E00001'])
                self.assertIn('cite only IDs from valid_evidence_ids', rules)
                expected = PLANNING_STATUSES | ({'verified'} if stage == 'do' else set())
                self.assertEqual(set(prompt_data['allowed_statuses']), expected)

    def test_pillar_instructions_follow_each_review_contract(self):
        pillars = 'Use the prompt-audit skill for repository text.'
        dispositions = {
            'stage': ('revise or blocked for a pillar violation',),
            'live': ('steer to request a correction for a pillar violation',),
            'learning': ('propose only when the full new_text complies with the pillars',
                         'unchanged if no compliant revision is justified'),
        }
        for kind, phrases in dispositions.items():
            with self.subTest(kind=kind):
                rules, data = capture_prompt({'type': kind, 'stage': 'do', 'pillars': pillars})
                self.assertEqual(data['pillars'], pillars)
                self.assertIn('Check the proposed change against the supplied pillars', rules)
                self.assertIn('Name each violated pillar in reason', rules)
                for phrase in phrases:
                    self.assertIn(phrase, rules)

    def test_native_and_codex_reviewers_receive_the_same_pillar_instructions(self):
        with crlf_skill_source(runner, 'prompt-audit') as source:
            audit = source.read_bytes().decode('utf-8')
            path, state = self.start_run()
        self.assertFalse((Path(state['cwd']) / 'skills/prompt-audit/SKILL.md').exists())
        runner.prepare(path, state)
        runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Missing input.'})
        live = runner.review_payload(path, state)
        runner.apply_review(path, state, {'decision': 'observe', 'reason': 'Awaiting receipt.'})
        runner.record_result(path, state, {'status': 'blocked', 'summary': 'Missing input.'})
        stage = runner.review_payload(path, state)
        runner.apply_review(path, state, {'decision': 'blocked', 'reason': 'Input required.'})
        learning = runner.learning_payload(path, state)
        for payload, words in ((live, ('steer', 'message')), (stage, ('revise', 'message', 'blocked')),
                               (learning, ('full new_text', 'pillar_check', '"pass"', 'unchanged'))):
            with self.subTest(kind=payload['type']):
                instructions = payload['pillar_instructions']
                self.assertIn('Check every proposed change', instructions)
                self.assertIn('Cite each violated pillar in reason', instructions)
                for word in words:
                    self.assertIn(word, instructions)
                rules, data = capture_prompt(payload)
                self.assertIn(instructions, rules)
                self.assertEqual(payload['audit'], audit)
                self.assertEqual(data['audit'], audit)
                self.assertEqual(data['pillars'], (path / 'skills' / 'PILLARS.md').read_bytes().decode())

    def test_live_and_stage_check_audit_snapshot_only_when_pillars_apply(self):
        path, state = self.start_run()
        runner.prepare(path, state)
        runner.record_checkpoint(path, state, {'kind': 'finding', 'summary': 'Missing input.'})
        live = runner.load(path)
        runner.apply_review(path, state, {'decision': 'observe', 'reason': 'Awaiting receipt.'})
        runner.record_result(path, state, {'status': 'blocked', 'summary': 'Missing input.'})
        (path / 'skills/prompt-audit.md').write_text('Changed after init.', encoding='utf-8')
        for pending in (live, state):
            with self.subTest(kind=pending['pending']['type']):
                with self.assertRaisesRegex(ValueError, 'Run skill snapshot changed: prompt-audit'):
                    runner.review_payload(path, pending)
                pending['pillars_sha256'] = None
                self.assertNotIn('audit', runner.review_payload(path, pending))

    def test_missing_stage_rejected_before_codex_when_deriving_statuses(self):
        for kind in ('live', 'stage'):
            payload = {'type': kind, 'valid_evidence_ids': ['E00001']}
            with (self.subTest(kind=kind),
                  patch.object(sys, 'argv', ['codex_adapter.py', 'reviewer']),
                  patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))),
                  patch.object(adapter, 'execute', return_value={}) as execute):
                with self.assertRaisesRegex(KeyError, 'stage'):
                    adapter.main()
                execute.assert_not_called()

    def test_learning_can_cite_blocked_receipt_without_evidence_events(self):
        path, state = self.start_run()
        runner.prepare(path, state)
        receipt = runner.record_result(path, state, {'status': 'blocked', 'summary': 'Missing input.', 'evidence': []})
        runner.apply_review(path, state, {'decision': 'blocked', 'reason': 'Input required.'})
        rules, data = capture_prompt(runner.learning_payload(path, state))
        self.assertFalse(any(event['kind'] == 'evidence' for event in data['history']))
        self.assertIn(receipt, [event['id'] for event in data['history']])
        self.assertIn('event ID from history', rules)
        self.assertNotIn('valid_evidence_ids', rules)
        self.assertNotIn('valid_evidence_ids', data)
        runner.record_learning(path, state, {'decision': 'unchanged', 'reason': 'Input unavailable.',
                                             'evidence_ids': [receipt], 'alternative': 'Input was overlooked.',
                                             'next_test': 'Repeat with the input available.'})
        self.assertEqual(runner.load(path)['learning']['evidence_ids'], [receipt])

    def test_explicit_empty_contract_overrides_history_and_stage_defaults(self):
        payload = {'type': 'live', 'stage': 'do', 'valid_evidence_ids': [], 'allowed_statuses': ['unverified'],
                   'evidence_and_history': [{'id': 'E00001', 'kind': 'evidence'}]}
        _, prompt_data = capture_prompt(payload)
        self.assertEqual(prompt_data['valid_evidence_ids'], [])
        self.assertEqual(prompt_data['allowed_statuses'], ['unverified'])

    def test_legacy_stage_with_sparse_or_missing_history(self):
        sparse = [None, 'note', {}, {'kind': 'evidence'}, {'kind': 'evidence', 'id': 'E00001'}]
        for history, expected in [({}, []), ({'history': None}, []), ({'history': []}, []), ({'history': sparse}, ['E00001'])]:
            with self.subTest(history=history):
                rules, prompt_data = capture_prompt({'type': 'stage', 'stage': 'research', **history})
                self.assertEqual(prompt_data['valid_evidence_ids'], expected)
                self.assertIn('Never invent a result', rules)
