import sys
import unittest
sys.path.insert(0, 'work/agent')
from sql_guard import SQLPolicyError, validate_sql

class SQLGuardTests(unittest.TestCase):
    def test_adds_limit(self):
        result = validate_sql('SELECT * FROM ads_grid_latest WHERE xzq_name=:region')
        self.assertIn('LIMIT 500', result.sql.upper())

    def test_rejects_write(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql('DROP TABLE ads_grid_latest')

    def test_rejects_unknown_table(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql('SELECT * FROM secret_table')

    def test_rejects_multiple_statements(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql('SELECT * FROM ads_grid_latest; SELECT * FROM ads_kpi')

    def test_rejects_system_function(self):
        with self.assertRaises(SQLPolicyError):
            validate_sql('SELECT SLEEP(1) FROM ads_grid_latest')

if __name__ == '__main__':
    unittest.main()
