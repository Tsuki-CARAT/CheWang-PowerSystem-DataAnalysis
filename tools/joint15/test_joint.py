"""Offline acceptance verifier negative controls. Evidence is never modified."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools/joint15"))
from verify_joint import assess

FOLDER=ROOT/"delivery/18.15-验收"


class JointReviewTests(unittest.TestCase):
    def mutate(self,name,transform):
        original=Path.read_text
        text=original(FOLDER/name,encoding="utf-8-sig")
        changed=transform(text)
        self.assertNotEqual(text,changed)
        def read(path,*args,**kwargs):
            if path==FOLDER/name:return changed
            return original(path,*args,**kwargs)
        with patch.object(Path,"read_text",read):
            return assess(FOLDER)

    def test_original(self):
        self.assertTrue(assess(FOLDER)["passed"])

    def test_slow_frame(self):
        def slow(text):
            lines=text.splitlines()
            n=0
            for i,line in enumerate(lines):
                row=json.loads(line)
                if row["kind"]=="draw":
                    n+=1
                    if n==10:
                        row["epoch"]+=4000
                        lines[i]=json.dumps(row)
                        break
            return "\n".join(lines)
        result=self.mutate("ui.jsonl",slow)
        self.assertFalse(result["passed"])

    def test_wrong_output_quantity(self):
        def bad(text):
            rows=text.splitlines()
            x=json.loads(rows[0]);x["received"]-=1
            rows[0]=json.dumps(x)
            return "\n".join(rows)
        result=self.mutate("commits.jsonl",bad)
        self.assertFalse(result["passed"])

    def test_wrong_model_prediction(self):
        def bad(text):
            rows=text.splitlines()
            x=json.loads(rows[0]);x["full82"]["pred_kw"]=99
            rows[0]=json.dumps(x)
            return "\n".join(rows)
        result=self.mutate("joint.jsonl",bad)
        self.assertFalse(result["passed"])

    def test_wrong_grid_source(self):
        def bad(text):
            x=json.loads(text);x["69"]["dirty"]+=1
            return json.dumps(x)
        result=self.mutate("grids.json",bad)
        self.assertFalse(result["passed"])


if __name__=="__main__":
    unittest.main(verbosity=2)
