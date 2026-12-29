from __future__ import annotations
import datetime as dt
from typing import Literal, Optional
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator
from dws_release import MODEL, RELEASE

class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data_date: dt.date
    slot: int = Field(ge=1,le=96,strict=True)
    horizon: Literal[1] = 1
    model_version: Literal[MODEL] = MODEL
    release_id: Literal[RELEASE] = RELEASE
    grid_ids: list[str] = Field(min_length=1,max_length=5000)
    features: list[list[Optional[FiniteFloat]]] = Field(min_length=1,max_length=5000)
    dirty: Optional[list[bool]] = None

    @model_validator(mode="after")
    def validate_rows(self):
        if len(self.grid_ids)!=len(self.features) or len(set(self.grid_ids))!=len(self.grid_ids):
            raise ValueError("One feature row per unique grid is required")
        if any(len(row)!=82 for row in self.features):
            raise ValueError("Exactly 82 ordered DWS channels are required")
        if self.dirty is not None and len(self.dirty)!=len(self.grid_ids):
            raise ValueError("dirty length must equal grid_ids length")
        x = np.asarray(self.features, dtype="d")
        if self.dirty is not None:
            x[np.asarray(self.dirty,dtype=bool)] = np.nan
        if (x<0).any() or (x>np.finfo("f").max).any() or (x[:,56::5]>100).any():
            raise ValueError("Negative, overflowing values or SOC above 100")
        return self


