"""Read-only check against official MySQL and the first two stage records."""
import verify_ads_179 as t
import json
import sys

def audit(filename):
    root = t.HERE/"evidence"
    initial = json.loads((root/"ads-179-initial.json").read_text(encoding="utf-8"))
    result = json.loads((root/filename).read_text(encoding="utf-8"))
    t.check(result["passed"] and result["script_sha256"]==t.fc.dws_release.sha(t.Path(t.__file__)),"script")
    t.check(initial["official_before"]==result["official_before"]==result["official_after"],"official")
    for rid in t.MODEL:
        t.check(dict(initial["versions"][rid],action="existing")==result["versions"][rid],"version")
    with t.connect(True) as r, r.cursor() as c, t.transaction(c,True):
        active, = t.active(c)
        t.check(active[0]==t.V,"unexpected test release")
        counts = t.one(c,"""SELECT COUNT(*),
            SUM(IF(d.pred_kw <=> f.charge_load_kw AND d.pred_veh <=> f.pred_charging_vehicle
               AND d.actual_kw <=> f.actual_kw AND d.lower_kw <=> f.lower_kw AND d.upper_kw <=> f.upper_kw
               AND d.scored=f.scored AND f.time_idx=d.slot+575 AND f.placeholder=0
               AND f.model_version=m.model_version AND f.updated_at=m.generated_at AND f.dt='20260907',0,1))
            FROM ads_forecast f JOIN t179_detail d ON f.grid_id=d.grid_id AND f.slot=d.slot
            JOIN t179_metrics m ON m.rid=d.rid AND f.data_date=m.data_date AND f.horizon=m.horizon
            WHERE d.rid=%s""",(t.V,))
        t.check(counts==(480000,0),str(counts))
        gaps=t.one(c,"""SELECT COUNT(*),SUM(NOT (a.pred_kw <=> b.pred_kw)),
            SUM(a.pred_kw IS NOT NULL AND b.pred_kw IS NOT NULL AND a.pred_kw<>b.pred_kw),
            SUM(NOT(a.actual_kw <=> b.actual_kw))
            FROM t179_detail a JOIN t179_detail b ON a.grid_id=b.grid_id AND a.slot=b.slot
            WHERE a.rid=%s AND b.rid=%s""",(t.V,t.F))
        t.check(gaps[0]==480000 and gaps[2]>0 and gaps[3]==0,"pairing")
        size=t.rows(c,"""SELECT table_name,ROUND((data_length+index_length)/1048576,2)
            FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name LIKE 't179%'""")
    out=dict(checked=t.now(),evidence=filename,active=active,matched_keys=counts[0],
        v5_discrepancies=int(counts[1]),changed_including_null=int(gaps[1]),changed_both_available=int(gaps[2]),
        actual_differences=int(gaps[3]),size_MiB={k:float(v) for k,v in size},
        initial_and_repeat_match=True,official_digests_unchanged=True)
    return out

if __name__=="__main__":
    print(json.dumps(audit(sys.argv[1]),indent=2))
