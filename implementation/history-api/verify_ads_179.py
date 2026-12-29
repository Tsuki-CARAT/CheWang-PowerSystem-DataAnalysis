"""Step 17.9. Only t179_* on loopback MySQL can be written. H1, Sep 7."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path

import httpx
import numpy as np
import pymysql

import database
import forecast as fc
import outlook

HERE = Path(__file__).resolve().parent
V = fc.dws_release.RELEASE
F = "full82-20260907-acbc10f102c153c4"
MODEL = {V: "v5", F: "full82"}
OWNER = "cpw_179_h1_test_v1"
OFFICIAL = ("ads_forecast", "ads_forecast_series", "ads_forecast_metrics")
DDL = {
    "t179_detail": """rid VARCHAR(64) NOT NULL, grid_id VARCHAR(32) NOT NULL,
        slot TINYINT UNSIGNED NOT NULL, pred_kw DOUBLE, actual_kw DOUBLE, pred_veh DOUBLE,
        reported_types TINYINT, lower_kw DOUBLE, upper_kw DOUBLE,
        scored TINYINT AS (pred_kw IS NOT NULL AND actual_kw IS NOT NULL) STORED,
        PRIMARY KEY(rid,grid_id,slot), CHECK(slot BETWEEN 1 AND 96),
        CHECK(pred_kw>=0 AND pred_veh>=0 AND reported_types BETWEEN 0 AND 6),
        CHECK((pred_kw IS NULL AND lower_kw IS NULL AND upper_kw IS NULL) OR
              (pred_kw IS NOT NULL AND lower_kw IS NOT NULL AND upper_kw IS NOT NULL
               AND lower_kw>=0 AND lower_kw<=pred_kw AND upper_kw>=pred_kw))""",
    "t179_series": """rid VARCHAR(64) NOT NULL, slot TINYINT UNSIGNED NOT NULL,
        n_predicted INT NOT NULL, n_scored INT NOT NULL, pred_sum DOUBLE NOT NULL,
        actual_sum DOUBLE NOT NULL, PRIMARY KEY(rid,slot), CHECK(slot BETWEEN 1 AND 96)""",
    "t179_metrics": """rid VARCHAR(64) PRIMARY KEY, model_version VARCHAR(80) NOT NULL,
        data_date DATE NOT NULL, horizon INT NOT NULL, generated_at VARCHAR(48) NOT NULL,
        weight_sha CHAR(64) NOT NULL, manifest_sha CHAR(64) NOT NULL,
        n_scored INT NOT NULL, wape DOUBLE NOT NULL, mae DOUBLE NOT NULL, rmse DOUBLE NOT NULL,
        CHECK(data_date='2026-09-07' AND horizon=1)""",
    "t179_active": """singleton TINYINT PRIMARY KEY, rid VARCHAR(64) NOT NULL,
        revision BIGINT NOT NULL, CHECK(singleton=1), FOREIGN KEY (rid) REFERENCES t179_metrics(rid)"""
}


def check(ok, what):
    if not ok:
        raise ValueError(what)


def now():
    return datetime.now(timezone.utc).isoformat()


def connect(readonly=False):
    # Use the existing Docker CA and app credential without exporting either.
    return pymysql.connect(host="127.0.0.1", port=13306, database="cpw_app",
        user="cpw_app_user", ssl=database.tls, charset="utf8mb4",
        password=(HERE.parent/"data-platform/secrets/app.txt").read_text(encoding="utf-8-sig").strip(),
        autocommit=True, connect_timeout=5, read_timeout=150, write_timeout=60,
        init_command="SET SESSION TRANSACTION READ ONLY" if readonly else None)


def rows(c, sql, args=()):
    c.execute(sql, args or None)
    return list(c.fetchall())


def one(c, sql, args=()):
    result = rows(c, sql, args)
    check(len(result)==1, "expected one row")
    return result[0]


@contextmanager
def transaction(c, read=False):
    c.execute("START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT" if read else
              "START TRANSACTION READ WRITE")
    try:
        yield
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def setup(c):
    check(one(c,"SELECT DATABASE(),@@port,@@transaction_isolation") ==
          ("cpw_app",3306,"REPEATABLE-READ"),"unexpected server")
    check(one(c,"SELECT GET_LOCK('cpw_app.t179_h1_test',1)")== (1,), "another run active")
    c.execute("SET SESSION lock_wait_timeout=5, innodb_lock_wait_timeout=5")
    for table in OFFICIAL:
        check(one(c,"""SELECT engine,table_comment FROM information_schema.tables
              WHERE table_schema=DATABASE() AND table_name=%s""",(table,))==
              ("InnoDB","cpw_spark_forecast_v1"),"official schema mismatch")
    for table, fields in DDL.items():
        present = rows(c,"""SELECT engine,table_comment FROM information_schema.tables
              WHERE table_schema=DATABASE() AND table_name=%s""",(table,))
        check(not present or present==[("InnoDB",OWNER)], "name collision "+table)
        check(not rows(c,"""SELECT trigger_name FROM information_schema.triggers
              WHERE trigger_schema=DATABASE() AND event_object_table=%s""",(table,)), "unexpected trigger")
        if not present:
            c.execute(f"CREATE TABLE {table} ({fields}) ENGINE=InnoDB DEFAULT CHARSET=ascii COLLATE=ascii_bin COMMENT='{OWNER}'")


def fingerprint(c):
    result = {}
    with transaction(c, True):
        for table, order, count in zip(OFFICIAL, ("grid_id,slot", "slot", "model_version"), (480000,96,1)):
            cols = ",".join("`"+r[0]+"`" for r in rows(c,f"SHOW COLUMNS FROM {table}"))
            sha = hashlib.sha256()
            n = 0
            with c.connection.cursor(pymysql.cursors.SSCursor) as stream:
                stream.execute(f"SELECT UNHEX(SHA2(JSON_ARRAY({cols}),256)) FROM {table} ORDER BY {order}")
                for digest, in stream:
                    sha.update(digest)
                    n += 1
            check(n==count, table+" count")
            result[table] = dict(rows=n,sha256=sha.hexdigest())
    return result


def inputs(rid):
    ids,a,m = outlook.source(MODEL[rid])
    check(m["release_id"]==rid and m["dataset_sha256"]==fc.dws_release.DATASET_SHA, "identity")
    report = fc.dws_release.report()
    with np.load(io.BytesIO(fc.verified_bytes("forecast.npz",report["arrays"]["forecast.npz"])),
                 allow_pickle=False) as z:
        grids = z["grid_id"].tolist()
        check(grids==sorted(ids) and all(ids[g]==i for i,g in enumerate(grids)), "grid alignment")
        actual = z["actual"].astype(float)
    types = a["reported_types"][0] if rid==F else np.full(actual.shape,np.nan)
    values = np.stack([a["load"][0],actual,a["cars"][0],types,a["lower"],a["upper"]],axis=2)
    check(values.shape==(96,5000,6) and not np.isinf(values).any(),"shape or infinity")
    p = values[:,:,0]
    valid = np.isfinite(p) & np.isfinite(actual)
    err = p[valid]-actual[valid]
    scores = (int(valid.sum()),float(abs(err).sum()/abs(actual[valid]).sum()),
              float(abs(err).mean()),float(np.sqrt((err**2).mean())))
    ref = (json.loads(outlook.checked(outlook.ROOT/"manifest.json",outlook.PIN))["leads"][0]
           ["load"]["candidate"] if rid==F else report["model"])
    np.testing.assert_allclose(scores, [ref[k] for k in ("n","WAPE","MAE","RMSE")],rtol=1e-8)
    metrics = (rid,m["model_version"],fc.DAY,1,m["generated_at"],m["weight_sha256"],
               m["release_manifest_sha256"],*scores)
    return grids,values,metrics


def insert(c, rid, source):
    grids,values,metrics = source
    count = tuple(one(c,f"SELECT COUNT(*) FROM {t} WHERE rid=%s",(rid,))[0] for t in list(DDL)[:3])
    if count==(480000,96,1):
        return "existing"
    check(count==(0,0,0), "partial batch")
    for start in range(0,5000,50):
        batch = []
        for i in range(start,start+50):
            for slot,vals in enumerate(values[:,i].tolist(),1):
                batch.append((rid,grids[i],slot,*[None if math.isnan(x) else x for x in vals]))
        c.executemany("""INSERT INTO t179_detail
            (rid,grid_id,slot,pred_kw,actual_kw,pred_veh,reported_types,lower_kw,upper_kw)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",batch)
        if (start+50)%1000==0:
            print(MODEL[rid],"inserted",(start+50)*96,flush=True)
    c.execute("""INSERT INTO t179_series
        SELECT rid,slot,COUNT(pred_kw),SUM(scored),SUM(IF(scored,pred_kw,0)),SUM(IF(scored,actual_kw,0))
        FROM t179_detail WHERE rid=%s GROUP BY rid,slot""",(rid,))
    c.execute("INSERT INTO t179_metrics VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",metrics)
    return "inserted"


