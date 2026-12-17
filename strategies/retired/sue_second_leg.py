"""EPS beat with a strong reaction, bought 20-28 trading days after the report to catch the second leg of the drift."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class SueSecondLeg(FeatureStrategy):
    name = "sue_second_leg"
    version = "1"
    description = ("Stocks that beat EPS estimates (scaled by price) with a solid price reaction and growing sales, "
                   "bought on the first eligible day 20-28 trading days after the report (leg='early' instead buys "
                   "days 2-10 and sells at day 20). Company worth >= $1B, trading >= $5M/day, next report more than "
                   "30 days away. Skips lowered guidance, negative release tone and major bad news. Sells before the "
                   "next report. 20% stop, 20% trailing stop, max 45 days.")
    hypothesis = ("After a confirmed EPS beat, the first weeks mix slow buyers with quick profit-takers, so the stock "
                  "moves sideways against peers. Analysts and funds raise estimates and add shares over the next one "
                  "to two months, so buying after the quick sellers are done should earn more per day held than "
                  "buying right after the report. Rival explanation: the 60-day drift in the parent study comes from "
                  "the next report day, which this strategy avoids by selling before it.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"leg": "late", "late_lo": 20, "late_hi": 28, "early_lo": 2, "early_hi": 10, "early_exit": 20,
              "min_surprise": 0.001, "min_reaction": 0.02, "min_rev_q": 0.05, "min_mcap": 1e9,
              "min_adv20": 5e6, "min_days_to_next": 30, "exit_days_to_next": 3,
              "cap_surprise": 0.05, "cap_reaction": 0.25, "stop": 0.20, "trail": 0.20, "max_hold": 45}

    def helper_window(self):
        p = self.params
        if p["leg"] == "early":
            return p["early_lo"], p["early_hi"]
        return p["late_lo"], p["late_hi"]

    def helper_mask(self, t):
        p = self.params
        lo, hi = self.helper_window()
        f = self.f
        n = len(self.m.symbols)
        out = np.zeros(n, dtype=bool)
        if t < 0:
            return out
        ds = f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            win = (ds >= lo) & (ds <= hi)
        idx = np.where(win)[0]
        if len(idx) == 0:
            return out
        with np.errstate(invalid="ignore"):
            ok = f["eps_surprise_px"][t][idx] >= p["min_surprise"]
            ok = ok & (f["earnings_reaction"][t][idx] >= p["min_reaction"])
            ok = ok & (f["rev_growth_q"][t][idx] >= p["min_rev_q"])
            ok = ok & (f["market_cap"][t][idx] >= p["min_mcap"])
            ok = ok & (f["adv20"][t][idx] >= p["min_adv20"])
            ok = ok & (f["days_to_earnings_est"][t][idx] > p["min_days_to_next"])
            veto = (f["guidance_change"][t][idx] == -1) | (f["release_tone"][t][idx] < 0) \
                | (f["news_major_5d"][t][idx] <= -4)
            ok = ok & ~veto
        out[idx] = ok
        return out

    def eligible(self, t):
        cur = self.helper_mask(t)
        if not cur.any():
            return cur
        cur = cur & super().eligible(t) & earnings_clear(self.f, t)
        if t >= 1:
            # first eligible day only: not already eligible yesterday
            cur = cur & ~self.helper_mask(t - 1)
        return cur

    def helper_pct(self, x, ok):
        n = len(x)
        out = np.full(n, np.nan)
        idx = np.where(ok & ~np.isnan(x))[0]
        if len(idx) == 0:
            return out
        order = np.argsort(x[idx], kind="stable")
        ranks = np.empty(len(idx))
        ranks[order] = np.arange(len(idx))
        out[idx] = ranks / max(len(idx) - 1, 1)
        return out

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        ok = self.eligible(t)
        if not ok.any():
            return np.full(n, np.nan)
        s = np.minimum(self.f["eps_surprise_px"][t], p["cap_surprise"])
        r = np.minimum(self.f["earnings_reaction"][t], p["cap_reaction"])
        sc = (self.helper_pct(s, ok) + self.helper_pct(r, ok)) / 2.0
        return np.where(ok, sc, np.nan)

    def plan(self, t, j):
        p = self.params
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        p = self.params
        out = []
        if t < 1 or not held:
            return out
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        ds = self.f["days_since_earnings"]
        dte = self.f["days_to_earnings_est"]
        for s in held:
            j = idx.get(s)
            if j is None:
                continue
            d_now, d_prev, dn = ds[t][j], ds[t - 1][j], dte[t][j]
            sell = False
            if not np.isnan(dn) and dn <= p["exit_days_to_next"]:
                sell = True
            if not np.isnan(d_now) and not np.isnan(d_prev) and d_now < d_prev:
                sell = True
            if p["leg"] == "early" and not np.isnan(d_now) and d_now >= p["early_exit"]:
                sell = True
            if sell:
                out.append(s)
        return out

    def why(self, t, j):
        return "EPS beat %.2f%% of price, reaction %.1f%%, day %d after report" % (
            self.f["eps_surprise_px"][t][j] * 100, self.f["earnings_reaction"][t][j] * 100,
            self.f["days_since_earnings"][t][j])
