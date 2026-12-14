import claude_mem_fixture  # noqa: F401  (stand-in Claude-Mem for readiness checks)
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import sqlite3

from fake_codex import fake_codex

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/cmem-build/scripts/cmem_build.py'
SPEC = importlib.util.spec_from_file_location('cmem_build_ready', SCRIPT)
runner = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(runner)
FIXTURE = ROOT / 'tests/fixture_adapter.py'
TIMELINE = 'Access Claude-Mem Rules + Tools: ~/.claude-mem/RULES-AND-TOOLS.md\n\n### Dec 14, 2026\nS1 Fixture session'


def launcher(path, context=TIMELINE):
    """A fake claude-mem launcher that answers 'hook <platform> context' like the real hook."""
    path.write_text('#!' + sys.executable + '\nimport json, sys\nassert sys.argv[1:2] == ["hook"] and sys.argv[3] == "context", sys.argv\n'
                    'json.loads(sys.stdin.read())\nprint(json.dumps({"hookSpecificOutput": {"additionalContext": ' + json.dumps(context) + '}}))\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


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
        self.assertLess(state['events'].index(ready[0]), next(i for i, e in enumerate(state['events']) if e['kind'] == 'dispatch'))
        self.assertNotIn('Fixture session', (self.path / 'state.json').read_text())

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

    def test_worker_down_or_probe_without_timeline_blocks_the_run(self):
        self.start()
        self.assert_not_started(self.run_build({'CLAUDE_MEM_WORKER_URL': 'http://127.0.0.1:9'}), 'health check')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'fail'}), 'worker unavailable')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'unrelated'}), 'no Claude-Mem context')
        self.assert_not_started(self.run_build({'FAKE_CLAUDE_MEM_PROBE': 'unavailable'}), 'no Claude-Mem context')
        self.assert_not_started(self.run_build({'CMEM_BUILD_CLAUDE_MEM_PROBE': ''}), 'needs a probe command')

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
        db = sqlite3.connect(data / 'claude-mem.db')
        with db:
            db.executescript('''
                CREATE TABLE user_prompts (id INTEGER PRIMARY KEY, content_session_id TEXT, prompt_text TEXT);
                CREATE TABLE sdk_sessions (id INTEGER PRIMARY KEY, content_session_id TEXT, memory_session_id TEXT, project TEXT);
                CREATE TABLE observations (id INTEGER PRIMARY KEY, memory_session_id TEXT, project TEXT, created_at_epoch INTEGER);
                CREATE TABLE tool_uses (id INTEGER PRIMARY KEY, content_session_id TEXT, project TEXT);
                CREATE TABLE session_summaries (id INTEGER PRIMARY KEY, memory_session_id TEXT, project TEXT, created_at_epoch INTEGER);
                INSERT INTO session_summaries (id, memory_session_id, project, created_at_epoch) VALUES (1, 'old', 'proj', 1), (2, 'old', 'other', 1);''')
        db.close()
        return data

    def codex_check(self, probe='ok', **home):
        env = {'CODEX_HOME': str(self.codex_home(**home)), 'CLAUDE_MEM_DATA_DIR': str(self.claude_mem_data()),
               'FAKE_CLAUDE_MEM_DB': str(self.root / 'claude-mem' / 'claude-mem.db'), 'FAKE_CODEX_PROBE': probe,
               'CMEM_BUILD_CLAUDE_MEM_WAIT': '0'}
        with fake_codex(self.root, **env) as log:
            try:
                return runner.check_claude_mem('codex', self.root)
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
        self.assertEqual([x['role'] for x in ready['launches']], ['agent', 'reviewer'])
        self.assertTrue(all(x['tool_events'] >= 1 for x in ready['launches']))

    def test_claude_code_host_needs_the_enabled_plugin(self):
        config = self.root / 'claude'; config.mkdir()
        bindir = self.root / 'bin'; bindir.mkdir(); launcher(bindir / 'claude-mem')
        env = {'CLAUDE_CONFIG_DIR': str(config), 'PATH': f'{bindir}{os.pathsep}{os.environ["PATH"]}'}
        with patch.dict(os.environ, env):
            with self.assertRaisesRegex(runner.ClaudeMemNotReady, 'plugin is not enabled'):
                runner.check_claude_mem('claude-code', self.root)
            (config / 'settings.json').write_text(json.dumps({'enabledPlugins': {'claude-mem@thedotmack': True}}))
            self.assertEqual(runner.check_claude_mem('claude-code', self.root)['host'], 'claude-code')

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
