"""Earnings gap up that held and extended into the close on the reaction day (institutional confirmation), bought 2-10 days later."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class GapHoldBeat(FeatureStrategy):
    name = "gap_hold_beat"
    version = "1"
    description = ("Looks for stocks whose earnings reaction day (2-10 trading days ago) gapped up at least 2%, beat SPY by "
                   "3-25%, traded on 1.5x+ volume and then closed above its open (the gap held and extended). The stock "
                   "has not given back more than 3% since, is worth at least $1B, trades at least $5M/day, has "
                   "non-negative revenue growth, and no known miss, lowered guidance, bad release tone or major bad news. "
                   "Only the first eligible day per report. Hold up to 55 trading days with 20% stop and 20% trailing "
                   "stop, sell before the next report. Param fade=1 runs the comparison group (gap faded intraday).")
    hypothesis = ("The opening gap is set by overnight and retail orders; the move from open to close shows whether "
                  "institutions agree (overnight and intraday returns come from different traders, Lou, Polk & Skouras "
                  "2019). A gap that holds and extends means institutions bought all session and keep building positions "
                  "for weeks; a gap that fades means they sold into the open. Plain gap+volume rules failed before, so "
                  "the new ingredient is the intraday path of the reaction day. Risk: retail gap buyers and short-term "
                  "traders sell at the first wobble.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"dse_min": 2, "dse_max": 10, "react_min": 0.03, "react_cap": 0.25, "gap_min": 0.02,
              "intraday_min": 0.005, "intraday_cap": 0.10, "fade_max": -0.02, "rvol_min": 1.5,
              "hold_min": -0.03, "min_mcap": 1e9, "min_adv20": 5e6, "min_days_next": 30, "stop": 0.2,
              "trail": 0.2, "exit_days_to_earn": 3, "max_hold": 55, "fade": 0}

    def helper_at(self, name, t, r):
        arr = self.f[name]
        return arr[r, np.arange(arr.shape[1])]

    def helper_intraday(self, r):
        g = self.helper_at("gap", 0, r)
        rt = self.helper_at("ret_1d", 0, r)
        return (1 + rt) / (1 + g) - 1

    def helper_cond(self, t, r, ok_r):
        """Eligibility of each stock on day t given reaction-day index r (array)."""
        p = self.params
        n = len(self.m.symbols)
        fade = p["fade"] == 1
        with np.errstate(invalid="ignore", divide="ignore"):
            dse = t - r
            ok = ok_r & (dse >= p["dse_min"]) & (dse <= p["dse_max"])
            ok &= self.x("days_to_earnings_est", t) > p["min_days_next"]
            react = self.helper_at("earnings_reaction", t, r)
            gap = self.helper_at("gap", t, r)
            intra = self.helper_intraday(r)
            rv = self.helper_at("rvol", t, r)
            ok &= (react >= p["react_min"]) & (react <= p["react_cap"]) & (gap >= p["gap_min"])
            ok &= rv >= p["rvol_min"]
            if fade:
                ok &= intra <= p["fade_max"]
            else:
                ok &= intra >= p["intraday_min"]
                cr = self.helper_at("close", t, r)
                ok &= self.m.close[t] >= (1 + p["hold_min"]) * cr
            ok &= (self.x("market_cap", t) >= p["min_mcap"]) & (self.x("adv20", t) >= p["min_adv20"])
            ok &= self.x("rev_growth_q", t) >= 0
            ok &= ~(self.x("eps_surprise_px", t) < 0)
            ok &= ~(self.x("guidance_change", t) == -1)
            ok &= ~(self.x("release_tone", t) < 0)
            ok &= ~(self.x("news_major_5d", t) <= -4)
        return ok

    def helper_r(self, t):
        dse = self.x("days_since_earnings", t)
        valid = np.isfinite(dse)
        r = np.where(valid, t - np.nan_to_num(dse), 0).astype(int)
        valid &= (r >= 0) & (r <= t)
        r = np.clip(r, 0, max(t, 0))
        return r, valid

    def helper_pct(self, x):
        out = np.full(len(x), np.nan)
        idx = np.where(np.isfinite(x))[0]
        if len(idx) == 0:
            return out
        if len(idx) == 1:
            out[idx] = 1.0
            return out
        order = np.argsort(x[idx], kind="stable")
        ranks = np.empty(len(idx))
        ranks[order] = np.arange(len(idx))
        out[idx] = ranks / (len(idx) - 1)
        return out

    def eligible(self, t):
        base = super().eligible(t)
        r, valid = self.helper_r(t)
        ok = base & self.helper_cond(t, r, valid)
        dse = self.x("days_since_earnings", t)
        p = self.params
        # only the first eligible day per report
        for k in range(1, p["dse_max"] - p["dse_min"] + 1):
            tp = t - k
            if tp < 0:
                break
            same = valid & ((t - r - k) >= p["dse_min"])
            if not same.any():
                break
            prev = self.helper_cond(tp, r, same) & same
            ok &= ~prev
        return ok

    def score(self, t):
        n = len(self.m.symbols)
        if t < 1:
            return np.full(n, np.nan)
        ok = self.eligible(t)
        if not ok.any():
            return np.full(n, np.nan)
        r, _ = self.helper_r(t)
        intra = np.minimum(self.helper_intraday(r), self.params["intraday_cap"])
        react = self.helper_at("earnings_reaction", t, r)
        a = np.where(ok, intra, np.nan)
        b = np.where(ok, react, np.nan)
        s = (self.helper_pct(a) + self.helper_pct(b)) / 2.0
        return np.where(ok, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None,
                      trail_pct=self.params["trail"], max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        d = self.x("days_to_earnings_est", t)
        out = []
        for s in held:
            i = idx.get(s)
            if i is None:
                continue
            v = d[i]
            if np.isfinite(v) and v <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def why(self, t, j):
        r, _ = self.helper_r(t)
        i = self.helper_intraday(r)[j]
        return "gap held: reaction-day open-to-close %+.1f%%" % (100 * i)
