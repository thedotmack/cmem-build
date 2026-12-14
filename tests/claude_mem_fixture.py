"""A stand-in Claude-Mem for tests: a health endpoint and a timeline probe.

Importing this module starts a local health server on a free port and points the
runner's readiness check at it through environment variables, which subprocess
runners inherit. It writes nothing anywhere.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading

PROBE = Path(__file__).resolve().with_name('fake_claude_mem_probe.py')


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
ENV = {'CLAUDE_MEM_WORKER_URL': URL, 'CMEM_BUILD_CLAUDE_MEM_HOST': 'command',
       'CMEM_BUILD_CLAUDE_MEM_PROBE': json.dumps([sys.executable, str(PROBE)])}
os.environ.update(ENV)
