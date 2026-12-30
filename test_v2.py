import unittest

from factor_lab import ranks,partial,hac,neutral,label_paths,Panel
from portfolio_v2 import Account,ticket,choose
from rosh import settings,aligned
from simulation import Bar
from warehouse import adjustment
from test_lab import batch,engine,dates


class Rosh(unittest.TestCase):
    def setUp(self):
        self.cfg = settings()
        self.days = dates(10)
        self.row = dict(id="A",day=self.days[0],sector="IT",liquidity=1e9,rdel=.9,delivery=24.99,
                        rvol=1.2,signal="0",ret=.001,excess=.003)
        self.bar = Bar("A","IT",100,100,100,1,0,0)
        self.acc = Account(self.cfg,"FLOW-002")

    def test_fractional_dividend(self):
        self.assertEqual(adjustment("DIVIDEND-RE .75 PER SHAre"),(1,.75))
        self.assertEqual(adjustment("DIVIDEND-RS.75 PER SHARE"),(1,75))

    def test_quarantined_calendar(self):
        dates = self.days[:3]
        source = [(dates[0],{"A":1}), (dates[2],{"B":2})]
        self.assertEqual(list(aligned(dates,source,{dates[1]:.98}))[1],(dates[1],{}))
        with self.assertRaises(ValueError):
            list(aligned(dates,source,{}))

    def test_price_only_and_quarantine(self):
        data = batch().splitlines()
        data[120] = data[120].replace(" 102 "," 100 ").replace(" 1 0 0 0"," 1 5 0 0")
        self.assertEqual(engine("\n".join(data))[0]["signal"],"0")
        data[120] = data[120][:-1]+"2"
        self.assertFalse(any(r["id"]=="A" for r in engine("\n".join(data))))

    def test_002(self):
        self.assertIn("FLOW-002",choose(self.row,self.cfg))
        for change in [dict(ret=0),dict(delivery=25),dict(rvol=1),dict(excess=0),dict(signal="1")]:
            self.assertNotIn("FLOW-002",choose(self.row|change,self.cfg))

    def advance(self,i,bar=None):
        self.acc.step(i,self.days[i],{"A":bar or self.bar},[self.row] if i==0 else [])

    def test_cash_conservation(self):
        self.advance(0)
        self.advance(1)
        cash = self.acc.cash
        self.advance(2,self.bar._replace(split=1.5,dividend=1,close=67))
        self.assertEqual(self.acc.held["A"]["qty"],298)
        self.assertEqual(self.acc.dividends,298)
        self.assertEqual(self.acc.count["FRACTION"],1)
        for i in range(3,7):
            self.advance(i)
            self.assertEqual(self.acc.cash,cash)
        self.advance(7)
        self.assertGreater(self.acc.cash,cash)
        self.assertAlmostEqual(self.acc.cash+298,self.acc.nav)

    def test_no_stale_mark(self):
        self.advance(0)
        self.advance(1)
        self.acc.step(2,self.days[2],{},[])
        self.assertEqual(self.acc.nav,self.acc.cash)
        self.assertEqual(self.acc.count["RESERVE"],1)

    def test_traded_parent_survives_rights(self):
        self.cfg["rights"] = {(self.days[2],"A")}
        self.advance(0)
        self.advance(1)
        self.advance(2,self.bar._replace(event=2,close=90))
        self.assertEqual(self.acc.count["RIGHTS_UNUSED"],1)
        self.assertEqual(self.acc.held["A"]["mark"],199*90)

    def test_strict_band(self):
        self.acc.strict = True
        self.advance(0)
        self.advance(1,self.bar._replace(blocked=4))
        self.assertFalse(self.acc.held)
        self.assertEqual(self.acc.cash,100000)

    def test_demerger_does_not_release_cash_on_ex_date(self):
        key = "INE034A01011"
        self.acc.step(0,"2018-11-26",{},[self.row|{"id":key,"day":"2018-11-26"}])
        self.acc.step(1,"2018-11-27",{key:self.bar},[])
        cash = self.acc.cash
        self.acc.step(2,"2018-11-28",{key:self.bar._replace(event=2,close=40)},[])
        self.assertEqual(cash,self.acc.cash)
        self.assertEqual(self.acc.claims["INE955V01021"]["qty"],39)
        self.assertEqual(self.acc.claims["INE294Z01018"]["qty"],7)
        self.assertEqual(self.acc.nav,cash+199*40)
        self.acc.step(5,"2018-12-03",{key:self.bar._replace(close=41)},[])
        self.acc.step(6,"2019-03-18",{"INE294Z01018":self.bar},[])
        self.assertEqual(self.acc.count["SELL"],2)
        self.assertEqual(len(self.acc.claims),1)

    def test_delayed_event_and_exit(self):
        path = [(d,self.bar) for d in self.days]
        path[5] = (self.days[5],self.bar._replace(blocked=2))
        path[6] = (self.days[6],self.bar._replace(event=1))
        net,flag,status = ticket(self.cfg,path,2)
        self.assertEqual((flag,status),(1,"late"))
        self.assertLess(net,0)
        self.assertEqual(ticket(self.cfg,path[:6],1)[2],"censored")
        self.assertEqual(ticket(self.cfg,path,1)[0],net)

    def test_forward(self):
        panel = Panel(self.cfg)
        market = {d:{"A":self.bar} for d in self.days}
        market[self.days[1]]["A"] = self.bar._replace(open=50,close=50,split=2,dividend=12)
        market[self.days[2]]["A"] = self.bar._replace(close=25,split=2,dividend=1)
        labels = label_paths(self.cfg,self.days,0,market,{"A":self.row},panel.coverage)
        self.assertEqual(labels[1][0][1],0)
        self.assertAlmostEqual(labels[5][0][1],3.04)
        market[self.days[3]]["A"] = self.bar._replace(event=2)
        labels = label_paths(self.cfg,self.days,0,market,{"A":self.row},panel.coverage)
        self.assertFalse(labels[5])

    def test_statistics(self):
        self.assertEqual(ranks([1,4,1,2]),[.5,3,.5,2])
        self.assertEqual(neutral([1.,3.,5.],{"A":[0,1],"B":[2]}),[-1.,1.,0.])
        self.assertAlmostEqual(partial([2,0,-2,0],[0,2,0,-2],[[1,1,-1,-1]]),-1)
        self.assertIsNone(hac([1]*15)["low"])
        self.assertEqual(hac([0]*100)["high"],0)
