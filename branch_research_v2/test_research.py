import unittest,sqlite3,tempfile
from pathlib import Path
from datetime import date,timedelta
from branch_research_v2.research import analyze,stats,import_csv,known_before,SOURCE

class Tests(unittest.TestCase):
    def test_missing_not_zero(self):
        x=stats({'2026-10-01':5},['2026-10-01','2026-10-02'])
        self.assertIsNone(x['positive_streak_observed'])
        self.assertIsNone(x['latest_session_net_lots'])
        self.assertTrue(x['windows']['5']['net_is_partial'])
        self.assertEqual(x['windows']['5']['net_lots'],5)
    def test_streak_gap(self):
        self.assertEqual(stats({'a':9,'c':3},['a','b','c'])['positive_streak_observed'],1)
    def test_timestamp(self):
        self.assertTrue(known_before('2026-10-01T23:00:00+08:00','2026-10-02'))
        self.assertFalse(known_before('2026-10-02T09:01:00+08:00','2026-10-02'))
        self.assertFalse(known_before('2026-10-01T12:00:00','2026-10-02'))
    def test_archive(self):
        db=sqlite3.connect(':memory:')
        db.executescript('''
        CREATE TABLE ranking(day,code,branch,broker,name,buy,sell,net,side,collected_at);
        CREATE TABLE history(day,code,branch,broker,buy,sell,net);
        CREATE TABLE official_prices(day,code,close,volume);
        CREATE TABLE stock_status(day,code,status);
        ''')
        dates=[(date(2026,10,1)+timedelta(days=i)).isoformat() for i in range(25)]
        db.executemany("INSERT INTO official_prices VALUES (?,?,?,?)",[(d,'2330',100+i,100000) for i,d in enumerate(dates)])
        db.execute("INSERT INTO ranking VALUES (?,?,?,?,?,?,?,?,?,?)",(dates[1],'2330','1','9','test',9,1,8,'buy',dates[1]+'T18:00:00+08:00'))
        db.execute("INSERT INTO history VALUES (?,?,?,?,?,?,?)",(dates[2],'2330','1','9',5,2,3))
        db.execute("INSERT INTO history VALUES (?,?,?,?,?,?,?)",(dates[-1],'2330','1','9',5,2,3))
        r=analyze(db,dates[15],['2330','3014'])
        self.assertEqual(r['summary']['stocks_with_rankings'],1)
        self.assertEqual(r['summary']['stocks_with_branch_records'],1)
        self.assertFalse(r['live_ready'])
        b=r['stocks']['2330']['branches'][0]
        self.assertEqual(b['latest_evidence_date'],dates[2])
        self.assertEqual(b['historical_association']['5']['nonoverlap_samples'],1)
        self.assertEqual(b['historical_association']['20']['nonoverlap_samples'],0)
        self.assertIsNone(b['latest_session_net_lots'])
    def test_import_idempotent_and_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.csv';db=Path(td)/'private.sqlite'
            head='date,symbol,branch_id,branch_name,buy_lots,sell_lots,net_lots\n'
            p.write_text(head+'2026-10-01,2330,999,X,5,2,3\n')
            with self.assertRaises(ValueError):import_csv(db,p,'new','', '2026-10-01')
            self.assertEqual(import_csv(db,p,'new','permission-ref','2026-10-01'),1)
            self.assertEqual(import_csv(db,p,'new','permission-ref','2026-10-01'),1)
            p.write_text(head+'2026-10-01,2330,999,X,8,2,6\n')
            with self.assertRaises(ValueError):import_csv(db,p,'new','permission-ref','2026-10-01')
            self.assertEqual(sqlite3.connect(db).execute("select count(*) from daily").fetchone()[0],1)
    def test_import_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.csv';db=Path(td)/'private.sqlite'
            p.write_text('date,symbol,branch_id,branch_name,buy_lots,sell_lots,net_lots\n2026-10-01,2330,999,X,5,1,9\n')
            with self.assertRaises(ValueError):import_csv(db,p,'new','permission-ref','2026-10-01')
            with self.assertRaises(ValueError):import_csv(db,p,SOURCE,'permission-ref','2026-10-01')
if __name__=='__main__': unittest.main()
