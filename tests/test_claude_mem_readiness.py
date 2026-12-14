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

from fake_codex import fake_codex

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/cmem-build/scripts/cmem_build.py'
SPEC = importlib.util.spec_from_file_location('cmem_build_ready', SCRIPT)
runner = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(runner)
FIXTURE = ROOT / 'tests/fixture_adapter.py'


class ReadinessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        (self.root / 'request.md').write_text('Create a verified synthetic artifact.')
        (self.root / 'intent.md').write_text('- Deliver the requested artifact.\n')

    def tearDown(self):
        self.tmp.cleanup()

    def start(self):
        self.path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'research', self.root / 'home')
        return runner.load(self.path)

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60,
                              env={**os.environ, **(env or {})})

    def assert_not_started(self, result, *needles):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('Claude-Mem is not ready', result.stderr)
        self.assertIn('No stage was started', result.stderr)
        for needle in needles:
            self.assertIn(needle, result.stderr)
        state = runner.load(self.path)
        self.assertFalse([e for e in state['events'] if e['kind'] == 'dispatch'])
        self.assertEqual(state['attempt'], 0)

    def run_build(self, env=None):
        return self.cli('run', str(self.path), '--agent', json.dumps([sys.executable, str(FIXTURE), 'agent']),
                        '--reviewer', json.dumps([sys.executable, str(FIXTURE), 'reviewer']),
                        '--timeout', '15', '--review-timeout', '15', env=env)

    def test_run_records_readiness_without_copying_the_timeline(self):
        self.start()
        result = self.run_build()
        self.assertNotIn('Claude-Mem is not ready', result.stderr)
        state = runner.load(self.path)
        ready = [e for e in state['events'] if e['kind'] == 'claude-mem-ready']
        self.assertEqual(len(ready), 1)
        self.assertEqual((ready[0]['host'], ready[0]['timeline'], ready[0]['worker_version']), ('command', 'present', 'fixture'))
        self.assertEqual([(x['role'], x['sandbox'], x['timeline_row'], x['tool_events']) for x in ready[0]['launches']],
                         [('agent', 'read-only', '#S1', 1), ('reviewer', 'read-only', '#S1', 1)])
        self.assertLess(state['events'].index(ready[0]), next(i for i, e in enumerate(state['events']) if e['kind'] == 'dispatch'))
        self.assertNotIn('additionalContext', (self.path / 'state.json').read_text())

    def test_run_and_prepare_fail_loudly_when_no_host_is_named(self):
        self.start()
        env = {k: '' for k in ('CMEM_BUILD_CLAUDE_MEM_HOST',)}
        self.assert_not_started(self.run_build(env), 'host unset', '--claude-mem-host')
        self.assert_not_started(self.cli('prepare', str(self.path), env=env), 'host unset')

    def test_prepare_checks_before_dispatch(self):
        self.start()
        result = self.cli('prepare', str(self.path))
        self.assertEqual(result.returncode, 0, result.stderr)
        state = runner.load(self.path)
        self.assertEqual([e['kind'] for e in state['events']][-2:], ['claude-mem-ready', 'dispatch'])

    def test_worker_down_or_unverified_launch_blocks_the_run(self):
        self.start()
        self.assert_not_started(self.run_build({'CLAUDE_MEM_WORKER_URL': 'http://127.0.0.1:9'}), 'health check')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'fail'}), 'worker unavailable')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'no-context'}), 'agent launch', 'got no Claude-Mem timeline')
        # The hook answered with a valid timeline row, but Claude-Mem never recorded the session.
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'unrecorded'}), 'recorded no session for the agent launch')
        self.assert_not_started(self.run_build({'CMEM_BUILD_CLAUDE_MEM_PROBE': ''}), 'needs a launch probe')
        # A verified agent alone is not enough: the reviewer must be launched and recorded in its own session.
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'agent-only'}), 'verified no read-only reviewer launch')
        # A Research run needs a verified read-only agent; the read-only reviewer does not stand in for it.
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'ignore-stages'}), 'verified no read-only agent launch')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'shared-session'}), 'same recorded Claude-Mem session')
        # The sandbox must be stated as a JSON boolean, never inferred.
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'readonly-string'}), 'readonly (true or false)')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'readonly-missing'}), 'readonly (true or false)')
        self.assertFalse([e for e in runner.load(self.path)['events'] if e['kind'] == 'claude-mem-ready'])

    def test_failed_check_leaves_pending_review_and_learning_uncalled(self):
        self.start()
        self.assertEqual(self.cli('prepare', str(self.path)).returncode, 0)
        receipt = self.root / 'receipt.json'
        receipt.write_text(json.dumps({'status': 'complete', 'summary': 'done', 'evidence': [{'kind': 'document', 'ref': 'r', 'description': 'd'}]}))
        self.assertEqual(self.cli('finish', str(self.path), '--input', str(receipt)).returncode, 0)
        script = self.root / 'reviews.json'; script.write_text(json.dumps([None]))
        reviewer = json.dumps([sys.executable, str(FIXTURE), 'scripted-reviewer', str(script)])
        down = {'CLAUDE_MEM_WORKER_URL': 'http://127.0.0.1:9'}
        result = self.cli('run', str(self.path), '--agent', json.dumps([sys.executable, str(FIXTURE), 'agent']), '--reviewer', reviewer,
                          '--timeout', '15', '--review-timeout', '15', env=down)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Claude-Mem is not ready', result.stderr)
        self.assertFalse(script.with_suffix('.jsonl').exists())  # the reviewer was never called
        state = runner.load(self.path)
        self.assertEqual(state['pending']['type'], 'stage')
        result = self.cli('learn', str(self.path), '--reviewer', reviewer, env=down)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Claude-Mem is not ready', result.stderr)
        self.assertFalse(script.with_suffix('.jsonl').exists())

    def test_learning_on_a_blocked_run_needs_only_a_verified_reviewer(self):
        self.path = runner.init(self.root / 'request.md', self.root / 'intent.md', self.root, 'do', self.root / 'home')
        self.assertEqual(self.cli('prepare', str(self.path)).returncode, 0)
        state = runner.load(self.path)
        runner.record_result(self.path, state, {'status': 'blocked', 'summary': 'Missing input.', 'evidence': []})
        runner.apply_review(self.path, state, {'decision': 'blocked', 'reason': 'Input required.'})
        result = self.cli('learn', str(self.path), '--reviewer', json.dumps([sys.executable, str(FIXTURE), 'reviewer']),
                          env={'FAKE_CLAUDE_MEM_PROBE': 'agent-only'})  # only the reviewer launch is left out
        self.assertIn('verified no read-only reviewer launch', result.stderr)
        result = self.cli('learn', str(self.path), '--reviewer', json.dumps([sys.executable, str(FIXTURE), 'reviewer']))
        self.assertNotIn('Claude-Mem is not ready', result.stderr)
        ready = [e for e in runner.load(self.path)['events'] if e['kind'] == 'claude-mem-ready']
        self.assertEqual([(x['role'], x['sandbox']) for x in ready[-1]['launches']], [('reviewer', 'read-only')])
        with patch.object(runner, 'check_claude_mem', return_value={'host': 'command', 'launches': [], 'timeline': 'present'}) as check:
            runner.require_claude_mem(self.path, runner.load(self.path), 'command', None)
        self.assertEqual(check.call_args.args[3], [])  # a blocked run dispatches no more stages

    def test_new_project_is_ready_with_an_empty_timeline(self):
        with patch.dict(os.environ, {'FAKE_CLAUDE_MEM_PROBE': 'empty'}):
            ready = runner.check_claude_mem('command', self.root, runner.command(os.environ['CMEM_BUILD_CLAUDE_MEM_PROBE']))
        self.assertEqual(ready['timeline'], 'empty-project')

    def codex_home(self, *, observation=True, features=True):
        home = self.root / 'codex'; home.mkdir(exist_ok=True)
        other = {'hooks': [{'type': 'command', 'command': 'notify.sh || true'}]}
        cm = "'/home/u/.local/bin/claude-mem'"
        hooks = {'SessionStart': [other, {'hooks': [{'type': 'command', 'command': f'{cm} hook codex context'}]}],
                 'UserPromptSubmit': [{'hooks': [{'type': 'command', 'command': f'{cm} hook codex session-init'}]}]}
        if observation:
            hooks['PostToolUse'] = [{'hooks': [{'type': 'command', 'command': f'{cm} hook codex observation'}]}]
        (home / 'hooks.json').write_text(json.dumps({'hooks': hooks}))
        (home / 'config.toml').write_text('[features]\nhooks = true\n' if features else '')
        return home

    def claude_mem_data(self):
        data = self.root / 'claude-mem'; data.mkdir(exist_ok=True)
        (data / 'claude-mem.db').unlink(missing_ok=True)
        claude_mem_fixture.create_db(data / 'claude-mem.db')
        return data

    def codex_check(self, probe='ok', stages=('do',), **home):
        env = {'CODEX_HOME': str(self.codex_home(**home)), 'CLAUDE_MEM_DATA_DIR': str(self.claude_mem_data()),
               'FAKE_CLAUDE_MEM_DB': str(self.root / 'claude-mem' / 'claude-mem.db'), 'FAKE_CODEX_PROBE': probe,
               'CMEM_BUILD_CLAUDE_MEM_WAIT': '0'}
        with fake_codex(self.root, **env) as log:
            try:
                return runner.check_claude_mem('codex', self.root, stages=list(stages))
            finally:
                self.launches = [json.loads(line) for line in log.read_text().splitlines() if '"probe"' in line]

    def test_codex_launches_get_the_timeline_and_record_observations(self):
        ready = self.codex_check()
        self.assertEqual([(x['role'], x['sandbox'], x['project'], x['timeline_row'], x['tool_events'], x['observations']) for x in ready['launches']],
                         [('agent', 'workspace-write', 'proj', '#S1', 1, 1), ('reviewer', 'read-only', 'proj', '#S1', 1, 1)])
        self.assertEqual(ready['timeline'], 'present')
        # Each probe is a real adapter launch: codex exec with the stage agent's and the reviewer's sandbox.
        sandboxes = [x['argv'][x['argv'].index('--sandbox') + 1] for x in self.launches]
        self.assertEqual(sandboxes, ['workspace-write', 'read-only'])
        self.assertTrue(all(x['argv'][0] == 'exec' or 'exec' in x['argv'] for x in self.launches))

    def test_codex_check_fails_loudly(self):
        cases = [({'probe': 'no-context'}, 'got no Claude-Mem timeline'), ({'probe': 'no-tool-events'}, 'no tool events'),
                 ({'probe': 'foreign-row'}, 'from project other'), ({'observation': False}, 'hook codex observation'),
                 ({'probe': 'blank-row'}, 'already has memory'),
                 ({'features': False}, 'hooks = true')]
        for options, problem in cases:
            with self.subTest(options=options):
                with self.assertRaisesRegex(runner.ClaudeMemNotReady, problem):
                    self.codex_check(**options)

    def sandboxes(self):
        return [x['argv'][x['argv'].index('--sandbox') + 1] for x in self.launches]

    def test_codex_probe_uses_the_sandboxes_the_run_will_use(self):
        for stages, expected in ((['research'], ['read-only', 'read-only']), (['research', 'make-plan', 'do'], ['read-only', 'workspace-write', 'read-only']),
                                 (['babysit', 'release'], ['workspace-write', 'read-only']), ([], ['read-only'])):
            with self.subTest(stages=stages):
                ready = self.codex_check(stages=stages)
                self.assertEqual(self.sandboxes(), expected)
                self.assertEqual([x['sandbox'] for x in ready['launches']], expected)
                self.assertEqual(ready['launches'][-1]['role'], 'reviewer')

    def test_read_only_agent_without_timeline_blocks_a_research_run(self):
        with self.assertRaisesRegex(runner.ClaudeMemNotReady, 'the agent launch.*got no Claude-Mem timeline'):
            self.codex_check('no-context-first', stages=['research'])
        self.assertEqual(self.sandboxes(), ['read-only', 'read-only'])  # the reviewer launch passed; the read-only agent did not

    def test_codex_check_vouches_only_for_the_bundled_adapter_commands(self):
        self.start()
        adapter = str(runner.ADAPTER)
        bundled = json.dumps([sys.executable, adapter, 'reviewer'])
        other_profile = json.dumps(['env', 'CODEX_HOME=/elsewhere', sys.executable, adapter, 'reviewer'])
        env = {'CMEM_BUILD_CLAUDE_MEM_HOST': 'codex', 'CODEX_HOME': str(self.root / 'nowhere')}
        agent = json.dumps([sys.executable, adapter, 'agent'])
        # The default profile is not even configured here; a wrapper that picks another profile must still be refused first.
        result = self.cli('run', str(self.path), '--agent', agent, '--reviewer', other_profile, env=env)
        self.assertIn('not the bundled Codex adapter', result.stderr)
        self.assertIn('--claude-mem-probe', result.stderr)
        self.assertFalse([e for e in runner.load(self.path)['events'] if e['kind'] in ('dispatch', 'claude-mem-ready')])
        result = self.cli('learn', str(self.path), '--reviewer', other_profile, env=env)
        self.assertIn('not the bundled Codex adapter', result.stderr)
        # The bundled commands get past this gate and reach the real Codex checks (which fail here: no hooks).
        result = self.cli('learn', str(self.path), '--reviewer', bundled, env=env)
        self.assertNotIn('not the bundled Codex adapter', result.stderr)
        self.assertIn('npx claude-mem install --ide codex-cli', result.stderr)
        self.assertTrue(runner.bundled_adapter([sys.executable, adapter, 'agent'], 'agent'))
        # The same interpreter passes under any name (such as python.exe); a different executable named python3 does not.
        same = self.root / 'python.exe'; same.symlink_to(sys.executable)
        other = self.root / 'python3'; other.write_text('#!/bin/sh\nexit 0\n'); other.chmod(0o755)
        self.assertTrue(runner.bundled_adapter([str(same), adapter, 'agent'], 'agent'))
        self.assertFalse(runner.bundled_adapter([str(other), adapter, 'agent'], 'agent'))
        self.assertFalse(runner.bundled_adapter(['./venv/bin/python', adapter, 'agent'], 'agent'))
        # The documented bare 'python3' is looked up on PATH and must be the runner's interpreter.
        bindir = self.root / 'bin'; bindir.mkdir(); (bindir / 'python3').symlink_to(sys.executable)
        with patch.dict(os.environ, {'PATH': str(bindir)}):
            self.assertTrue(runner.bundled_adapter(['python3', adapter, 'agent'], 'agent'))
        with patch.dict(os.environ, {'PATH': str(self.root)}):  # PATH finds the stub python3 instead
            self.assertFalse(runner.bundled_adapter(['python3', adapter, 'agent'], 'agent'))
        # The documented invocation reaches the readiness check (which fails here: no hooks configured).
        documented = json.dumps(['python3', adapter, 'reviewer'])
        with patch.dict(os.environ, {'PATH': str(bindir)}):
            result = self.cli('learn', str(self.path), '--reviewer', documented, env={**env, 'PATH': str(bindir)})
        self.assertNotIn('not the bundled Codex adapter', result.stderr)
        self.assertIn('npx claude-mem install --ide codex-cli', result.stderr)
        self.assertFalse(runner.bundled_adapter(['/another/profile/bin/python3', adapter, 'agent'], 'agent'))
        self.assertFalse(runner.bundled_adapter([sys.executable, adapter, 'agent', '--x'], 'agent'))
        self.assertFalse(runner.bundled_adapter([sys.executable, adapter, 'agent'], 'reviewer'))

    def test_a_finished_reviewed_run_needs_no_probe(self):
        self.start()
        script = self.root / 'reviews.json'; script.write_text(json.dumps([None, None, None]))
        def finish(env=None):
            return self.cli('run', str(self.path), '--agent', json.dumps([sys.executable, str(FIXTURE), 'agent']),
                            '--reviewer', json.dumps([sys.executable, str(FIXTURE), 'scripted-reviewer', str(script)]),
                            '--timeout', '15', '--review-timeout', '15', env=env)
        self.assertEqual(finish().returncode, 0)
        self.assertIsNotNone(runner.load(self.path)['learning'])
        before = len([e for e in runner.load(self.path)['events'] if e['kind'] == 'claude-mem-ready'])
        result = finish({'FAKE_CLAUDE_MEM_PROBE': 'fail'})  # a probe would fail if it ran
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len([e for e in runner.load(self.path)['events'] if e['kind'] == 'claude-mem-ready']), before)

    def test_native_prepare_is_not_vouched_for_by_the_codex_probe(self):
        self.start()
        env = {'CMEM_BUILD_CLAUDE_MEM_HOST': 'codex'}
        result = self.cli('prepare', str(self.path), env=env)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('native subagent', result.stderr)
        self.assertIn('--claude-mem-probe', result.stderr)
        self.assertFalse([e for e in runner.load(self.path)['events'] if e['kind'] in ('dispatch', 'claude-mem-ready')])
        self.assertFalse(runner.bundled_adapter(['python3', 'skills/cmem-build/scripts/codex_adapter.py', 'agent'], 'agent'))

    def test_runner_probes_only_the_remaining_stages(self):
        self.start()
        with patch.object(runner, 'check_claude_mem', return_value={'host': 'command', 'launches': [], 'timeline': 'present'}) as check:
            runner.require_claude_mem(self.path, runner.load(self.path), 'command', None)
        self.assertEqual(check.call_args.args[3], ['research'])

    def test_codex_check_accepts_a_new_project_with_no_timeline_rows(self):
        self.assertEqual(self.codex_check('empty-project')['timeline'], 'empty-project')

    def test_codex_host_without_hooks_file(self):
        with patch.dict(os.environ, {'CODEX_HOME': str(self.root / 'nowhere')}):
            with self.assertRaisesRegex(runner.ClaudeMemNotReady, 'npx claude-mem install --ide codex-cli'):
                runner.check_claude_mem('codex', self.root)

    @unittest.skipUnless(os.environ.get('CMEM_BUILD_LIVE_CLAUDE_MEM') == '1', 'live check: set CMEM_BUILD_LIVE_CLAUDE_MEM=1')
    def test_live_codex_launches_run_claude_mem(self):
        # Uses this machine's real Codex login, hooks and Claude-Mem worker; spends two short Codex sessions.
        live = {k: os.environ[k] for k in ('CMEM_BUILD_LIVE_PATH',) if k in os.environ}
        env = {k: v for k, v in claude_mem_fixture.ORIGINAL.items()}
        with patch.dict(os.environ, env, clear=True):
            if live: os.environ['PATH'] = live['CMEM_BUILD_LIVE_PATH']
            ready = runner.check_claude_mem('codex', ROOT)
        print(json.dumps(ready))
        self.assertEqual([(x['role'], x['sandbox']) for x in ready['launches']],
                         [('agent', 'read-only'), ('agent', 'workspace-write'), ('reviewer', 'read-only')])
        self.assertTrue(all(x['tool_events'] >= 1 for x in ready['launches']))

    def test_claude_code_host_stops_until_launches_can_be_verified(self):
        with self.assertRaisesRegex(runner.ClaudeMemNotReady, 'cannot yet launch Claude Code.*--claude-mem-probe'):
            runner.check_claude_mem('claude-code', self.root)
        self.start()
        self.assert_not_started(self.run_build({'CMEM_BUILD_CLAUDE_MEM_HOST': 'claude-code'}), 'cannot yet launch Claude Code')

    def test_worker_url_comes_from_the_claude_mem_pid_file(self):
        data = self.root / 'cm'; data.mkdir()
        (data / 'worker.pid').write_text(json.dumps({'pid': 1, 'port': 41234}))
        with patch.dict(os.environ, {'CLAUDE_MEM_DATA_DIR': str(data), 'CLAUDE_MEM_WORKER_URL': ''}):
            self.assertEqual(runner.claude_mem_worker_url('codex'), 'http://127.0.0.1:41234')
        with patch.dict(os.environ, {'CLAUDE_MEM_DATA_DIR': str(self.root / 'none'), 'CLAUDE_MEM_WORKER_URL': ''}):
            with self.assertRaisesRegex(runner.ClaudeMemNotReady, 'no running worker'):
                runner.claude_mem_worker_url('codex')


if __name__ == '__main__':
    unittest.main()
