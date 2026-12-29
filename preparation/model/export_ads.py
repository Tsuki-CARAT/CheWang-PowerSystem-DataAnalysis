"""Local SQLite acceptance mirror, or explicit MySQL staging schema via PyMySQL."""
import argparse
import csv
import json
import os
import sqlite3
from itertools import islice
import numpy as np
from windows import RUN

TABLES = {
    'ads_forecast': (
        'grid_id VARCHAR(32),data_date DATE,slot INT,horizon INT,p96 VARCHAR(5),time_idx INT,'
        'charge_load_kw DOUBLE,actual_kw DOUBLE,lower_kw DOUBLE,upper_kw DOUBLE,'
        'pred_charging_vehicle DOUBLE,missing_rate DOUBLE,scored INT,dirty INT,'
        'model_version VARCHAR(80),trained_at VARCHAR(48),placeholder INT,source VARCHAR(128),updated_at VARCHAR(48)',
        'grid_id,data_date,slot,horizon'),
    'ads_forecast_series': (
        'data_date DATE,slot INT,horizon INT,pred_sum DOUBLE,actual_sum DOUBLE,lower_kw DOUBLE,'
        'upper_kw DOUBLE,n_scored INT,n_predicted INT,model_version VARCHAR(80),updated_at VARCHAR(48)',
        'data_date,slot,horizon'),
    'ads_forecast_metrics': (
        'data_date DATE,horizon INT,model_version VARCHAR(80),wape DOUBLE,mae DOUBLE,rmse DOUBLE,'
        'baseline_wape DOUBLE,n_scored INT,report TEXT,updated_at VARCHAR(48)',
        'data_date,horizon,model_version')
}


def upsert(cursor,table,items,mysql=False):
    spec,key = TABLES[table]
    cols = [x.split()[0] for x in spec.split(',')]
    changes = [x for x in cols if x not in key.split(',')]
    cursor.execute(f'CREATE TABLE IF NOT EXISTS {table} ({spec}, PRIMARY KEY ({key}))')
    placeholders = ','.join(['%s' if mysql else '?']*len(cols))
    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders}) "
    if mysql:
        sql += 'ON DUPLICATE KEY UPDATE '+','.join(f'{c}=VALUES({c})' for c in changes)
    else:
        sql += f'ON CONFLICT ({key}) DO UPDATE SET '+','.join(f'{c}=excluded.{c}' for c in changes)
    seq = iter(items)
    while chunk := list(islice(seq,2000)):
        cursor.executemany(sql,chunk)


def export(conn,mysql=False,run=RUN):
    text = (run/'metrics.json').read_text(encoding='utf8')
    r = json.loads(text)
    if r['placeholder']:
        raise ValueError('Placeholder forecast')
    dt,version,updated = r['date'],r['model_version'],r['evaluated_at']
    cur = conn.cursor()
    with np.load(run/'forecast.npz',allow_pickle=False) as z:
        ids = z['grid_id'].tolist()
        fields = [z[k] for k in ('pred','actual','lower','upper','charging_vehicle','missing_rate')]
        scored,dirty = z['scored'],z['dirty']
    def grids():
        for t in range(96):
            for j,g in enumerate(ids):
                yield (g,dt,t+1,1,f'{t//4:02}:{t%4*15:02}',576+t,
                       *(float(a[t,j]) if np.isfinite(a[t,j]) else None for a in fields),
                       int(scored[t,j]),int(dirty[t,j]),version,r['trained_at'],0,
                       'local_ods/panel-v2' if version in ('cpw-demand-v4','cpw-swin-v5') else 'local_ods/panel-v3',updated)
    upsert(cur,'ads_forecast',grids(),mysql)
    with (run/'series.csv').open(encoding='utf8') as f:
        upsert(cur,'ads_forecast_series',((dt,int(row['target_slot']),1,
               *[float(row[k]) for k in ('pred_kw','actual_kw','lower_kw','upper_kw')],
               int(row['n_scored']),int(row['n_predicted']),version,updated) for row in csv.DictReader(f)),mysql)
    m = r['model']
    upsert(cur,'ads_forecast_metrics',[(dt,1,version,m['WAPE'],m['MAE'],m['RMSE'],
                                      r['grid_slot_mean']['WAPE'],m['n'],text,updated)],mysql)
    conn.commit()


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--mysql',action='store_true',help='Use a dedicated staging database')
    ap.add_argument('--demand',action='store_true',help='Local v4 replay in a separate SQLite file')
    ap.add_argument('--swin5',action='store_true',help='Separate v5 SQLite replay')
    args = ap.parse_args()
    if args.swin5 and (args.demand or args.mysql):
        ap.error('Use --swin5 alone for the separate local v5 mirror')
    mysql = args.mysql
    if args.demand and mysql:
        ap.error('Use separate local SQLite for v4 to preserve v3 keys')
    run = RUN.parent/'demand-v4' if args.demand else RUN
    if args.swin5:
        run = RUN.parent/'swin-v5'
    if mysql:
        import pymysql
        conn = pymysql.connect(host=os.environ['CPW_MYSQL_HOST'],user=os.environ['CPW_MYSQL_USER'],
                               password=os.environ['CPW_MYSQL_PASSWORD'],database=os.environ['CPW_MYSQL_STAGE'])
    else:
        conn = sqlite3.connect(run/'ads.sqlite')
    try:
        export(conn,mysql,run)
    finally:
        conn.close()
