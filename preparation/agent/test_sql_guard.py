"""Static policy tests. No client connection and no SQL execution."""
import unittest
from sql_guard import SQLPolicyError, validate_sql
from sql_schema import ALLOWED
from sql_supplement import context_for, verify_candidate


class SQLGuardTests(unittest.TestCase):
    def test_adds_limit(self):
        result = validate_sql("SELECT grid_id FROM ads_grid_heatmap WHERE xzq_name=:region",
                              {"region": "杨浦区"})
        self.assertTrue(result.rewritten_limit)
        self.assertIn("LIMIT 500", result.sql)
        self.assertIn("cpw_app.ads_grid_heatmap", result.sql)
        self.assertNotIn("杨浦区", result.sql)
        self.assertIn("%(region)s", result.driver_sql)

    def test_rejects_write(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql("DROP TABLE ads_grid_heatmap")

    def test_rejects_unknown_table(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql("SELECT grid_id FROM secret_table")

    def test_rejects_multiple_statements(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql("SELECT dt FROM ads_grid_heatmap; SELECT dt FROM ads_kpi")

    def test_rejects_system_function(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql("SELECT SLEEP(1) FROM ads_grid_heatmap")

    def test_table_column_contract(self):
        self.assertEqual(len(ALLOWED), 18)
        for table, fields in ALLOWED.items():
            with self.subTest(table=table):
                checked = validate_sql(f"SELECT {', '.join(sorted(fields))} FROM {table}")
                self.assertEqual(set(checked.columns), fields)
        for sql in ("SELECT grid_id FROM ads_kpi", "SELECT * FROM ads_kpi",
                    "SELECT dt FROM other.ads_kpi", "SELECT ack_by FROM rt_alert",
                    "SELECT charge_load FROM ads_grid_heatmap", "SELECT dt FROM ads_grid_latest"):
            with self.subTest(sql=sql), self.assertRaises(SQLPolicyError):
                validate_sql(sql)
        with self.assertRaises(SQLPolicyError):
            validate_sql("SELECT dt FROM ads_kpi", allowed_tables={"ads_quality"})

    def test_bind_names_types_and_values(self):
        sql = "SELECT dt FROM ads_kpi WHERE dt=:day"
        for params in ({}, {"day": None}, {"day": "20260907", "unused": 1},
                       {"day": True}, {"day": float("nan")}, {"day": ["20260907"]}):
            with self.subTest(params=params), self.assertRaises(SQLPolicyError):
                validate_sql(sql, params)
        with self.assertRaises(SQLPolicyError):
            validate_sql("SELECT dt FROM ads_kpi WHERE dt=20260907")
        self.assertEqual(validate_sql(sql, {"day": "20260907"}).params, {"day": "20260907"})

    def test_bounded_queries(self):
        for suffix, params in (("LIMIT 501", {}), ("LIMIT :n", {"n": 1000}),
                               ("LIMIT :n", {"n": -1}), ("LIMIT :n", {"n": "20"}),
                               ("LIMIT 5 OFFSET 1", {})):
            with self.subTest(suffix=suffix), self.assertRaises(SQLPolicyError):
                validate_sql("SELECT dt FROM ads_kpi " + suffix, params)
        sql = "SELECT dt, COUNT(*) AS n FROM ads_grid_heatmap GROUP BY dt"
        self.assertTrue(validate_sql(sql).sql.endswith("LIMIT 500"))
        self.assertFalse(validate_sql(sql + " LIMIT :n", {"n": 7}).rewritten_limit)

    def test_reviewed_join(self):
        base = "SELECT g.grid_id FROM ads_grid_heatmap g JOIN ads_grid_15min p"
        good = base + " ON g.dt=p.dt AND g.grid_id=p.grid_id"
        self.assertEqual(len(validate_sql(good).tables), 2)
        for query in (base, base + " ON g.dt=p.dt", good.replace("g.grid_id FROM", "grid_id FROM")):
            with self.subTest(query=query), self.assertRaises(SQLPolicyError):
                validate_sql(query)

    def test_model_contract(self):
        table = "ads_region_series"
        expected = "SELECT MAX(charge_load_kw) AS max_kw FROM ads_region_series WHERE dt=:dt LIMIT :n"
        params = {"dt": "20260907", "n": 1}
        self.assertTrue(verify_candidate(expected, expected, params, table).startswith("SELECT"))
        for query in (expected.replace("MAX", "MIN"), expected.replace("dt=:dt", "region_key=:dt"),
                      expected.replace(" LIMIT :n", "")):
            with self.subTest(query=query), self.assertRaises(SQLPolicyError):
                verify_candidate(query, expected, params, table)
        for name in ("ads_grid_15min", "ads_region_series", "ads_street_series"):
            context = context_for(name)
            self.assertIn(name, context)
            self.assertTrue(4 <= len(context) <= 6)
            self.assertTrue(all(set(info["字段"]) <= ALLOWED[t] for t, info in context.items()))


if __name__ == "__main__":
    unittest.main()
