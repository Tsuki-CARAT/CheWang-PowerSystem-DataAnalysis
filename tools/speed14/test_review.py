"""Offline negative controls. All changes are in memory, never alter the evidence."""
import json
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

from review import verify

folder = Path(__file__).resolve().parents[2]/"delivery/18.14-验收"


class EvidenceChecks(unittest.TestCase):
    def check_change(self, name, transform):
        original = Path.read_text
        source = original(folder/name, encoding="utf-8-sig")
        changed = transform(source)
        self.assertNotEqual(source,changed)

        def substitute(p, *args, **kwargs):
            if p==folder/name:
                return changed
            return original(p,*args,**kwargs)

        with patch.object(Path,"read_text",substitute):
            return verify(folder)

    def test_original(self):
        self.assertTrue(verify(folder)["passed"])

    def test_over_budget(self):
        def late(text):
            seen = 0
            lines=text.splitlines()
            for index,line in enumerate(lines):
                event=json.loads(line)
                if event["kind"]=="draw":
                    seen+=1
                    if seen==14:
                        event["epoch"]+=3000
                        lines[index]=json.dumps(event)
                        break
            return "\n".join(lines)
        result=self.check_change("ui.jsonl",late)
        self.assertFalse(result["passed"])
        self.assertIn("draw_continuity",result["run"]["issues"])

    def test_wrong_quantity(self):
        def missing(text):
            rows=text.splitlines()
            first=json.loads(rows[0])
            first["received"]-=1
            rows[0]=json.dumps(first)
            return "\n".join(rows)
        result=self.check_change("commits.jsonl",missing)
        self.assertFalse(result["passed"])
        self.assertIn("sampling",result["run"]["issues"])

    def test_source_digest(self):
        def mismatch(text):
            rows=json.loads(text)
            rows[0]["digest"]="00"*32
            return json.dumps(rows)
        with self.assertRaisesRegex(ValueError,"input mismatch"):
            self.check_change("wire.json",mismatch)

    def test_grid(self):
        def mismatch(text):
            grids=json.loads(text)
            grids["69"]["dirty"]=1
            return json.dumps(grids)
        result=self.check_change("grids.json",mismatch)
        self.assertFalse(result["passed"])
        self.assertIn("grid_fields",result["run"]["issues"])


if __name__=="__main__":
    unittest.main(verbosity=2)
