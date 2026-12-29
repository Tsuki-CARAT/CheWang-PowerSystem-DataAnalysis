"""Hive acceptance for the frozen v5 cut. The repeated publish must be a no-op."""
from load_forecast import HERE,V,ORC,DT,read,save,check,digest,execute,preamble,publish
import math,datetime,json,sys
SQL=HERE/'forecast_checks.sql'
def close(x,y):
    check(math.isclose(float(x),float(y),rel_tol=1e-9,abs_tol=1e-7),(x,y))
def query(label):
    raw=execute(preamble()+SQL.read_text(encoding='utf8'))
    groups={name:[] for name in ('DETAIL','SERIES','METRICS','TOTAL','SERIES_ROWS','METRIC_ROWS')}
    for line in raw.splitlines():
        name,*values=line.split('\t')
        if name in groups:groups[name].append(values)
    save(ORC/(label+'.json'),groups)
    print(label,{k:len(v) for k,v in groups.items()},groups['TOTAL'],flush=True)
    return groups
def validate(g):
    m=read(V/'metrics.json')
    check(g['SERIES_ROWS']==[['96']] and g['METRIC_ROWS']==[['1']],'summary counts')
    detail,series=[sorted(g[k],key=lambda r:int(r[0])) for k in ('DETAIL','SERIES')]
    check(len(detail)==len(series)==96,'96 slots')
    actual=err=err2=cityerr=0.
    valid=covered=0
    for i,(r,s) in enumerate(zip(detail,series),1):
        n=int(r[3])
        check(list(map(int,r[:6]))==[i,5000,5000,n,n,0],r)
        check(r[11:]==['0','cpw-swin-v5','cpw-swin-v5','1','1'],r)
        check(list(map(int,s[:3]))==[i,5000,n],s)
        close(r[6],s[3]);close(r[7],s[4])
        check(0<=float(s[5])<=float(s[3])<=float(s[6]),s)
        valid+=n;actual+=float(r[7]);err+=float(r[8]);err2+=float(r[9])
        cityerr+=abs(float(r[6])-float(r[7]));covered+=int(r[10])
    ratios=[err/actual,err/valid,math.sqrt(err2/valid)]
    row,=g['METRICS'];total,=g['TOTAL']
    check(total[:2]==['480000','451070'] and total[-1]=='0',total)
    check(int(row[0])==valid==m['scored'] and row[5:]==[m['model_version'],m['training']['weight_sha'],'false'],row)
    for j,metric in enumerate(['WAPE','MAE','RMSE']):
        for x in (total[j+2],row[j+1],m['model'][metric]):close(ratios[j],x)
    close(cityerr/actual,m['model']['city_WAPE']);close(covered/valid,m['coverage'])
    close(row[4],m['grid_slot_mean']['WAPE'])
    return dict(rows=[480000,96,1],valid=valid,missing=480000-valid,slots=96,
                unique_per_slot=5000,placeholder=0,invalid_rows=0,model=row[5],weight_sha=row[6],
                wape=ratios[0],mae=ratios[1],rmse=ratios[2],baseline_wape=float(row[4]),
                city_wape=cityerr/actual,coverage=covered/valid)

def main():
    first=validate(query('before_repeat'))
    print('Validated from Hive',first,flush=True)
    publish()
    repeat=json.loads((HERE/'forecast_import.jsonl').read_text(encoding='utf8').splitlines()[-1])
    check(repeat['action']=='skip_identical','repeat not idempotent')
    second=validate(query('after_repeat'))
    for k,v in first.items():
        if isinstance(v,float):close(v,second[k])
        else:check(v==second[k],k)
    result=dict(dt=DT,at=datetime.datetime.now(datetime.timezone.utc).isoformat(),passed=True,
              first=first,second=second,repeat=repeat,sql_sha=digest(SQL),check_sha=digest(HERE/'check_forecast.py'))
    save(HERE/'forecast_verified.json',result)
    print('PASS',second,flush=True)
if __name__=='__main__':main()
