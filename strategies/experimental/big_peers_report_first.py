"""Mid-caps not yet reported, whose sector's big companies just reported well (slow information diffusion)."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class BigPeersReportFirst(FeatureStrategy):
    name = "big_peers_report_first"
    version = "1"
    description = ("Groups stocks by sector (implied sector ETF return = ret_60d - rs_sector_60). In each sector with "
                   "at least 30 stocks and 8+ large companies (>= $10B) that reported in the last 15 days, averages "
                   "their earnings reactions. If that average is >= +1%, buys mid-caps ($1-10B, >= $5M/day, profitable) "
                   "that have not reported this season, report in 5-25 days, and have not already jumped (20d return "
                   "<= 10%). Skips major bad news. Less-traded names rank higher. Holds through the company's own "
                   "report, 20% stop, 20% trailing stop, up to 35 trading days.")
    hypothesis = ("Large companies report first and are closely watched; their results carry sector-wide demand "
                  "information that reaches smaller, less-covered companies slowly (Hou 2007 lead-lag). Holders of "
                  "mid-caps wait for their own report before updating. Counter-evidence: late reporters can overreact "
                  "to early peers and then reverse (Thomas & Zhang 2008). The opposite group (peer_avg <= -1%) is the "
                  "required comparison: set params direction = -1.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {"direction": 1, "peer_thr": 0.01, "min_group": 30, "min_peers": 8, "big_cap": 10e9,
              "min_cap": 1e9, "peer_days_max": 15, "clip": 0.15, "min_dse": 40, "dte_min": 5, "dte_max": 25,
              "max_ret20": 0.10, "news_veto": -4, "stop": 0.20, "trail": 0.20, "max_hold": 35,
              "min_adv20": 5e6}

    def helper_peer_avg(self, t):
        p = self.params
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        r60 = self.x("ret_60d", t)
        rs = self.x("rs_sector_60", t)
        mc = self.x("market_cap", t)
        dse = self.x("days_since_earnings", t)
        er = self.x("earnings_reaction", t)
        with np.errstate(invalid="ignore"):
            imp = np.round(r60 - rs, 4)
            valid = np.isfinite(imp)
            big = (mc >= p["big_cap"]) & (dse >= 0) & (dse <= p["peer_days_max"]) & np.isfinite(er) & valid
        if not valid.any():
            return out
        _, inv = np.unique(imp[valid], return_inverse=True)
        k = int(inv.max()) + 1
        size = np.bincount(inv, minlength=k)
        gid = np.full(n, -1)
        gid[valid] = inv
        bigidx = np.where(big)[0]
        cnt = np.bincount(gid[bigidx], minlength=k)
        clipped = np.clip(er[bigidx], -p["clip"], p["clip"])
        sm = np.bincount(gid[bigidx], weights=clipped, minlength=k)
        with np.errstate(invalid="ignore", divide="ignore"):
            avg = np.where((cnt >= p["min_peers"]) & (size >= p["min_group"]), sm / np.maximum(cnt, 1), np.nan)
        out[valid] = avg[gid[valid]]
        return out

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        peer = self.helper_peer_avg(t)
        mc = self.x("market_cap", t)
        adv = self.x("adv20", t)
        dse = self.x("days_since_earnings", t)
        dte = self.x("days_to_earnings_est", t)
        r20 = self.x("ret_20d", t)
        nm = self.x("net_margin", t)
        news = self.x("news_major_5d", t)
        base = super().eligible(t)
        with np.errstate(invalid="ignore"):
            if p["direction"] >= 0:
                sig = peer >= p["peer_thr"]
            else:
                sig = peer <= -p["peer_thr"]
            ok = (base & sig & (mc >= p["min_cap"]) & (mc <= p["big_cap"]) & (adv >= p["min_adv20"])
                  & (dse >= p["min_dse"]) & (dte >= p["dte_min"]) & (dte <= p["dte_max"])
                  & (r20 <= p["max_ret20"]) & (nm > 0))
            veto = news <= p["news_veto"]
        ok = ok & ~np.nan_to_num(veto, nan=False).astype(bool)
        idx = np.where(ok)[0]
        out = np.full(n, np.nan)
        if len(idx) == 0:
            return out
        m = len(idx)
        d = max(m - 1, 1)
        pr = np.argsort(np.argsort(peer[idx])) / d
        ar = np.argsort(np.argsort(adv[idx])) / d
        out[idx] = pr + 0.5 * (1.0 - ar)
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None,
                      trail_pct=self.params["trail"], max_hold=self.params["max_hold"], tag=self.name)

    def why(self, t, j):
        return "big sector peers reported well; this mid-cap reports soon"
