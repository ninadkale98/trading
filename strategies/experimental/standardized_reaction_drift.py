"""Earnings reaction that is large relative to the stock's own volatility (z >= 2.5) in steady, calm companies, then drift."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class StandardizedReactionDrift(FeatureStrategy):
    name = "standardized_reaction_drift"
    version = "1"
    description = ("After an earnings report, the stock's move versus SPY is +2% to +25% and at least 2.5 times its normal "
                   "daily volatility (vol60/sqrt(252)). Calm stocks only (vol60 <= 45%), revenue not shrinking, the gain "
                   "not given back (5-day return > -5%), company >= $2B, trading >= $10M/day, next report > 30 days away. "
                   "Skips known EPS misses, lowered guidance and negative release tone. First eligible day per report, "
                   "entered 2-10 days after the reaction. 20% stop and 20% trailing stop, sold before the next report, "
                   "max 55 trading days.")
    hypothesis = ("Earnings reactions summarize all the news and predict drift (Brandt et al. 2008). A 4% move in a steady "
                  "company is a rare multi-sigma event, while the same move in a volatile stock is noise. Scaling the "
                  "reaction by the stock's own volatility selects genuine surprises in widely held firms where analysts "
                  "revise slowly. The other side: holders anchored on the old range may sell the move as overdone.")
    needs_fundamentals = True
    min_adv = 10_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"dse_min": 2, "dse_max": 10, "react_min": 0.02, "react_max": 0.25, "z_min": 2.5, "z_cap": 8.0,
              "vol_max": 0.45, "min_mcap": 2e9, "min_adv20": 1e7, "min_days_next": 30, "ret5_min": -0.05,
              "stop": 0.20, "trail": 0.20, "exit_days_to_earn": 3, "max_hold": 55}

    def helper_z(self, t):
        v = self.f["vol60"][t]
        with np.errstate(invalid="ignore", divide="ignore"):
            return self.f["earnings_reaction"][t] / (v / np.sqrt(252.0))

    def helper_cond(self, t):
        p = self.params
        x = self.f
        dse = x["days_since_earnings"][t]
        r = x["earnings_reaction"][t]
        z = self.helper_z(t)
        es = x["eps_surprise_px"][t]
        gc = x["guidance_change"][t]
        rt = x["release_tone"][t]
        with np.errstate(invalid="ignore"):
            ok = ((dse >= p["dse_min"]) & (dse <= p["dse_max"]) & (r >= p["react_min"]) & (r <= p["react_max"])
                  & (z >= p["z_min"]) & (x["vol60"][t] <= p["vol_max"]) & (x["rev_growth_q"][t] >= 0)
                  & (x["ret_5d"][t] > p["ret5_min"]) & (x["market_cap"][t] >= p["min_mcap"])
                  & (x["adv20"][t] >= p["min_adv20"]) & (x["days_to_earnings_est"][t] > p["min_days_next"]))
            veto = (es < 0) | (gc == -1) | (rt < 0)
        return ok & ~veto

    def helper_first(self, t):
        ok = self.helper_cond(t)
        dse = self.f["days_since_earnings"][t]
        first = np.ones(len(self.m.symbols), dtype=bool)
        for k in range(1, self.params["dse_max"] + 1):
            if t - k < 0:
                break
            prev = self.helper_cond(t - k)
            with np.errstate(invalid="ignore"):
                same = self.f["days_since_earnings"][t - k] == (dse - k)
            first &= ~(prev & same)
        return ok & first

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t) & self.helper_first(t)

    def score(self, t):
        z = np.minimum(self.helper_z(t), self.params["z_cap"])
        return np.where(self.helper_first(t), z, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), trail_pct=self.params["trail"],
                      max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        d = self.f["days_to_earnings_est"][t]
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        out = []
        for s in held:
            i = idx.get(s)
            if i is None:
                continue
            v = d[i]
            if v == v and v <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def why(self, t, j):
        return "earnings reaction %.1f%% = z %.1f" % (self.f["earnings_reaction"][t][j] * 100, self.helper_z(t)[j])
