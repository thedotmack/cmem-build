import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts'
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    import cmem_build as runner
    import codex_adapter as adapter


class ArtifactProtocolTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        request = self.root / 'request.md'
        intent = self.root / 'intent.md'
        request.write_text('Research and plan the fixture.')
        intent.write_text('- Deliver the requested plan.')
        self.path = runner.init(request, intent, self.root, 'do', self.root / 'home')
        self.state = runner.load(self.path)

    def dispatch(self, program, live_budget=0):
        runner.run_agent(self.path, self.state, [sys.executable, '-c', program],
                         ['unused-reviewer'], timeout=10, review_timeout=10, live_budget=live_budget)

    def test_result_schema_and_read_only_stage_prompts(self):
        self.assertIn('artifact', adapter.RESULT['required'])
        self.assertEqual(set(adapter.RESULT['properties']['artifact']['type']), {'string', 'null'})
        for index, stage in enumerate(('research', 'make-plan', 'do')):
            self.state['stage_index'] = index
            with self.subTest(stage=stage):
                prompt = runner.make_prompt(self.path, self.state)
                if stage == 'do':
                    self.assertNotIn('This stage is read-only.', prompt)
                else:
                    self.assertIn('complete deliverable in the artifact field', prompt)
                    self.assertIn('concise summary', prompt)
                    self.assertIn('This stage is read-only.', prompt)

    def test_fully_escaped_maximum_receipt_fits_transport(self):
        # Each non-BMP character uses two six-character JSON escapes on the wire.
        char = '🌏'
        body = char * 400_000
        evidence = {'kind': char * 80, 'ref': char * 2000, 'description': char * 4000}
        receipt = {'type': 'result', 'status': 'complete', 'summary': char * 12_000,
                   'artifact': body, 'evidence': [evidence] * 40}
        (self.root / 'wire.jsonl').write_text(json.dumps(receipt) + '\n', encoding='ascii')
        with patch.object(runner, 'automated_review') as review:
            self.dispatch("import sys,shutil; sys.stdin.readline(); "
                          "shutil.copyfileobj(open('wire.jsonl','rb'), sys.stdout.buffer)")
        review.assert_called_once()
        event = runner.find_event(self.state, self.state['pending']['ref'])
        self.assertEqual((self.path / event['artifact']).read_bytes(), body.encode())
        self.assertEqual(len(event['evidence']), 40)

    def test_ordinary_event_retains_wire_limit(self):
        # All decoded fields fit their individual limits.
        event = {'type': 'event', 'kind': 'observation', 'summary': '🌏' * 9000}
        (self.root / 'wire.jsonl').write_text(json.dumps(event) + '\n', encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'exceeded maximum size'):
            self.dispatch("import sys; sys.stdin.readline(); print(open('wire.jsonl').read())")
        self.assertFalse(any(row['kind'] == 'observation' for row in self.state['events']))

    def test_unapplied_live_steering_preserves_artifact_and_bounded_summary(self):
        body = '  Research with supporting evidence.\r\n'
        notice = '\nLive correction remains to be addressed at the next safe checkpoint.'
        program = """import json, sys
sys.stdin.readline()
print(json.dumps({'type': 'event', 'kind': 'finding', 'summary': 'Missing source'}), flush=True)
assert json.loads(sys.stdin.readline())['type'] == 'steer'
with open('receipt.json') as receipt:
    print(receipt.read())
"""
        for length in (12_000, 12_000 - len(notice), 12_001):
            with self.subTest(length=length):
                summary = 'x' * length
                receipt = {'type': 'result', 'status': 'complete', 'summary': summary,
                           'artifact': body, 'evidence': [{'kind': 'document', 'ref': 'fixture', 'description': 'Report'}]}
                (self.root / 'receipt.json').write_text(json.dumps(receipt))
                decisions = [{'decision': 'steer', 'reason': 'Missing source.', 'message': 'Find the source.'},
                             {'decision': 'revise', 'reason': 'Steering deferred.', 'message': 'Apply the correction.'}]
                with patch.object(runner, 'invoke', side_effect=decisions):
                    if length > 12_000:
                        with self.assertRaisesRegex(ValueError, 'summary.*12000'):
                            self.dispatch(program, live_budget=1)
                        continue
                    self.dispatch(program, live_budget=1)
                state = runner.load(self.path)
                event = runner.find_event(state, state['results'][-1]['result'])
                self.assertEqual(event['status'], 'continue')
                self.assertEqual(event['summary'], summary if length == 12_000 else summary + notice)
                self.assertEqual((self.path / event['artifact']).read_bytes(), body.encode())
                self.assertEqual(state['steering'][-2]['message'], 'Find the source.')

    def test_unterminated_oversized_line_rejected_before_parsing(self):
        with self.assertRaisesRegex(ValueError, 'exceeded maximum size'):
            self.dispatch("import sys,time; sys.stdin.readline(); "
                          "sys.stdout.write('x' * 8_000_001); sys.stdout.flush(); time.sleep(15)")
