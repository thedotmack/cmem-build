"""Synthetic adapter whose receipt crosses a second live correction in transit."""
import json
import sys


def emit(o):
    print(json.dumps(o), flush=True)


start = json.loads(sys.stdin.readline())
finding = {'type': 'event', 'kind': 'finding', 'evidence': [{'kind': 'observation', 'ref': 'fixture', 'description': 'Drift.'}]}
emit({**finding, 'summary': 'First drift.'})
first = json.loads(sys.stdin.readline())
assert first['type'] == 'steer' and first['intervention_id']
emit({**finding, 'summary': 'Second drift.'})
# The receipt goes out before the second correction is read.
ack = [first['intervention_id']] if sys.argv[1] == 'ids' else True
emit({'type': 'result', 'status': 'complete', 'summary': 'Applied the first correction.', 'steering_applied': ack,
      'evidence': [{'kind': 'test', 'ref': 'fixture', 'description': 'Synthetic.'}]})
