"""Synthetic subprocess adapter, never represents a real build."""
import json,sys,time
from pathlib import Path

def emit(o):print(json.dumps(o),flush=True)
x=json.loads(sys.stdin.readline())
if sys.argv[1]=='scripted-reviewer':
    script=Path(sys.argv[2])
    log=script.with_suffix('.jsonl')
    index=len(log.read_text().splitlines()) if log.exists() else 0
    with log.open('a') as stream:
        stream.write(json.dumps(x)+'\n')
    response=json.loads(script.read_text())[index]
    if response is not None:
        if 'delay' in response: time.sleep(response['delay'])
        if 'change_snapshot' in response:
            Path(response['change_snapshot']).write_text('changed during review')
        if 'stdout_bytes' in response:
            sys.stdout.buffer.write(bytes(response['stdout_bytes']))
        else:
            print(response['stdout'])
        sys.exit(response.get('exit',0))
    if x['type']=='learning':
        emit({'decision':'unchanged','reason':'Synthetic review.','alternative':'Limited sample.',
              'next_test':'Check the next run.','evidence_ids':[x['history'][-1]['id']]})
        sys.exit(0)
if sys.argv[1]=='agent':
    stage=x['stage']
    if stage=='do':
        emit({'type':'event','kind':'finding','summary':'Synthetic: candidate only edits a plan; actual artifact missing.','evidence':[{'kind':'observation','ref':'fixture:wrong-artifact','description':'Only a plan was edited.'}]})
        msg=json.loads(sys.stdin.readline())
        if msg.get('type')!='steer':raise SystemExit(2)
        assert 'actual artifact' in msg['message']
    applied=[msg['intervention_id']] if stage=='do' else False  # acknowledge by the ID the steer message carries
    emit({'type':'result','status':'complete','summary':'Synthetic completed '+stage,'steering_applied':applied,'evidence':[{'kind':'test' if stage in ('do','babysit','release','childhood') else 'document','ref':'fixture:'+stage,'description':'Synthetic proof for '+stage}]})
elif x['type']=='live':
    emit({'decision':'steer','reason':'Synthetic outcome drift','message':'Produce and independently test the actual artifact.','assessments':[]})
elif x['type']=='stage':
    emit({'decision':'accept','reason':'Fixture confirms stage receipt.','assessments':[{'intent_id':i['id'],'status':'planned' if x['stage'] in ('research','make-plan') else 'verified','evidence_ids':x['event']['evidence'],'reason':'Synthetic evidence only.'} for i in x['intentions']]})
else:
    s=x['stage_skills']['do']
    emit({'decision':'propose','skill':'do','reason':'Synthetic plan-only behavior','pattern':'proxy completion','hypothesis':'A missing artifact might be obscured by a plan update.','instruction_excerpt':'A changed commit or completed checklist is not evidence of the requested outcome.','alternative':'Fixture is not evidence about actual Claude-Mem builds.','next_test':'Compare real artifact and tests in the next comparable run.','new_text':s+'\nInspect the requested artifact before reporting completion.\n','evidence_ids':[e['id'] for e in x['history'] if e['kind']=='intervention'],
          'pillar_check':{'status':'pass','reason':'Artifact inspection addresses premature completion and uses existing memory.'}})
