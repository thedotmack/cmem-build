"""A stand-in Claude-Mem for tests: a health endpoint, a database and a launch probe.

Importing this module starts a local health server on a free port, creates a
temporary claude-mem.db and points the runner's readiness check at both through
environment variables, which subprocess runners inherit. The probe stands in for
a host that launches a stage agent and a reviewer: it prints their answers and
records their sessions in the database, as Claude-Mem's hooks would. Everything
lives in a temporary directory that is removed at exit.
"""
import atexit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading

PROBE = Path(__file__).resolve().with_name('fake_claude_mem_probe.py')
SCHEMA = '''
    CREATE TABLE user_prompts (id INTEGER PRIMARY KEY, content_session_id TEXT, prompt_text TEXT);
    CREATE TABLE sdk_sessions (id INTEGER PRIMARY KEY, content_session_id TEXT, memory_session_id TEXT, project TEXT);
    CREATE TABLE observations (id INTEGER PRIMARY KEY, memory_session_id TEXT, project TEXT, created_at_epoch INTEGER);
    CREATE TABLE tool_uses (id INTEGER PRIMARY KEY, content_session_id TEXT, project TEXT);
    CREATE TABLE session_summaries (id INTEGER PRIMARY KEY, memory_session_id TEXT, project TEXT, created_at_epoch INTEGER);
    INSERT INTO session_summaries (id, memory_session_id, project, created_at_epoch) VALUES (1, 'old', 'proj', 1), (2, 'old', 'other', 1);'''


def create_db(path):
    db = sqlite3.connect(path)
    with db:
        db.executescript(SCHEMA)
    db.close()
    return path


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({'status': 'ok', 'version': 'fixture'} if self.path == '/api/health' else {}).encode()
        self.send_response(200 if self.path == '/api/health' else 404)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


ORIGINAL = dict(os.environ)  # for opt-in live tests against the real Claude-Mem
SERVER = ThreadingHTTPServer(('127.0.0.1', 0), Health)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{SERVER.server_address[1]}'
DATA = Path(tempfile.mkdtemp(prefix='fake-claude-mem-'))
atexit.register(shutil.rmtree, DATA, True)
create_db(DATA / 'claude-mem.db')
ENV = {'CLAUDE_MEM_WORKER_URL': URL, 'CLAUDE_MEM_DATA_DIR': str(DATA), 'CMEM_BUILD_CLAUDE_MEM_WAIT': '0',
       'CMEM_BUILD_CLAUDE_MEM_HOST': 'command', 'CMEM_BUILD_CLAUDE_MEM_PROBE': json.dumps([sys.executable, str(PROBE)])}
os.environ.update(ENV)
