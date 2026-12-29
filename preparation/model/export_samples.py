"""Export the actual eligible v3 rows for inspection, without changing legacy assets."""
import json
import numpy as np
from windows import RUN,DATA,TRAIN,VAL,TEST,prepare

def main():
    cfg = json.loads((RUN/'config.json').read_text(encoding='utf8'))
    d = prepare(7,cfg['stats'])
    path = RUN/'samples'
    path.mkdir(exist_ok=True)
    ids = np.array(d['meta']['ids'])
    arrays = dict(grid_count=len(ids),feature_count=82,feature_names=cfg['channels'],
                  horizon=1,source='panel-v3',alignment='date,slot identify target. input_time_idx = target_time_idx - 1',
                  missing='NaN retained in X, impute with train mean at normalization',
                  split_meta={})
    for name,sl in [('train',TRAIN),('val',VAL),('test',TEST)]:
        i,j = np.where(d['valid'][sl])
        i += sl.start
        times = i+96
        dates = (20260901+times//96).astype('U8')
        features = d['source'][i,j]
        y = d['actual'][i,j]
        assert features.shape == (len(y),82) and np.isfinite(y).all()
        assert np.allclose(d['x'][i,j,0].numpy(),np.clip(
            (features[:,0]-cfg['stats']['mean'][0])/cfg['stats']['std'][0],-20,20),atol=1e-5)
        np.savez_compressed(path/f'{name}.npz',X=features,y=y,grid_id=ids[j],date=dates,
                            slot=(times%96+1).astype('i2'),target_time_idx=times.astype('i2'),
                            input_time_idx=(times-1).astype('i2'),missing_row=np.isnan(features).any(1))
        with np.load(path/f'{name}.npz',allow_pickle=False) as z:
            assert np.array_equal(z['input_time_idx']+1,z['target_time_idx'])
            assert np.array_equal(z['y'],y)
            assert np.array_equal(z['X'],features,equal_nan=True)
        arrays['split_meta'][name]=dict(samples=len(i),dates=np.unique(dates).tolist(),
                                       x_shape=list(features.shape),slot1=int((times%96==0).sum()))
        print(name,arrays['split_meta'][name],flush=True)
    for file,body in [('manifest',arrays),('normalization',cfg['stats'])]:
        (path/f'{file}.json').write_text(json.dumps(body,ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':
    main()
