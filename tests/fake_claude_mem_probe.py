"""A host launch probe for tests: 'launches' a stage agent and a reviewer and records them as Claude-Mem's hooks would.

Modes (FAKE_CLAUDE_MEM_PROBE): ok, fail, no-context, unrecorded (a valid timeline answer but no recorded session), empty (new project),
agent-only (no reviewer launch), shared-session (launches recorded in one session),
ignore-stages (a workspace-write agent and a reviewer whatever the stages),
readonly-string / readonly-missing (the first launch's readonly is "false" / absent). Otherwise it launches what the stages need.
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

stages = json.loads(sys.stdin.read()).get('stages')
mode = os.environ.get('FAKE_CLAUDE_MEM_PROBE', 'ok')
if mode == 'fail':
    print('worker unavailable', file=sys.stderr)
    sys.exit(1)
project = 'proj' if mode != 'empty' else 'new-' + uuid.uuid4().hex[:6]
db = sqlite3.connect(Path(os.environ['CLAUDE_MEM_DATA_DIR']) / 'claude-mem.db')
launches = []
shared = uuid.uuid4().hex
modes = {s in ('research', 'make-plan') for s in stages} if isinstance(stages, list) else {True, False}
roles = [('agent', m) for m in (True, False) if m in modes] + [('reviewer', True)]
if mode == 'agent-only':
    roles = roles[:-1] or [('agent', False)]
elif mode == 'ignore-stages':
    roles = [('agent', False), ('reviewer', True)]
for role, readonly in roles:
    token = 'cmem-build-probe-' + uuid.uuid4().hex[:12]
    session = shared if mode == 'shared-session' else uuid.uuid4().hex
    if mode != 'unrecorded':
        with db:
            db.execute('INSERT INTO user_prompts (content_session_id, prompt_text) VALUES (?, ?)', (session, 'Probe ' + token))
            db.execute('INSERT INTO sdk_sessions (content_session_id, memory_session_id, project) VALUES (?, ?, ?)', (session, 'm' + session, project))
            db.execute('INSERT INTO tool_uses (content_session_id, project) VALUES (?, ?)', (session, project))
    answer = {'context': 'no' if mode == 'no-context' else 'yes', 'project': project, 'first_row_id': '' if mode == 'empty' else '#S1'}
    launches.append({'role': role, 'readonly': readonly, 'token': token, 'answer': answer})
db.close()
if mode == 'readonly-string':
    launches[0]['readonly'] = 'false'
elif mode == 'readonly-missing':
    del launches[0]['readonly']
print(json.dumps({'type': 'claude-mem-probe', 'launches': launches}))
