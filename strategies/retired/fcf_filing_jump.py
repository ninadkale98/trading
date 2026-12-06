"""Free cash flow jump absorbed from a fresh 10-Q/10-K filing, entered days later before the market catches up."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear, atr_stop


class FcfFilingJump(FeatureStrategy):
    name = "fcf_filing_jump"
    version = "1"
    description = ("Finds stocks whose trailing-12-month free cash flow in dollars (fcf_yield x market cap) jumped by at "
                   "least 1% of market value on a day 1-5 trading days ago, which marks a new 10-Q/10-K being absorbed. "
                   "Needs a healthy latest report (not a disaster reaction, price up no more than 10% since before it), "
                   "FCF yield >= 4%, profitable, sales not shrinking, moderate debt, company >= $1B and >= $5M/day traded, "
                   "next earnings more than 25 days away. Hold up to 50 days with 20% stop and 20% trailing stop; sell "
                   "just before the next earnings report. Param direction=-1 runs the comparison group (FCF drops).")
    hypothesis = ("Press releases lead with EPS and sales; the full cash flow statement often arrives only in the filing "
                  "days or weeks later. Investors anchored on the headline react little, and cash-backed earnings tend "
                  "to persist (Sloan 1996), so value screens and analysts should catch up over following weeks. "
                  "Dollar FCF change divided by market cap strips out price effects. Risk: one-off working-capital "
                  "swings or capex cuts can inflate FCF for a quarter and later reverse.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    params = {"min_jump": 0.01, "jump_cap": 0.05, "min_fcf_yield": 0.04, "change_tol": 0.005,
              "enter_min": 1, "enter_max": 5, "dse_min": 5, "dse_max": 50, "max_de": 2.5,
              "min_react": -0.05, "max_run": 0.10, "min_mcap": 1e9, "min_adv20": 5e6,
              "min_days_next": 25, "stop": 0.2, "trail": 0.2, "exit_days_to_earn": 3,
              "max_hold": 50, "direction": 1}

    def helper_jump(self, t):
        """Return (jump, age) arrays: FCF$ change at most recent filing day f (t-enter_max..t-enter_min), and t-f."""
        p = self.params
        n = len(self.m.symbols)
        jump = np.full(n, np.nan)
        age = np.full(n, np.nan)
        fy = self.f["fcf_yield"]
        mc = self.f["market_cap"]
        # a filing today (t-f = 0) means newest event is too fresh: block
        with np.errstate(invalid="ignore", divide="ignore"):
            if t >= 1:
                d0 = fy[t] * mc[t]
                d1 = fy[t - 1] * mc[t - 1]
                today = (np.abs(d0 - d1) > p["change_tol"] * np.abs(d1)) & (np.abs(d0 - d1) > 1e6)
            else:
                today = np.zeros(n, dtype=bool)
            for k in range(int(p["enter_max"]), int(p["enter_min"]) - 1, -1):
                f = t - k
                if f < 1:
                    continue
                cur = fy[f] * mc[f]
                prev = fy[f - 1] * mc[f - 1]
                diff = cur - prev
                ev = (np.abs(diff) > p["change_tol"] * np.abs(prev)) & (np.abs(diff) > 1e6)
                jj = diff / mc[f]
                jump = np.where(ev, jj, jump)
                age = np.where(ev, k, age)
            # any event more recent than the window start (between f and t) overrides: handled by min k above
            jump = np.where(today, np.nan, jump)
        return jump, age

    def eligible(self, t):
        p = self.params
        n = len(self.m.symbols)
        base = super().eligible(t) & earnings_clear(self.f, t)
        if t < 10:
            return np.zeros(n, dtype=bool)
        jump, age = self.helper_jump(t)
        dse = self.f["days_since_earnings"][t]
        dte = self.f["days_to_earnings_est"][t]
        fy = self.f["fcf_yield"][t]
        with np.errstate(invalid="ignore"):
            if p["direction"] == 1:
                jok = (jump >= p["min_jump"]) & (fy >= p["min_fcf_yield"])
            else:
                jok = jump <= -p["min_jump"]
            ok = (base & jok & ~np.isnan(age)
                  & (dse >= p["dse_min"]) & (dse <= p["dse_max"])
                  & (dte > p["min_days_next"])
                  & (self.f["net_margin"][t] > 0) & (self.f["rev_growth_q"][t] >= 0)
                  & (self.f["debt_to_equity"][t] >= 0) & (self.f["debt_to_equity"][t] <= p["max_de"])
                  & (self.f["market_cap"][t] >= p["min_mcap"]) & (self.f["adv20"][t] >= p["min_adv20"]))
            ok &= ~(self.f["guidance_change"][t] == -1)
            ok &= ~(self.f["news_major_5d"][t] <= -4)
            # reaction and run-up relative to the earnings reaction day r
            dsi = np.where(np.isnan(dse), 0, dse).astype(int)
            r = t - dsi
            valid = (r >= 1) & ~np.isnan(dse)
            r = np.clip(r, 1, t)
            cols = np.arange(n)
            react = self.f["earnings_reaction"][r, cols]
            c0 = self.m.close[r - 1, cols]
            run = self.m.close[t] / c0 - 1
            ok &= valid & (react >= p["min_react"]) & (run <= p["max_run"])
        return ok

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        if t < 10:
            return np.full(n, np.nan)
        ok = self.eligible(t)
        jump, _ = self.helper_jump(t)
        fy = np.nan_to_num(self.f["fcf_yield"][t])
        s = np.minimum(np.abs(jump), p["jump_cap"]) + 0.25 * np.minimum(fy, 0.15)
        return np.where(ok, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        dte = self.f["days_to_earnings_est"][t]
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        out = []
        for s in held:
            i = idx.get(s)
            if i is not None and dte[i] <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def why(self, t, j):
        jump, age = self.helper_jump(t)
        return "FCF jump %.1f%% of mcap, filing %d days ago, FCF yield %.1f%%" % (
            100 * jump[j], age[j], 100 * self.f["fcf_yield"][t][j])
