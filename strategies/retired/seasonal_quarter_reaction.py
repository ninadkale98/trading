"""Buy stocks whose same fiscal quarter reacted strongly in each of the last two years, ahead of the report, and hold through it."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class SeasonalQuarterReaction(FeatureStrategy):
    name = "seasonal_quarter_reaction"
    version = "1"
    description = ("Finds stocks whose upcoming report is 8-20 days away and whose same fiscal quarter drew a strong "
                   "reaction (>= +2% vs SPY) both one and two years ago (found by walking back the chain of past report "
                   "days). Skips a fresh disaster at the latest report (< -5%), needs non-negative quarterly revenue growth, "
                   "market cap >= $2B, >= $10M/day traded, daily range <= 5%, and no major bad news. Held through the "
                   "report and sold 10 trading days after it, with a 15% stop and 35-day max hold. Deliberately held "
                   "through earnings, so use half position size. Set opposite=1 for the comparison group (both <= -2%).")
    hypothesis = ("Many businesses have a seasonally strong quarter. Investors anchor on the most recent quarter and "
                  "under-predict it, so stocks whose same quarter reacted strongly in both past years earn higher returns "
                  "around the upcoming report (Chang, Hartzmark, Solomon & Soltes 2017). The opposite group should be at "
                  "or below zero.")
    needs_fundamentals = True
    holds_through_earnings = True
    min_adv = 10_000_000
    max_new_per_day = 3
    params = {"opposite": 0, "react": 0.02, "cap": 0.2, "min_dte": 8, "max_dte": 20, "min_dse": 40,
              "latest_floor": -0.05, "min_mcap": 2e9, "min_adv20": 1e7, "max_atr": 0.05, "news_veto": -4,
              "step_min": 40, "step_max": 100, "exit_dse": 10, "stop": 0.15, "max_hold": 35}

    def helper_chain(self, t):
        dse = self.f["days_since_earnings"]
        n = len(self.m.symbols)
        cols = np.arange(n)
        d0 = dse[t]
        valid = np.isfinite(d0)
        idx = np.where(valid, t - np.nan_to_num(d0, nan=0.0), 0).astype(int)
        valid = valid & (idx >= 1)
        out = {0: (idx.copy(), valid.copy())}
        for k in range(1, 8):
            prev = np.clip(idx - 1, 0, None)
            d = dse[prev, cols]
            step = np.nan_to_num(d, nan=0.0) + 1
            ok = valid & np.isfinite(d) & (step >= self.params["step_min"]) & (step <= self.params["step_max"])
            idx = np.where(ok, idx - step.astype(int), 0).astype(int)
            valid = ok & (idx >= 0)
            out[k] = (idx.copy(), valid.copy())
        return out

    def eligible(self, t):
        return super().eligible(t)

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        nan = np.full(n, np.nan)
        if t < 200:
            return nan
        ch = self.helper_chain(t)
        cols = np.arange(n)
        er = self.f["earnings_reaction"]
        i3, v3 = ch[3]
        i7, v7 = ch[7]
        i0, v0 = ch[0]
        r3 = er[i3, cols]
        r7 = er[i7, cols]
        r0 = er[i0, cols]
        dte = self.f["days_to_earnings_est"][t]
        dse = self.f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            if p["opposite"]:
                hist = (r3 <= -p["react"]) & (r7 <= -p["react"])
                c3 = np.maximum(r3, -p["cap"])
                c7 = np.maximum(r7, -p["cap"])
                sc = -(c3 + c7) / 2.0
            else:
                hist = (r3 >= p["react"]) & (r7 >= p["react"])
                c3 = np.minimum(r3, p["cap"])
                c7 = np.minimum(r7, p["cap"])
                sc = (c3 + c7) / 2.0
            ok = (v3 & v7 & v0 & hist
                  & (dte >= p["min_dte"]) & (dte <= p["max_dte"])
                  & (dse >= p["min_dse"])
                  & (r0 >= p["latest_floor"])
                  & (self.f["rev_growth_q"][t] >= 0)
                  & (self.f["market_cap"][t] >= p["min_mcap"])
                  & (self.f["adv20"][t] >= p["min_adv20"])
                  & (self.f["atr_pct"][t] <= p["max_atr"])
                  & ~(self.f["news_major_5d"][t] <= p["news_veto"]))
            ok = ok & super().eligible(t)
        return np.where(ok, sc, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), max_hold=self.params["max_hold"],
                      tag=self.name)

    def exits(self, t, m, held):
        dse = self.f["days_since_earnings"][t]
        syms = list(self.m.symbols)
        out = []
        for s in held:
            if s in syms:
                d = dse[syms.index(s)]
                if np.isfinite(d) and d >= self.params["exit_dse"] and d < self.params["min_dse"]:
                    out.append(s)
        return out

    def why(self, t, j):
        return "same quarter reacted strongly in each of the last two years; report due soon"
