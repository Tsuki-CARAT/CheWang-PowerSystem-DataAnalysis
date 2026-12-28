#!/usr/bin/env python3
"""Evaluate horizon-1 predictions with task-book metrics.

Input CSV columns: grid_id,date,slot,y_true,y_pred. Optional `model_version` is
carried into the JSON output. The grid_slot_mean baseline is fit on rows whose date
is listed by --fit-dates, usually the train split.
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
    ap=argparse.ArgumentParser(); ap.add_argument("predictions",type=Path); ap.add_argument("--fit-dates",nargs="+",default=[]); ap.add_argument("--fit-file",type=Path,help="optional labeled train CSV used to fit grid_slot_mean"); ap.add_argument("--out",type=Path); a=ap.parse_args()
    df=pd.read_csv(a.predictions); req={"grid_id","date","slot","y_true","y_pred"}
    missing=req-set(df.columns)
    if missing: raise SystemExit(f"missing columns: {sorted(missing)}")
    df=df.dropna(subset=["y_true","y_pred"]).copy(); df["date"]=df.date.astype(str)
    fit=pd.read_csv(a.fit_file) if a.fit_file else (df[df.date.isin(a.fit_dates)] if a.fit_dates else df)
    fit=fit.dropna(subset=["grid_id","slot","y_true"]).copy()
    baseline=fit.groupby(["grid_id","slot"],as_index=False).y_true.mean().rename(columns={"y_true":"baseline"})
    df=df.merge(baseline,on=["grid_id","slot"],how="left"); df.baseline=df.baseline.fillna(fit.y_true.mean() if len(fit) else 0)
    out={"model":metrics(df.y_true,df.y_pred),"grid_slot_mean":metrics(df.y_true,df.baseline),"error_band":{"method":"validation_residual_quantile","q05":None,"q95":None}}
    resid=df.y_pred-df.y_true; out["error_band"]["q05"]=float(np.quantile(resid,.05)); out["error_band"]["q95"]=float(np.quantile(resid,.95)); out["rows"]=int(len(df)); out["fit_dates"]=a.fit_dates
    text=json.dumps(out,ensure_ascii=False,indent=2); print(text)
    if a.out: a.out.write_text(text,encoding="utf-8")
if __name__=="__main__": main()
