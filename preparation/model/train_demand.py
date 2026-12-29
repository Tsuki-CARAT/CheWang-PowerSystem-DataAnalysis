"""Fit on Sep 2-4 and cache candidate forecasts only for Sep 5-6."""
import json
import numpy as np
import torch
from demand import OUT, build, truth, infer, train, score, reconcile


def main():
    torch.set_float32_matmul_precision('high')
    OUT.mkdir(exist_ok=False)
    labels = {d:torch.tensor(truth(d).flatten(),device='cuda') for d in range(2,5)}
    manifest = {}
    for name,extended,spec in [
            ('compact',False,[(31,128,20),(42,192,24),(91,128,30)]),
            ('extended',True,[(33,192,23),(21,128,26),(47,192,32)])]:
        features, city = {}, {}
        for d in range(2,7):
            a, city[d] = build(d,extended)
            features[d] = torch.tensor(a,device='cuda')
            print(name,d,a.shape,flush=True)
        for seed,width,epochs in spec:
            ck = train(features,labels,4,seed,epochs,width)
            ck['extended'] = extended
            tag = f'{name}-{seed}'
            torch.save(ck,OUT/f'{tag}.pt')
            manifest[tag] = {k:v for k,v in ck.items() if k not in ('net','mu','sd')}
            for d in [5,6]:
                raw = infer(ck,features[d],d)
                np.savez(OUT/f'{tag}-{d}.npz',raw=raw,city=city[d])
                print(tag,d,score(truth(d),reconcile(raw,city[d],1)),flush=True)
        del features
    (OUT/'training.json').write_text(json.dumps(manifest,indent=2))


if __name__=='__main__':
    main()
