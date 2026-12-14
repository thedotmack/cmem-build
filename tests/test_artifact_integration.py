import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fake_codex import fake_codex


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts'
RUNNER = [sys.executable, str(SCRIPTS / 'cmem_build.py')]
ADAPTER = [sys.executable, str(SCRIPTS / 'codex_adapter.py')]


class PlanningArtifactTest(unittest.TestCase):
    def run_plan(self, artifact, endpoint='make-plan'):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        project = root / 'project'
        project.mkdir()
        request = root / 'request.md'
        intent = root / 'intent.md'
        request.write_text('Plan how to handle record separators.', encoding='utf-8')
        intent.write_text('- Produce a plan with a data sample.\n', encoding='utf-8')
        init = subprocess.run(
            RUNNER + ['init', '--cwd', str(project), '--home', str(root / 'store'), '--endpoint', endpoint,
                      '--request', str(request), '--intent', str(intent)],
            text=True, capture_output=True, check=True, timeout=10,
        )
        path = Path(init.stdout.strip())
        artifacts = {'research': 'Research notes.\n', 'make-plan': artifact, 'do': None}
        with fake_codex(root, stage_artifacts=artifacts) as log:
            run = subprocess.run(
                RUNNER + ['run', str(path), '--agent', json.dumps(ADAPTER + ['agent']),
                          '--reviewer', json.dumps(ADAPTER + ['reviewer'])],
                text=True, capture_output=True, timeout=20,
            )
            invocations = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()]
        state = json.loads((path / 'state.json').read_text(encoding='utf-8'))
        return path, run, state, invocations

    def test_long_plan_survives_dispatch_persistence_and_review(self):
        heading = '\n# Implementation plan\r\nVerify the parser against this record-separated sample.\r\n'
        ending = '\r\nEnd of sample.  \r\n'
        # JSONL escapes U+001E as six characters, even when emitting UTF-8.
        sample = ('界\x1e' * 15_000)[:30_000 - len(heading) - len(ending)]
        artifact = heading + sample + ending
        self.assertEqual(len(artifact), 30_000)
        self.assertGreater(len(json.dumps(artifact, ensure_ascii=False)), 100_000)
        path, run, state, invocations = self.run_plan(artifact)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual((report['endpoint'], report['status']), ('make-plan', 'endpoint-reached'))

        dispatches = [e['stage'] for e in state['events'] if e['kind'] == 'dispatch']
        self.assertEqual(dispatches, ['research', 'make-plan'])
        agents = [row for row in invocations if row['mode'] == 'agent']
        self.assertEqual([row['stage'] for row in agents], dispatches)
        for row in agents:
            args = row['argv']
            self.assertEqual(args[args.index('--sandbox') + 1], 'read-only')

        result, = [e for e in state['events'] if e['kind'] == 'stage-result' and e['stage'] == 'make-plan']
        self.assertEqual(result['summary'], 'Synthetic stage completed.')
        saved_bytes = (path / result['artifact']).read_bytes()
        self.assertEqual(saved_bytes, artifact.encode('utf-8'))
        checksum = hashlib.sha256(saved_bytes).hexdigest()
        self.assertEqual(result['artifact_sha256'], checksum)
        payload, = [row['payload'] for row in invocations
                    if row['mode'] == 'stage' and row['payload']['stage'] == 'make-plan']
        self.assertEqual(payload['artifact'], artifact)
        self.assertEqual(payload['event']['id'], result['id'])
        self.assertEqual(payload['event']['artifact_sha256'], checksum)

    def test_consuming_stages_read_accepted_artifacts_from_project(self):
        plan = 'Implement the parser in two phases.\n'
        _, run, state, invocations = self.run_plan(plan, endpoint='do')
        self.assertEqual(run.returncode, 0, run.stderr)
        reads = {row['stage']: row['accepted_artifacts'] for row in invocations if row['mode'] == 'agent'}
        self.assertEqual(reads['make-plan']['research'], 'Research notes.\n')
        self.assertEqual(reads['do']['make-plan'], plan)
        for result in state['results']:
            self.assertFalse(Path(result['artifact']).is_absolute())

    def test_oversize_plan_fails_before_stage_commit(self):
        path, run, state, invocations = self.run_plan('x' * 400_001)
        self.assertNotEqual(run.returncode, 0)
        self.assertRegex(run.stderr, r'artifact.*400,?000')
        failed_dispatch, = [e for e in state['events'] if e['kind'] == 'dispatch' and e['stage'] == 'make-plan']
        self.assertEqual(state['inflight'], failed_dispatch['id'])
        self.assertIsNone(state['pending'])
        self.assertEqual([row['stage'] for row in state['results']], ['research'])
        self.assertFalse(any(e['kind'] in ('stage-result', 'evidence') and e['stage'] == 'make-plan'
                             for e in state['events']))
        research, = [e for e in state['events'] if e['kind'] == 'stage-result']
        self.assertEqual(list((path / 'artifacts').iterdir()), [path / research['artifact']])
        self.assertEqual([row['payload']['stage'] for row in invocations if row['mode'] == 'stage'], ['research'])
