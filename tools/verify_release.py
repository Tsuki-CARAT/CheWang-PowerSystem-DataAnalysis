"""Verify the release from a checkout. Python 3.9+, stdlib only, no writes."""
from pathlib import Path
import hashlib, json
root=Path(__file__).resolve().parents[1]
model=root/'preparation/model'
runs=model/'runs'
dws=runs/'dws-h1'
p4=runs/'p4-dws-v5/validated'
full=runs/'swin-full82-v1'
def read(p):
    return json.loads(p.read_text(encoding='utf-8'))
def check(p,expected):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b''):
            h.update(chunk)
    if h.hexdigest()!=expected:
        raise ValueError(f'{p}: digest mismatch. Check git lfs pull and line endings.')
def many(base,entries):
    for key,h in entries.items():
        check(base/key.replace(chr(92),'/'),h)
check(dws/'manifest.json','e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048')
m=read(dws/'manifest.json')
many(dws,m['files'])
warehouse=root/'implementation/data-platform/warehouse'
for f,h in m['contracts'].items():
    check((model if f=='feature_contract.json' else warehouse)/f,h)
check(p4/'stage_manifest.json','63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad')
stage=read(p4/'stage_manifest.json')
many(p4,stage['files'])
check(warehouse/'ads_ddl.sql',stage['ddl_sha'])
metrics=read(p4/'metrics.json')
many(model,metrics['sources'])
many(model,read(runs/'swin-v5/config.json')['hashes'])
many(p4,metrics['arrays'])
check(runs/'swin-v5/best.pt',metrics['training']['weight_sha'])
if read(runs/'panel-v2/panel.json')['ids']!=read(dws/'panel/panel.json')['ids']:
    raise ValueError('Grid order mismatch')
for folder in [full,full/'course']:
    check(folder/'best.pt', read(folder/'selected.json')['sha256'])
many(full/'evaluation',read(full/'evaluation/metrics.json')['files'])
check(full/'evaluation/replay_82.parquet',read(full/'evaluation/verified.json')['artifact_sha256'])
roll=full/'rollout-17.8'
check(roll/'four_steps.npz',read(roll/'manifest.json')['archive_sha256'])
check(root/'delivery/results/cpw_app.sql.gz',read(root/'delivery/results.json')['sha256'])
print('Verified DWS files:',len(m['files']),'| release:',metrics['model_version'],'| full82, course82, replay and SQL OK')