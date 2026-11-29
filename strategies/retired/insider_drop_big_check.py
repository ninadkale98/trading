"""Large insider purchase (relative to company value) shortly after a punished earnings report."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class InsiderDropBigCheck(FeatureStrategy):
    name = "insider_drop_big_check"
    version = "1"
    description = ("After an earnings report the stock fell 5-30% relative to the market (2-40 trading days ago), a new "
                   "insider buyer appeared in the last 5 trading days (1-4 buyers in 90 days), and the net insider "
                   "purchase is at least 1 basis point of market cap (and under 1%, to drop data errors). Company "
                   "worth >= $500M, trading >= $2M/day, next report more than 20 days away. Only the first qualifying "
                   "day per report. Biggest purchase relative to company value ranks first. 25% stop, hold up to 80 "
                   "trading days, held through the next report.")
    hypothesis = ("Larger insider purchases carry more information (Seyhun, Lakonishok-Lee). A token buy after a bad "
                  "report is often a show of support, while a purchase worth a meaningful fraction of company value "
                  "is a costly, visible bet that the selloff overshot. Sellers on the other side are headline "
                  "sellers and quality/momentum funds cutting after the miss. Tests whether purchase size is the "
                  "active ingredient of the parent idea.")
    needs_fundamentals = True
    min_adv = 2_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {"react_lo": -0.30, "react_hi": -0.05, "dse_min": 2, "dse_max": 40, "fresh_days": 5,
              "min_buyers": 1, "max_buyers": 4, "min_net": 0.0001, "max_net": 0.01,
              "min_mcap": 5e8, "min_adv20": 2e6, "min_dte": 20, "stop": 0.25, "max_hold": 80}

    def helper_qualify(self, s):
        p = self.params
        n = len(self.m.symbols)
        if s < p["fresh_days"]:
            return np.zeros(n, dtype=bool)
        f = self.f
        now = f["insider_buyers_90d"][s]
        before = f["insider_buyers_90d"][s - p["fresh_days"]]
        react = f["earnings_reaction"][s]
        dse = f["days_since_earnings"][s]
        net = f["insider_net_buy_90d"][s]
        with np.errstate(invalid="ignore"):
            ok = ((react >= p["react_lo"]) & (react <= p["react_hi"])
                  & (dse >= p["dse_min"]) & (dse <= p["dse_max"])
                  & (now > np.nan_to_num(before))
                  & (now >= p["min_buyers"]) & (now <= p["max_buyers"])
                  & (net >= p["min_net"]) & (net <= p["max_net"])
                  & (f["market_cap"][s] >= p["min_mcap"])
                  & (f["adv20"][s] >= p["min_adv20"])
                  & (f["days_to_earnings_est"][s] > p["min_dte"]))
        return ok

    def eligible(self, t):
        return super().eligible(t) & self.helper_qualify(t)

    def score(self, t):
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        ok = self.eligible(t)
        if not ok.any():
            return out
        dse = self.f["days_since_earnings"][t]
        first = ok.copy()
        maxk = int(min(self.params["dse_max"], t))
        for k in range(1, maxk + 1):
            with np.errstate(invalid="ignore"):
                same = dse >= k
            cand = first & same
            if not cand.any():
                continue
            prev = self.helper_qualify(t - k)
            with np.errstate(invalid="ignore"):
                same_report = np.abs(self.f["days_since_earnings"][t - k] - (dse - k)) < 0.5
            first = first & ~(prev & same_report & same)
        net = self.f["insider_net_buy_90d"][t]
        return np.where(first, net, out)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]),
                      max_hold=self.params["max_hold"], tag=self.name)
