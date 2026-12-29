"""CPU-only contract and leakage checks, no dependency on pytest or live services."""
import unittest
from unittest.mock import patch
import numpy as np
import torch
from full82_data import RUN,HERE,CACHE,info,read,sha,STARTS,features
from full82_net import Full82,objective,apply_public_mask,regions
from course82 import loss_fn,encode,OUT
from evaluate_full82 import physical_projection,measures

class Full82Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(2)
        cls.stats=read(RUN/"data.json")

    def test_schema(self):
        groups=read(HERE/"feature_contract.json")["groups"]
        self.assertEqual([len(groups[g]) for g in ("power","pile","vehicle")],[3,49,30])
        self.assertEqual(self.stats["channels"],info()["channels"])
        self.assertEqual(len(set(self.stats["ids"])),5000)
        self.assertEqual(len(set(self.stats["channels"])),82)

    def test_split(self):
        n=0
        for day in range(2,7):
            with np.load(CACHE/f"meta{day}.npz") as a:
                i=a["input_time_idx"];t=a["target_time_idx"]
                self.assertTrue(np.array_equal(i+1,t))
                self.assertTrue(np.array_equal(t,np.arange(STARTS[day],96)+96*(day-1)))
                self.assertTrue(np.all(i>=96*(1 if day<=4 else 4)))
                if day<=4:n+=len(t)
        self.assertEqual(n,287)
        self.assertEqual(self.stats["train_load_targets"],1376133)
        self.assertNotIn("x7.npy",self.stats["files"])

    def test_mask_and_zero(self):
        pred=np.ones((3,5,82),"f")
        lag=np.zeros_like(pred);lag[0,1]=np.nan;lag[2,2,5]=np.nan
        issued=apply_public_mask(pred,lag)
        self.assertEqual(np.isnan(issued).sum(),83)
        self.assertEqual(issued[2,2,4],1.)
        self.assertTrue(np.isnan(issued[0,1]).all())

    def test_invalid_target_has_no_gradient(self):
        for fn in [lambda p,y,a:objective(p,y,a,torch.ones(82)),loss_fn]:
            p=torch.zeros(2,4,82,requires_grad=True)
            y=torch.full_like(p,3.);y[:,2,:]=torch.nan;y[0,0,55]=torch.nan
            fn(p,y,torch.zeros(())).backward()
            self.assertTrue(torch.isfinite(p.grad).all())
            self.assertTrue((p.grad[:,2,:]==0).all())
            self.assertEqual(float(p.grad[0,0,55]),0)
            self.assertNotEqual(float(p.grad[1,0,55]),0)
            self.assertEqual(float(fn(p,torch.full_like(y,torch.nan),torch.zeros(())).detach()),0)

    def test_network_output(self):
        net=Full82(self.stats,torch.tensor([1,2,3,1023]),dim=16,depth=5).eval()
        p,aux=net(torch.randn(2,4,230))
        self.assertEqual(tuple(p.shape),(2,4,82))
        self.assertTrue(torch.isfinite(net.physical(p)).all())
        self.assertEqual(len(regions()),5000)
        self.assertTrue(net.blocks[4].expert)
        self.assertEqual(net.blocks[4].ff.top_k,2)
        self.assertEqual(net.blocks[1].shift,4)
        self.assertTrue(torch.isfinite(aux))

    def test_pile_projection(self):
        x=np.random.default_rng(2).uniform(-40,160,(5,3,82)).astype("f")
        p=physical_projection(x)
        np.testing.assert_allclose(p[...,3:51:4],p[...,4:51:4]+p[...,5:51:4],atol=.0001)
        self.assertLessEqual(np.max(p[...,56::5]),100)
        self.assertGreaterEqual(np.min(p),0)
        np.testing.assert_array_equal(p[...,0],x[...,0].clip(0))

    def test_wape_missing_and_zero(self):
        r=measures(np.array([1.,np.nan,0.]),np.array([2.,500.,0.]))
        self.assertEqual(r["n"],2)
        self.assertEqual(r["WAPE"],1.)
        self.assertEqual(r["MAE"],.5)
        self.assertIsNone(measures(np.zeros(2),np.ones(2))["WAPE"])

    def test_inputs_do_not_see_future(self):
        import swin5 as sw
        old=np.load(CACHE/"x5.npy",mmap_mode="r")
        source=sw.frame
        def changed(day):
            a=source(day)
            if day==5:
                a[72:]=123456.
            return a
        with patch.object(sw,"frame",side_effect=changed):
            x,city,lag=features(5)
        # target slot73 inclusive may only depend on slots through 72.
        np.testing.assert_array_equal(x[1:73],old[:72])
        self.assertFalse(np.array_equal(x[73],old[72]))
        self.assertTrue(np.all(lag[73]==123456.))
        self.assertEqual(city.shape,(96,1))

    def test_train_only_statistics(self):
        ref=read(HERE/"runs/dws-h1/train_normalization.json")
        np.testing.assert_allclose(self.stats["x_mean"],ref["mean"],atol=1e-5)
        np.testing.assert_allclose(self.stats["x_sd"],ref["sd"],atol=1e-5)
        if (OUT/"stats.json").exists():
            st=read(OUT/"stats.json")
            self.assertEqual(st["days"],[2,3,4])
            self.assertEqual(st["n"],self.stats["y_train_counts"])
        self.assertEqual(self.stats["profile_sha256"],sha(CACHE/"train_profile.npy"))

    def test_course_input_alignment(self):
        if not (OUT/"stats.json").is_file():self.skipTest("course stats not created")
        st=read(OUT/"stats.json")
        a=np.load(CACHE/"x3.npy",mmap_mode="r")[:1]
        with np.load(CACHE/"meta3.npz") as z:mask=z["input_available"][:1]
        x,b=encode(a,mask,3,st)
        self.assertTrue(np.isfinite(x).all() and np.isfinite(b).all())
        self.assertTrue((x[...,:82][~mask]==0).all())
        self.assertTrue((b>=0).all())
        self.assertTrue(np.array_equal(b[...,0],np.expm1(a[...,107])))

if __name__=="__main__":unittest.main(verbosity=2)
