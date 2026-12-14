"""A host launch probe for tests: 'launches' a stage agent and a reviewer and records them as Claude-Mem's hooks would.

Modes (FAKE_CLAUDE_MEM_PROBE): ok, fail, no-context, unrecorded (a valid timeline answer but no recorded session), empty (new project),
agent-only (no reviewer launch), shared-session (both launches recorded in one session).
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

json.loads(sys.stdin.read())
mode = os.environ.get('FAKE_CLAUDE_MEM_PROBE', 'ok')
if mode == 'fail':
    print('worker unavailable', file=sys.stderr)
    sys.exit(1)
project = 'proj' if mode != 'empty' else 'new-' + uuid.uuid4().hex[:6]
db = sqlite3.connect(Path(os.environ['CLAUDE_MEM_DATA_DIR']) / 'claude-mem.db')
launches = []
shared = uuid.uuid4().hex
for role, readonly in (('agent', False),) if mode == 'agent-only' else (('agent', False), ('reviewer', True)):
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
print(json.dumps({'type': 'claude-mem-probe', 'launches': launches}))