def verify(c,rid,source):
    grids,values,metrics = source
    saved = one(c,"""SELECT rid,model_version,CAST(data_date AS CHAR),horizon,generated_at,weight_sha,
        manifest_sha,n_scored,wape,mae,rmse FROM t179_metrics WHERE rid=%s""",(rid,))
    check(saved==metrics,"metrics identity")
    sha = hashlib.sha256()
    for start in range(0,5000,100):
        part = rows(c,"""SELECT grid_id,slot,pred_kw,actual_kw,pred_veh,reported_types,lower_kw,upper_kw,scored
            FROM t179_detail WHERE rid=%s AND grid_id BETWEEN %s AND %s ORDER BY grid_id,slot""",
            (rid,grids[start],grids[start+99]))
        check(len(part)==9600 and all(r[0]==grids[start+j//96] and r[1]==j%96+1
             and r[-1]==int(r[2] is not None and r[3] is not None) for j,r in enumerate(part)),"keys/flags")
        data = np.array([r[2:-1] for r in part],dtype="<f8").reshape(100,96,6)
        np.testing.assert_array_equal(data,values[:,start:start+100].transpose(1,0,2))
        sha.update(data.tobytes())
    series = rows(c,"""SELECT slot,n_predicted,n_scored,pred_sum,actual_sum
              FROM t179_series WHERE rid=%s ORDER BY slot""",(rid,))
    p,y = values[:,:,0],values[:,:,1]
    valid = np.isfinite(p)&np.isfinite(y)
    expected = np.column_stack((np.arange(1,97),np.isfinite(p).sum(1),valid.sum(1),
        np.where(valid,p,0).sum(1),np.where(valid,y,0).sum(1)))
    np.testing.assert_allclose(series,expected,rtol=1e-10,atol=1e-7)
    scores = one(c,"""SELECT COUNT(*),SUM(ABS(pred_kw-actual_kw))/SUM(ABS(actual_kw)),
        AVG(ABS(pred_kw-actual_kw)),SQRT(AVG(POW(pred_kw-actual_kw,2)))
        FROM t179_detail WHERE rid=%s AND scored=1""",(rid,))
    np.testing.assert_allclose(scores,metrics[-4:],rtol=1e-9)
    return dict(model_version=metrics[1],detail=480000,series=len(series),metrics=1,
        values_sha256=sha.hexdigest(),predicted=int(np.isfinite(p).sum()),
        missing_vehicles=int(np.isnan(values[:,:,2]).sum()),scored=scores[0],wape=scores[1],
        mae=scores[2],rmse=scores[3],manifest_sha=metrics[6],weight_sha=metrics[5])


def stage(c, observer):
    log = dict(started=now(),scope="cpw_app.t179_*",day=fc.DAY,horizon=1,versions={})
    log["official_before"] = fingerprint(observer)
    print("official baseline",log["official_before"],flush=True)
    setup(c)
    for rid in MODEL:
        source = inputs(rid)
        with transaction(c):
            action = insert(c,rid,source)
            result = verify(c,rid,source)
        print("verified",action,rid,result,flush=True)
        log["versions"][rid] = dict(action=action,**result)
    return log


def active(c):
    return rows(c,"SELECT rid,revision FROM t179_active WHERE singleton=1")


def snapshot(c, expected):
    item = one(c,"""SELECT a.rid,a.revision,m.model_version,d.pred_kw,d.pred_veh,
           s.pred_sum,s.n_scored,m.wape,m.n_scored
        FROM t179_active a JOIN t179_metrics m ON a.rid=m.rid
        JOIN t179_detail d ON a.rid=d.rid JOIN t179_series s ON d.rid=s.rid AND d.slot=s.slot
        WHERE a.singleton=1 AND d.grid_id='100_119' AND d.slot=73""")
    check(item[:2]==expected,"wrong active release")
    return dict(zip(("rid","revision","model","pred_kw","pred_veh","city_pred_kw",
                     "slot_scored","wape","day_scored"),item))


def move(c,old,target):
    check(target in MODEL and old[0]!=target, "unexpected target")
    c.execute("""UPDATE t179_active SET rid=%s,revision=revision+1
        WHERE singleton=1 AND rid=%s AND revision=%s""",(target,*old))
    check(c.rowcount==1,"stale publication")
    return target,old[1]+1


class InjectedFailure(Exception):
    pass


def check_switch(c,o,log):
    with transaction(c):
        if not active(c):
            c.execute("INSERT INTO t179_active VALUES (1,%s,1)",(V,))
        current, = active(c)
        if current[0]==F:
            current = move(c,current,V)
        check(current[0]==V,"unknown starting release")
    baseline = snapshot(o,current)
    log["initial"] = baseline
    try:
        with transaction(c):
            attempted = move(c,current,F)
            log["uncommitted_writer"] = snapshot(c,attempted)
            check(snapshot(o,current)==baseline,"dirty read")
            raise InjectedFailure()
    except InjectedFailure:
        check(snapshot(o,current)==baseline,"failed rollback")
        log["rollback_after_injected_failure"] = snapshot(o,current)
    try:
        with transaction(o,True):
            check(snapshot(o,current)==baseline,"initial snapshot")
            with transaction(c):
                new = move(c,current,F)
            check(snapshot(o,current)==baseline,"mixed reader snapshot")
            log["old_snapshot_after_commit"] = snapshot(o,current)
        published = snapshot(o,new)
        log["published"] = published
        check(published["pred_kw"]!=baseline["pred_kw"] and published["model"]!=baseline["model"],
              "no change in sample")
        try:
            with transaction(c):
                move(c,current,F)
        except ValueError as exc:
            check(str(exc)=="stale publication" and snapshot(o,new)==published,"stale check")
            log["stale_writer_rejected"] = True
        else:
            raise ValueError("stale publication succeeded")
        log["api"] = compare_api(o)
    finally:
        if active(c)==[(F,current[1]+1)]:
            with transaction(c):
                move(c,(F,current[1]+1),V)
    restored = snapshot(o,(V,current[1]+2))
    check(restored==dict(baseline,revision=current[1]+2),"rollback differs")
    log["restored"] = restored


def compare_api(o):
    fields = ("pred_kw","pred_veh","reported_types","lower_kw","upper_kw")
    samples = [("100_119",1),("100_119",73),("100_132",96)]
    for cond in ("pred_kw IS NULL AND pred_veh IS NULL", "pred_kw IS NULL AND pred_veh IS NOT NULL",
                 "pred_kw IS NOT NULL AND pred_veh IS NULL", "reported_types BETWEEN 1 AND 5"):
        samples.append(one(o,f"""SELECT grid_id,slot FROM t179_detail WHERE rid=%s AND
            {cond} ORDER BY grid_id,slot LIMIT 1""",(F,)))
    results = []
    for port in (8320,8197):
        with httpx.Client(base_url=f"http://127.0.0.1:{port}",timeout=20,trust_env=False) as client:
            def get(path,params=None):
                return client.get("/api/v1/forecast/"+path,params=params).raise_for_status().json()
            for rid in MODEL:
                for grid,slot in samples:
                    params = dict(dt=fc.DAY,slot=slot-1)
                    if rid==F:
                        params["model"]="full82"
                    doc = get(f"grids/{grid}/outlook",params)
                    point = doc["data"]["points"][0]
                    db = one(o,"""SELECT pred_kw,pred_veh,reported_types,lower_kw,upper_kw,m.model_version
                               FROM t179_detail d JOIN t179_metrics m USING(rid)
                               WHERE rid=%s AND grid_id=%s AND slot=%s""",(rid,grid,slot))
                    check(doc["meta"]["release_id"]==rid and doc["meta"]["model_version"]==db[-1]
                          and doc["data"]["grid_id"]==grid and point["slot"]==slot and point["horizon"]==1
                          and tuple(point[f] for f in fields)==db[:-1],"outlook mismatch")
                    results.append(dict(port=port,release=rid,grid=grid,slot=slot,status=point["status"],
                                        pred_kw=point["pred_kw"],reported_types=point["reported_types"]))
            for path in ("metrics","series","grids/100_119"):
                doc = get(path)
                check(doc["meta"]["release_id"]==V,"production release changed")
                data = doc["data"]
                if path=="metrics":
                    m = one(o,"SELECT n_scored,wape,mae,rmse FROM t179_metrics WHERE rid=%s",(V,))
                    check(m==(data["n"],data["wape"],data["mae_kw"],data["rmse_kw"]),"metrics")
                elif path=="series":
                    db = rows(o,"""SELECT slot,n_predicted,n_scored,pred_sum,actual_sum FROM t179_series
                               WHERE rid=%s ORDER BY slot""",(V,))
                    np.testing.assert_allclose(db,[[p[k] for k in ("slot","n_predicted","n_scored",
                        "pred_kw","actual_kw")] for p in data["points"]],rtol=1e-9)
                else:
                    db = rows(o,"""SELECT slot,pred_kw,actual_kw,pred_veh,lower_kw,upper_kw,scored
                             FROM t179_detail WHERE rid=%s AND grid_id='100_119' ORDER BY slot""",(V,))
                    check(db==[tuple(p[k] for k in ("slot","pred_kw","actual_kw","pred_veh",
                          "lower_kw","upper_kw","scored")) for p in data["points"]],"grid")
                results.append(dict(port=port,path=path,release=V,rows=doc["meta"]["row_count"]))
    return results


def repeat(c,log):
    for rid in MODEL:
        source = inputs(rid)
        with transaction(c):
            check(insert(c,rid,source)=="existing","unexpected insertion")
            check(tuple(one(c,f"SELECT COUNT(*) FROM {t} WHERE rid=%s",(rid,))[0]
                        for t in list(DDL)[:3])==(480000,96,1),"duplicate batch")
    try:
        with transaction(c):
            c.execute("""INSERT INTO t179_detail (rid,grid_id,slot)
                        VALUES (%s,'100_119',73)""",(V,))
            raise ValueError("duplicate key accepted")
    except pymysql.IntegrityError as exc:
        check(exc.args[0]==1062,"expected duplicate key")
        log["duplicate_rejected_errno"] = exc.args[0]
    log["total_counts"] = {t:one(c,f"SELECT COUNT(*) FROM {t}")[0] for t in list(DDL)[:3]}
    check(list(log["total_counts"].values())==[960000,192,2],"unexpected version")
    log["repeat"] = "both existing, counts unchanged"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-isolated",action="store_true",required=True)
    parser.parse_args()
    with connect() as w, connect(True) as r, w.cursor() as c, r.cursor() as o:
        log = stage(c,o)
        repeat(c,log)
        print("idempotence and duplicate protection verified",flush=True)
        check_switch(c,o,log)
        print("switched and restored",log["published"],log["restored"],flush=True)
        log["official_after"] = fingerprint(o)
        check(log["official_before"]==log["official_after"],"production fingerprints changed")
        log.update(ended=now(),passed=True,script_sha256=fc.dws_release.sha(Path(__file__)))
        dest = HERE/"evidence"/("ads-179-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".json")
        with dest.open("x",encoding="utf-8") as file:
            json.dump(log,file,ensure_ascii=False,allow_nan=False,indent=2)
        print("PASS",len(log["api"]),"GET",dest.name)


if __name__=="__main__":
    main()
