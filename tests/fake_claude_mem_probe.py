"""Prints the SessionStart context a Claude-Mem host hook would return."""
import json
import os
import sys

request = json.loads(sys.stdin.read())
assert request['hook_event_name'] == 'SessionStart'
mode = os.environ.get('FAKE_CLAUDE_MEM_PROBE', 'timeline')
if mode == 'fail':
    print('worker unavailable', file=sys.stderr)
    sys.exit(1)
context = {'timeline': 'Access Claude-Mem Rules + Tools: ~/.claude-mem/RULES-AND-TOOLS.md\n\n### Dec 14, 2026\nS1 Fixture session',
           'empty': '# claude-mem status\n\nThis project has no memory yet. This session will seed it.',
           'unrelated': 'Some other hook output', 'unavailable': 'Claude-Mem unavailable'}[mode]
print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': context}}))
