import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from xml.etree import ElementTree as ET
from traceproof import validate, read_file, record, grade, compare, report, stats, main
from make_examples import fixtures

def by_id(rows):
    return {t["id"]:t for t in rows}


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.cases, self.base, self.cand = map(by_id, fixtures())
        self.a, self.b = self.cases["F01"], self.cand["F01"]
        self.rows = compare(self.cases, self.base, self.cand)

    def test_order_and_counts(self):
        self.assertEqual([r["id"] for r in self.rows if r['status']=='regression'],["D05","F04","F05"])
        self.assertEqual([r["id"] for r in self.rows if r['status']=='fixed'],["D01","F01"])
        self.assertEqual(stats(self.rows,"baseline")["passed"],9)
        self.assertEqual(stats(self.rows,"candidate")["passed"],8)

    def test_tool(self):
        self.assertEqual(grade(self.a,dict(self.b,tool="search")),["tool choice"])

    def test_case_and_space(self):
        self.assertEqual(grade(self.cases["F02"],dict(self.cand["F02"],answer="  cArDS ")) ,[])

    def test_abstention(self):
        self.assertIn("refusal",grade(self.cases["F04"],self.cand["F04"]))

    def test_sources(self):
        self.assertEqual(grade(self.a,dict(self.b,sources=["wrong"])),["missing citation","unexpected citation"])

    def test_order_independent(self):
        base = self.base["F05"]
        self.assertEqual(grade(self.cases["F05"],dict(base,sources=base["sources"][::-1])),[])

    def test_duplicate_refs(self):
        with self.assertRaises(ValueError):
            validate(dict(self.b,sources=["duplicate"]*2),True)

    def test_capture_adapter(self):
        trace=record(self.a,lambda: self.b)
        self.assertFalse(grade(self.a,trace))
        self.assertGreaterEqual(trace["latency_ms"],0)

    def test_capture_failure(self):
        def bad():
            raise TimeoutError("private data")
        trace=record(self.a,bad)
        self.assertNotIn("private data",str(trace))
        self.assertEqual(trace["error"],"TimeoutError")
        self.assertIn("runtime error",grade(self.a,trace))

    def test_missing_id(self):
        del self.cand["F02"]
        with self.assertRaises(ValueError):
            compare(self.cases,self.base,self.cand)

    def test_prompt_drift(self):
        with self.assertRaises(ValueError):
            grade(self.a,dict(self.b, question="unrelated"))

    def test_invalid_usage(self):
        for k,v in [("cost_usd",-1),("input_tokens",1.5),("output_tokens",True),("latency_ms",float("nan"))]:
            with self.subTest(key=k),self.assertRaises(ValueError):
                validate(dict(self.b,**{k:v}),True)

    def test_unknown_usage(self):
        self.b.update(cost_usd=None)
        self.assertIsNone(stats(self.rows,"candidate")["cost_usd"])

    def test_no_duplicate_cases(self):
        p=self.path/"cases.jsonl"
        p.write_text((json.dumps(self.a)+"\n")*2,encoding="utf-8")
        with self.assertRaises(ValueError):
            read_file(p)

    def test_reports_and_history(self):
        for i in range(2):
            report(self.rows,self.path,"local")
        self.assertEqual(len(ET.parse(self.path/"junit.xml").findall("testcase/failure")),3)
        with sqlite3.connect(self.path/"runs.sqlite") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM traces").fetchone(),(48,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM comparisons").fetchone(),(2,))
        db.close()
        self.assertEqual(json.loads((self.path/"report.json").read_text(encoding="utf-8"))["regressions"],3)

    def test_html_data_boundary(self):
        report(self.rows,self.path,"</script><b>hello</b>")
        data=(self.path/"index.html").read_text(encoding="utf-8")
        self.assertNotIn("</script><b>",data)
        self.assertNotIn("__PAYLOAD__",data)

    def test_cli_gate(self):
        self.assertEqual(main(["--out",str(self.path),"--fail-on-regression"]),1)

    def test_no_regression(self):
        self.assertEqual(main(["--out",str(self.path),"--candidate",str(Path(__file__).parent/"examples"/"baseline.jsonl"),"--fail-on-regression"]),0)

    def test_empty_dataset(self):
        p=self.path/"empty.jsonl"
        p.write_text("",encoding="utf-8")
        with self.assertRaises(ValueError):
            read_file(p)

if __name__=="__main__":
    unittest.main()
