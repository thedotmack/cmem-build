import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts/cmem_build.py'
SPEC = importlib.util.spec_from_file_location('cmem_build', SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class ArtifactStorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        request, intent = root / 'request.md', root / 'intent.md'
        request.write_text('Write a plan.')
        intent.write_text('- Deliver the plan.\n')
        self.path = runner.init(request, intent, root, 'make-plan', root / 'home')
        self.state = runner.load(self.path)
        runner.prepare(self.path, self.state)

    def finish(self, **fields):
        receipt = {'status': 'complete', 'summary': 'Plan ready.', 'evidence': [
            {'kind': 'document', 'ref': 'fixture', 'description': 'Plan'}]}
        ref = runner.record_result(self.path, self.state, {**receipt, **fields})
        return runner.find_event(self.state, ref)

    def test_exact_limit_and_bytes_survive_reload_and_review(self):
        marker = 'Full artifact text'
        prefix, suffix = ' \t' + marker + '\r\n# Plan\r', '\n \t'
        body = prefix + '🌳' * (400000 - len(prefix) - len(suffix)) + suffix
        event = self.finish(artifact=body, summary='s' * 12000)
        data = body.encode('utf-8')
        self.assertEqual((self.path / event['artifact']).read_bytes(), data)
        self.assertEqual(event['artifact_sha256'], hashlib.sha256(data).hexdigest())
        self.state = runner.load(self.path)
        self.assertNotIn(marker, json.dumps(self.state))
        payload = runner.review_payload(self.path, self.state)
        self.assertEqual(payload.pop('artifact'), body)
        self.assertNotIn(marker, json.dumps(payload))
        runner.apply_review(self.path, self.state, {'decision': 'accept', 'reason': 'Reviewed.', 'assessments': [
            {'intent_id': 'I01', 'status': 'planned', 'evidence_ids': event['evidence'], 'reason': 'Documented.'}]})
        start = runner.prepare(self.path, self.state)
        self.assertNotIn(marker, start['prompt'])
        runner.record_checkpoint(self.path, self.state, {'kind': 'checkpoint', 'summary': 'Checking.'})
        live = runner.review_payload(self.path, self.state)
        self.assertNotIn('artifact', live)
        self.assertNotIn(marker, json.dumps(live))

    def test_invalid_inputs_leave_dispatch_and_files_untouched(self):
        snapshot = runner.load(self.path)
        saved_bytes = (self.path / 'state.json').read_bytes()
        invalid = [
            ({'artifact': 'x' * 400001}, 'artifact.*400000'),
            ({'artifact': 2}, 'artifact.*text'),
            ({'artifact': ''}, 'artifact.*text'),
            ({'artifact': '\r \t\n'}, 'artifact.*text'),
            ({'artifact': '\ud800'}, 'artifact.*UTF-8'),
            ({'artifact': 'A valid plan', 'summary': 'x' * 12001}, 'summary.*12000'),
            ({'artifact': 'A valid plan', 'evidence': []}, 'needs evidence'),
        ]
        for fields, error in invalid:
            with self.subTest(error=error):
                with self.assertRaisesRegex(ValueError, error):
                    self.finish(**fields)
                self.assertEqual(self.state, snapshot)
                self.assertEqual((self.path / 'state.json').read_bytes(), saved_bytes)
                self.assertFalse((self.path / 'artifacts').exists())

    def test_summary_only_receipt_with_omitted_or_null_body(self):
        for fields in [{}, {'artifact': None}]:
            with self.subTest(fields=fields):
                event = self.finish(steering_applied=True, **fields)  # the retry acknowledges the earlier 'Retry.'
                expected = f"# research — complete\n\nPlan ready.\n\nEvidence: {event['evidence'][0]}\n"
                self.assertEqual((self.path / event['artifact']).read_bytes(), expected.encode('utf-8'))
                self.assertNotIn('artifact_sha256', event)
                self.assertNotIn('artifact', runner.review_payload(self.path, runner.load(self.path)))
                runner.apply_review(self.path, self.state, {'decision': 'revise', 'reason': 'Review.', 'message': 'Retry.'})
                runner.prepare(self.path, self.state)

    def test_retry_reviews_only_the_pending_attempt_and_detects_edits(self):
        first = self.finish(artifact='First plan.')
        runner.apply_review(self.path, self.state, {'decision': 'revise', 'reason': 'Review.', 'message': 'Retry.'})
        runner.prepare(self.path, self.state)
        second = self.finish(artifact='Second plan.\r\n')
        (self.path / first['artifact']).write_bytes(b'Old file changed.')
        state = runner.load(self.path)
        self.assertEqual(runner.review_payload(self.path, state)['artifact'], 'Second plan.\r\n')
        (self.path / second['artifact']).write_bytes(b'Second plan.\n')
        with self.assertRaisesRegex(ValueError, 'artifact snapshot changed'):
            runner.review_payload(self.path, state)
        self.assertEqual(runner.load(self.path)['pending']['ref'], second['id'])
