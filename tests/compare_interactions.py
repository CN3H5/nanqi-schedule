"""Compare recorded click-to-paint results and fail on unmet per-action targets."""
import argparse
import json
from pathlib import Path
import statistics

parser=argparse.ArgumentParser(__doc__)
parser.add_argument('before',type=Path)
parser.add_argument('after',type=Path)
parser.add_argument('--minimum-speedup',type=float,default=2.0)
args=parser.parse_args()
before=json.loads(args.before.read_text(encoding='utf-8'))
after=json.loads(args.after.read_text(encoding='utf-8'))
assert 'error' not in before and 'error' not in after,'Benchmark run failed'
assert before['tasks']==after['tasks'],'Task counts differ'
assert before.get('dataShape')==after.get('dataShape'),'Synthetic state shapes differ'
assert before['environment']==after['environment'],'Window dimensions or device scales differ'

def measurements(data):
    result={}
    for name,mode in data['modes'].items():
        result['mode/'+name]=statistics.median(mode['samples']['base']+mode['samples']['probe'])
    for name,button in data.get('buttons',{}).items():
        result[name]=statistics.median(button['samples'])
    return result

old=measurements(before)
new=measurements(after)
assert old and old.keys()==new.keys(),'Interaction inventories differ'
failed=[]
for name,old_ms in old.items():
    new_ms=new[name]
    assert new_ms>0,('Invalid sample',name,new_ms)
    ratio=old_ms/new_ms
    passed=ratio>=args.minimum_speedup
    if not passed:failed.append(name)
    print(f'{"PASS" if passed else "FAIL"} {name}: {old_ms:.1f} -> {new_ms:.1f} ms ({ratio:.2f}x)')
print(f'Target met: {len(old)-len(failed)}/{len(old)} measured interaction types')
raise SystemExit(bool(failed))
