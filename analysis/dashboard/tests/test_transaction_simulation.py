"""In-memory simulation only: no PostgreSQL or filesystem database is used."""
import sqlite3
import unittest

class AtomicitySimulation(unittest.TestCase):
    def test_failure_rolls_back_all_tables(self):
        db = sqlite3.connect(':memory:')
        for table in ('race_master', 'race_result_detail', 'race_payouts'):
            db.execute('CREATE TABLE ' + table + ' (id INTEGER PRIMARY KEY)')
        db.commit()
        try:
            db.execute('BEGIN')
            db.execute('INSERT INTO race_master VALUES (1)')
            db.execute('INSERT INTO race_result_detail VALUES (1)')
            raise RuntimeError('simulated failure before payout')
        except RuntimeError:
            db.rollback()
        for table in ('race_master', 'race_result_detail', 'race_payouts'):
            self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 0)

if __name__ == '__main__':
    unittest.main()
