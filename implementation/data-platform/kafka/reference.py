from pathlib import Path
import sys, csv
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'warehouse'))
from load_dwd import execute,preamble
sql="""SELECT 'REF',p.grid_id,p.missing_pile,p.missing_power,p.missing_vehicle,p.dirty,p.pile_total,
p.pile_occupied,p.pile_free,p.pile_power_kw,p.charge_load,p.veh,p.chg_veh,p.avg_soc,
s.source_charge_load,s.source_station_load,s.source_pv_gen,s.source_veh,s.source_chg_veh,s.source_avg_soc
FROM (SELECT * FROM cpw_dws.dws_panel WHERE dt='20260907' AND slot=69) p
LEFT JOIN (SELECT * FROM cpw_dws.dws_source WHERE dt='20260907' AND slot=69) s ON p.grid_id=s.grid_id;"""
def fetch():
    rows=[s.split('\t')[1:] for s in execute(preamble()+sql).splitlines() if s.startswith('REF\t')]
    if len(rows)!=5000 or len({r[0] for r in rows})!=5000:raise ValueError(len(rows))
    data={r[0]:[float(v) if v!='NULL' else None for v in r[1:]] for r in rows}
    return data
if __name__=='__main__':
    import json
    data=fetch()
    print('Hive read',len(data),list(data.items())[:2])
    Path('reference.local.json').write_text(json.dumps(data),encoding='utf8')