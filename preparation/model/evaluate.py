#!/usr/bin/env python3
"""Evaluate predictions without fitting metrics or bands on the test split.

Input CSV columns are grid_id,date,slot,y_true,y_pred. Fit the grid_slot_mean
baseline on train predictions and derive uncertainty only from validation
residuals. Test is used once for the final point-metric report.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import numpy as np
import pandas as pd

def metrics(y, p):
    y=np.asarray(y,float); p=np.asarray(p,float); e=p-y
    return {"WAPE":float(np.abs(e).sum()/max(np.abs(y).sum(),1e-12)),"MAE":float(np.abs(e).mean()),"RMSE":float(np.sqrt(np.mean(e*e))),"n":int(len(y))}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("predictions",type=Path,help="held-out test predictions"); ap.add_argument("--fit-dates",nargs="+",default=[]); ap.add_argument("--fit-file",type=Path,help="labeled train CSV used to fit grid_slot_mean"); ap.add_argument("--validation-file",type=Path,help="validation predictions used exclusively for error-band residuals"); ap.add_argument("--out",type=Path); a=ap.parse_args()
    df=pd.read_csv(a.predictions); req={"grid_id","date","slot","y_true","y_pred"}
    missing=req-set(df.columns)
    if missing: raise SystemExit(f"missing columns: {sorted(missing)}")
    df=df.dropna(subset=["y_true","y_pred"]).copy(); df["date"]=df.date.astype(str)
    if not a.fit_file or not a.validation_file:
        raise SystemExit("Supply separate --fit-file (train) and --validation-file (validation)")
    def check_dates(frame,allowed):
        dates=set(frame.date.astype(str).str.replace("-","",regex=False))
        if not dates or not dates.issubset(allowed):
            raise SystemExit(f"split mismatch: {dates}")
    check_dates(df,{"20260907"})
    fit=pd.read_csv(a.fit_file)
    check_dates(fit,{"20260902","20260903","20260904"})
    fit=fit.dropna(subset=["grid_id","slot","y_true"]).copy()
    baseline=fit.groupby(["grid_id","slot"],as_index=False).y_true.mean().rename(columns={"y_true":"baseline"})
    df=df.merge(baseline,on=["grid_id","slot"],how="left"); df.baseline=df.baseline.fillna(fit.y_true.mean() if len(fit) else 0)
    out={"model":metrics(df.y_true,df.y_pred),"grid_slot_mean":metrics(df.y_true,df.baseline),"error_band":{"method":"validation_residual_quantile_5_95","q05":None,"q95":None,"source":"validation_predictions" if a.validation_file else None}}
    if a.validation_file:
        vd=pd.read_csv(a.validation_file); vmiss=req-set(vd.columns)
        if vmiss: raise SystemExit(f"validation file missing columns: {sorted(vmiss)}")
        vd=vd.dropna(subset=["y_true","y_pred"])
        if vd.empty: raise SystemExit("validation file contains no valid residuals")
        check_dates(vd,{"20260905","20260906"})
        vresid=vd.y_true.to_numpy(float)-vd.y_pred.to_numpy(float)
        out["error_band"]["q05"]=float(np.quantile(vresid,.05)); out["error_band"]["q95"]=float(np.quantile(vresid,.95))
    out["rows"]=int(len(df)); out["fit_dates"]=a.fit_dates
    text=json.dumps(out,ensure_ascii=False,indent=2); print(text)
    if a.out: a.out.write_text(text,encoding="utf-8")
if __name__=="__main__": main()
