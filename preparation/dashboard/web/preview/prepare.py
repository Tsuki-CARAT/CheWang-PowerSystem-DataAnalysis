"""Build the optional, local read-only demo store from the course partitions."""
from pathlib import Path
import os
import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.cache' / 'cpw.duckdb'


def build():
    src = Path(os.environ.get('CPW_DATA', ROOT.parents[2] / '01-数据'))
    if not (src/'ods').exists() and 'CPW_DATA' not in os.environ:
        src = ROOT.parents[3] / '01-数据'
    if not (src / 'dim').is_dir():
        raise SystemExit('Set CPW_DATA to the course directory containing dim and ods')
    DB.parent.mkdir(exist_ok=True)
    with duckdb.connect(str(DB)) as db:
        q = db.execute
        q("set threads=5")
        q("set memory_limit='3GB'")
        q('begin')
        for name in ('sh_grid_500m', 'pile_info', 'station_info'):
            db.read_csv(str(src / 'dim' / (name+'.csv')),header=True).to_table('temp_import_'+name)
            q(f'create or replace table {name} as select * from temp_import_{name}')
            q('drop table temp_import_'+name)
        q("""create or replace table grids as
          select grid_id,xzq_name,jd_name,centroid_x lon,centroid_y lat,
          coalesce(pile_cnt,0) pile_cnt,coalesce(capacity_kw,0) capacity_kw,
          coalesce(normal,0) normal,coalesce(normal_kw,0) normal_kw
          from sh_grid_500m left join
          (select grid_id,count(*) pile_cnt,sum(rated_power_kw) capacity_kw,
           count(*) filter(status='正常') normal,sum(rated_power_kw) filter(status='正常') normal_kw
           from pile_info group by 1) using(grid_id)""")
        for day in range(1,8):
            dt=f'2026090{day}'
            print('Loading',dt,flush=True)
            for name in ('power','vehicle'):
                path=next((src/'ods'/name/('dt='+dt)).rglob('*.csv'))
                db.read_csv(str(path),header=True,hive_partitioning=False).create_view(name,replace=True)
            q("""create or replace temp table cars as
              select grid_id,1+hour(ts)*4+minute(ts)//15 as slot,sum(n) veh,sum(c) chg
              from (select grid_id,start_time_15min::timestamp ts,vehicle_type,
              max(num_vehicle) n,max(num_vehicle_c) c from vehicle semi join grids using(grid_id)
              group by 1,2,3) group by 1,2""")
            prefix='create or replace table frames as ' if day==1 else 'insert into frames '
            q(prefix+f"""select '2026-09-0{day}' dt,g.grid_id,h.slot,p.charge_load,p.station_load,p.pv_gen,c.veh,c.chg
            from (select grid_id from grids where pile_cnt>0) g cross join range(1,97) h(slot)
            left join power p on p.grid_id=g.grid_id and p.slot=h.slot
            left join cars c on c.grid_id=g.grid_id and c.slot=h.slot order by h.slot,g.grid_id""")
            prefix='create or replace table traffic as ' if day==1 else 'insert into traffic '
            q(prefix+f"""select '2026-09-0{day}' dt, grid_id,sum(veh)/96 veh_avg,sum(chg)/96 chg_avg from cars group by grid_id""")
        q("""create or replace table daily as
           select t.dt,g.*,veh_avg,chg_avg,veh_avg/nullif(pile_cnt,0) veh_pile_ratio,
           if(pile_cnt=0,0,e) energy_kwh,energy_kwh/24 avg_load_kw,avg_load_kw/nullif(capacity_kw,0) load_ratio,
           holes from grids g join (select * from (select distinct dt from frames) cross join
           (select grid_id from grids) left join traffic using(dt,grid_id)) t using(grid_id)
           left join (select dt,grid_id,sum(charge_load)*0.25 e,count(*) filter(charge_load is null) holes
           from frames group by 1,2) using(dt,grid_id)""")
        q("""create or replace table prediction as
            select grid_id,slot,avg(charge_load) filter(dt<='2026-09-04') pred_kw,
            avg(chg) filter(dt<='2026-09-04') pred_veh,avg(charge_load) baseline,
            stddev_samp(charge_load) filter(dt<='2026-09-04') sigma
            from frames where dt<'2026-09-07' group by 1,2 order by slot,grid_id""")
        print(q("select dt,count(*),sum(energy_kwh) from daily group by 1").fetchall())
        q('commit')


if __name__ == '__main__':
    build()
