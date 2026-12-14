"""Earlier-than-last-year earnings report with a good market reaction: timing signals management confidence, drift follows."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class EarlyReportBeat(FeatureStrategy):
    name = "early_report_beat"
    version = "1"
    description = ("Finds companies that reported earnings at least 5 trading days EARLIER than a year ago (report dates "
                   "traced back through 4 prior reports), where the stock reacted +1% to +25% vs SPY, revenue grew, "
                   "company worth >= $1B, trading >= $5M/day, next report >30 days away, and no negative surprise, "
                   "lowered guidance, bad release tone or major bad news. Enters 2-10 days after the report (first "
                   "eligible day only). 20% stop, 20% trailing stop, exits before the next report, max 55 days. "
                   "Parameter late=1 flips to the late-reporter comparison group.")
    hypothesis = ("Companies control their report date: managers with good news tend to report earlier and those with bad "
                  "news delay (Johnson & So 2018). Investors and analysts underweight the timing and focus on the numbers. "
                  "When an early report is also received well, slow analyst revisions should produce drift over the next "
                  "1-2 months. Late reporters with the same reaction should do clearly worse.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"late": 0, "min_days": 5, "min_react": 0.01, "max_react": 0.25, "min_mcap": 1e9,
              "min_adv20": 5e6, "min_to_next": 30, "stop": 0.20, "trail": 0.20, "max_hold": 55,
              "exit_days": 3, "min_step": 40, "max_step": 100, "min_gap": 200, "max_gap": 300}

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def helper_cond(self, t):
        p = self.params
        n = len(self.m.symbols)
        nan = np.full(n, np.nan)
        dse_all = self.f["days_since_earnings"]
        ds = np.asarray(dse_all[t], dtype=float)
        with np.errstate(invalid="ignore"):
            ok = (ds >= 2) & (ds <= 10)
        if not ok.any() or t < 300:
            return np.zeros(n, dtype=bool), nan
        cols = np.arange(n)
        R = np.where(ok, t - np.nan_to_num(ds), -1).astype(np.int64)
        R0 = R.copy()
        good = ok.copy()
        for _ in range(4):
            prev = np.clip(R - 1, 0, t)
            g = np.asarray(dse_all[prev, cols], dtype=float)
            with np.errstate(invalid="ignore"):
                step = g + 1
                good &= (R >= 1) & (step >= p["min_step"]) & (step <= p["max_step"])
            R = np.where(good, R - np.nan_to_num(step).astype(np.int64), -1)
        gap = (R0 - R).astype(float)
        with np.errstate(invalid="ignore"):
            good &= (gap >= p["min_gap"]) & (gap <= p["max_gap"])
        early = 252.0 - gap
        react = np.asarray(self.f["earnings_reaction"][R0.clip(0, t), cols], dtype=float)
        with np.errstate(invalid="ignore"):
            if p["late"]:
                timing = early <= -p["min_days"]
            else:
                timing = early >= p["min_days"]
            c = good & timing & (react >= p["min_react"]) & (react <= p["max_react"])
            c &= self.f["rev_growth_q"][t] >= 0
            c &= self.f["market_cap"][t] >= p["min_mcap"]
            c &= self.f["adv20"][t] >= p["min_adv20"]
            c &= self.f["days_to_earnings_est"][t] > p["min_to_next"]
            c &= ~(self.f["eps_surprise_px"][t] < 0)
            c &= ~(self.f["guidance_change"][t] == -1)
            c &= ~(self.f["release_tone"][t] < 0)
            c &= ~(self.f["news_major_5d"][t] <= -4)
        return c, np.where(c, early, np.nan), np.where(c, react, np.nan)

    def helper_pct(self, x):
        n = len(x)
        if n == 1:
            return np.array([0.5])
        order = np.argsort(x, kind="stable")
        r = np.empty(n)
        r[order] = np.arange(n)
        return r / (n - 1)

    def score(self, t):
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        if t < 301:
            return out
        res = self.helper_cond(t)
        c = res[0]
        if not c.any():
            return out
        prev = self.helper_cond(t - 1)[0]
        first = c & ~prev
        first &= self.eligible(t)
        idx = np.where(first)[0]
        if len(idx) == 0:
            return out
        early = res[1][idx]
        react = res[2][idx]
        if self.params["late"]:
            e = np.minimum(-early, 15.0)
        else:
            e = np.minimum(early, 15.0)
        r = np.minimum(react, 0.25)
        out[idx] = 0.5 * (self.helper_pct(e) + self.helper_pct(r)) + 1.0
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        idx = {}
        for i, s in enumerate(self.m.symbols):
            idx[s] = i
        d = self.f["days_to_earnings_est"][t]
        out = []
        for s in held:
            if isinstance(s, str) and s in idx:
                v = d[idx[s]]
                if v == v and v <= self.params["exit_days"]:
                    out.append(s)
        return out

    def why(self, t, j):
        res = self.helper_cond(t)
        return "reported %.0f days earlier than last year, reaction %+.1f%%" % (
            res[1][j] if res[1][j] == res[1][j] else 0.0, 100 * (res[2][j] if res[2][j] == res[2][j] else 0.0))
