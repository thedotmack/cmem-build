import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fake_codex import fake_codex


ADAPTER = Path(__file__).resolve().parents[1] / 'skills/cmem-build/scripts/codex_adapter.py'


class CodexModelTest(unittest.TestCase):
    def check_invocation(self, mode, config, **environment):
        if mode in ('research', 'do'):
            role = 'agent'
            payload = {'stage': mode, 'prompt': 'Inspect the synthetic fixture.'}
        else:
            role = 'reviewer'
            payload = {'type': mode}
            if mode in ('live', 'stage'):
                payload['stage'] = 'research'

        with tempfile.TemporaryDirectory() as temp, fake_codex(Path(temp), **environment) as log:
            run = subprocess.run(
                [sys.executable, str(ADAPTER), role], cwd=temp, input=json.dumps(payload),
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            row, = [json.loads(line) for line in log.read_text().splitlines()]

        args = row['argv']
        schema = Path(args[args.index('--output-schema') + 1])
        self.assertEqual(schema.name, 'schema.json')
        sandbox = 'workspace-write' if mode == 'do' else 'read-only'
        self.assertEqual(args, [
            *config, 'exec', '--json', '--sandbox', sandbox,
            '--output-schema', str(schema), '--output-last-message', str(schema.with_name('result.json')), '-',
        ])

    def test_unset_preserves_existing_arguments(self):
        for mode in ('do', 'research', 'stage'):
            with self.subTest(mode=mode):
                self.check_invocation(mode, [])

    def test_global_fallback_with_empty_role_override(self):
        for mode in ('do', 'stage'):
            with self.subTest(mode=mode):
                self.check_invocation(
                    mode, ['-c', 'model="global"'],
                    CMEM_CODEX_MODEL='global', CMEM_CODEX_AGENT_MODEL='', CMEM_CODEX_REVIEWER_MODEL='',
                )

    def test_role_models_and_shared_effort(self):
        env = {
            'CMEM_CODEX_MODEL': 'global',
            'CMEM_CODEX_AGENT_MODEL': 'agent "quoted"\\model',
            'CMEM_CODEX_REVIEWER_MODEL': 'reviewer',
            'CMEM_CODEX_REASONING_EFFORT': 'high',
        }
        for mode in ('research', 'live', 'stage', 'learning'):
            with self.subTest(mode=mode):
                model = r'model="agent \"quoted\"\\model"' if mode == 'research' else 'model="reviewer"'
                self.check_invocation(mode, ['-c', model, '-c', 'model_reasoning_effort="high"'], **env)

    def test_effort_without_model(self):
        for mode in ('do', 'learning'):
            with self.subTest(mode=mode):
                self.check_invocation(mode, ['-c', 'model_reasoning_effort="high"'], CMEM_CODEX_REASONING_EFFORT='high')
