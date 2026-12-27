"""Actual localhost inference requests with host-level retry, no paid API.

Use a pinned local llama.cpp loopback server. Recorded counts come from usage,
not estimated from text. Reference amounts are independently calculated for a
hypothetical schedule; no provider invoice claimed.
"""
from pathlib import Path
import argparse,copy,json,subprocess,sys,urllib.request,time
from fractions import Fraction
from decimal import Decimal

HERE=Path(__file__).resolve().parents[1]

def run(root,port):
    root.mkdir(parents=True,exist_ok=False)
    url=f'http://127.0.0.1:{port}/v1/chat/completions'
    rows=[]; durations=[]; decisions=[]; reference=[]
    cases=[('addition','Return only a JSON integer equal to 12+7.',19),('retry','Say exactly HELLO, not a number.',42),('multiplication','Return only a JSON integer equal to 3*11.',33),('transport','Say hello.',None)]
    def call(name,attempt,prompt,target):
        body={'model':'local-model','messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':24,'seed':13}
        req=urllib.request.Request(url,json.dumps(body).encode(),{'Content-Type':'application/json'})
        start=time.monotonic_ns(); response=json.loads(urllib.request.urlopen(req,timeout=60).read()); duration=(time.monotonic_ns()-start)/1e9
        usage=response['usage']; i=usage['prompt_tokens'];o=usage['completion_tokens'];total=usage['total_tokens']; assert i+o==total and type(i) is int and type(o) is int and i>=0 and o>=0
        content=response['choices'][0]['message']['content'];
        if target is None:
            ok=isinstance(content,str) and bool(content.strip())  # successful nonempty response, not task accuracy
        else:
            try: result=json.loads(content.strip()); ok=type(result) is int and result==target
            except ValueError: ok=False
        rows.append(dict(request_id=name,attempt=attempt,model='local-qwen',input_tokens=i,output_tokens=o,cached_input_tokens=None,status='success' if ok else 'error'))
        durations.append(duration);decisions.append(dict(request_id=name,attempt=attempt,accepted=ok,criterion="nonempty_response" if target is None else "exact_JSON_integer"));
        # Independently compute a hypothetical rate schedule with integer microdollars: $2/$6 per million tokens, $0.0001 per attempt.
        micros=2*i+6*o+100
        ref=Fraction(micros,10**6)
        reference.append(dict(request_id=name,attempt=attempt,usd=f'{Decimal(ref.numerator)/Decimal(ref.denominator):.6f}'))
        return ok
    for name,prompt,target in cases:
        success=call(name,0,prompt,target)
        if not success:
            call(name,1,f'Output only the JSON integer {target}. Do not add any words.',target)
    prices={'currency':'USD','models':{'local-qwen':{'input':'2','cached_input':'2','output':'6','per_call':'0.0001'}}}
    ref={'currency':'USD','kind':'independent_estimate','attempts':reference}
    (root/'usage.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows));(root/'prices.json').write_text(json.dumps(prices));(root/'reference.json').write_text(json.dumps(ref))
    def audit(name,data):
        path=root/(name+'.json');path.write_text(json.dumps(data))
        p=subprocess.run([sys.executable,'-m','inference_cost_lens',str(root/'usage.jsonl'),str(root/'prices.json'),'--reconcile',str(path)],cwd=HERE,capture_output=True,text=True)
        assert p.returncode in (0,1),p.stderr
        r=json.loads(p.stdout); sub=r['reconciliation']; print(name,p.returncode,sub['status'],sub['matched_rows'],sub['reference_total_usd'],r['total']['cost'],sub['findings']); return r,p.returncode
    r,rc=audit('exact',ref); assert rc==0
    wrong=copy.deepcopy(ref); wrong['attempts'][0]['usd']=str(Decimal(wrong['attempts'][0]['usd'])+Decimal('.000001')); wrong['attempts'][1]['usd']=str(Decimal(wrong['attempts'][1]['usd'])-Decimal('.000001')); assert audit('compensating_error',wrong)[1]==1
    wrong=copy.deepcopy(ref);wrong['attempts'].pop();assert audit('missing',wrong)[1]==1
    print('ACTUAL',json.dumps(dict(rows=rows,decisions=decisions,durations_s=durations,reference=reference,request_count=r['requests'],retries=r['retry_attempts'],retry_cost=r['total']['retry_cost'],error_cost=r['total']['error_cost'])))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('fresh_output_dir',type=Path);p.add_argument('--port',type=int,default=18144);a=p.parse_args();run(a.fresh_output_dir.resolve(),a.port)
