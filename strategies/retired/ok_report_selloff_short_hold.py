"""Healthy company sold off after an OK report with no bad news: buy the first day, take the fast rebound within 22 days."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class OkReportSelloffShortHold(FeatureStrategy):
    name = "ok_report_selloff_short_hold"
    version = "1"
    description = ("Large liquid company (cap >= $3B, >= $20M/day) 21-45 trading days after a report that was not bad "
                   "(reaction >= -2% vs SPY), now at least 12 points behind the median stock over 20 days but up over 5 days. "
                   "Profitable, positive free cash flow yield >= 2%, sales not shrinking, debt/equity 0-2, no major bad news, "
                   "guidance not lowered. Only the first qualifying day per report. Score ranks bigger drop and higher "
                   "free cash flow yield. Hold at most 22 trading days with a 25% stop; may cross the next report.")
    hypothesis = ("When a healthy company drops without bad company news, sellers are often funds rotating or meeting "
                  "withdrawals. That pressure fades within weeks, so the rebound comes early. The parent's study showed "
                  "+2.05% vs pool at 20 days and only +2.15% at 60 days, so holding 60 days ties up money for almost no "
                  "extra return. Selling after 22 days should keep most of the gain and earn more per day held. Forced "
                  "sellers cannot wait and few buyers step in without a catalyst. Hold length was chosen after seeing "
                  "the parent's results, so unseen 2023-2024 is the real test.")
    needs_fundamentals = True
    min_adv = 20_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {"min_cap": 3e9, "pool_cap": 1e9, "min_adv": 20e6, "dse_lo": 21, "dse_hi": 45,
              "min_react": -0.02, "rel_drop": -0.12, "min_fcf": 0.02, "max_de": 2.0,
              "min_days_to_earn": 14, "news_veto": -4, "drop_cap": 0.30, "fcf_cap": 0.15,
              "stop": 0.25, "max_hold": 22}

    def helper_mask(self, s):
        p = self.params
        f = self.f
        cap = f["market_cap"][s]
        r20 = f["ret_20d"][s]
        with np.errstate(invalid="ignore"):
            pool = cap >= p["pool_cap"]
            vals = r20[pool]
            vals = vals[~np.isnan(vals)]
            med = np.median(vals) if len(vals) else np.nan
            dse = f["days_since_earnings"][s]
            de = f["debt_to_equity"][s]
            ok = ((cap >= p["min_cap"]) & (f["adv20"][s] >= p["min_adv"])
                  & (dse >= p["dse_lo"]) & (dse <= p["dse_hi"])
                  & (f["earnings_reaction"][s] >= p["min_react"])
                  & ((r20 - med) <= p["rel_drop"])
                  & (f["ret_5d"][s] >= 0)
                  & (f["net_margin"][s] > 0)
                  & (f["fcf_yield"][s] >= p["min_fcf"])
                  & (f["rev_growth_yoy"][s] >= 0)
                  & (de >= 0) & (de <= p["max_de"])
                  & (f["days_to_earnings_est"][s] > p["min_days_to_earn"]))
            ok = ok & ~(f["news_major_5d"][s] <= p["news_veto"])
            ok = ok & ~(f["guidance_change"][s] == -1)
        return ok

    def eligible(self, t):
        return super().eligible(t) & self.helper_mask(t)

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        ok = self.eligible(t)
        if not ok.any():
            return out
        dse = self.f["days_since_earnings"][t]
        first = ok.copy()
        for lag in range(1, p["dse_hi"] - p["dse_lo"] + 1):
            s = t - lag
            if s < 0:
                break
            with np.errstate(invalid="ignore"):
                same = (self.f["days_since_earnings"][s] == dse - lag)
                cand = first & same
            if not cand.any():
                continue
            prev = self.helper_mask(s)
            first = first & ~(same & prev)
        idx = np.where(first)[0]
        if len(idx) == 0:
            return out
        rel_vals = self.f["ret_20d"][t]
        pool = self.f["market_cap"][t] >= p["pool_cap"]
        with np.errstate(invalid="ignore"):
            allv = rel_vals[pool]
            med = np.median(allv[~np.isnan(allv)])
        drop = np.minimum(-(rel_vals[idx] - med), p["drop_cap"])
        fcf = np.minimum(self.f["fcf_yield"][t][idx], p["fcf_cap"])
        k = len(idx)
        denom = max(k - 1, 1)
        r1 = np.argsort(np.argsort(drop)) / denom
        r2 = np.argsort(np.argsort(fcf)) / denom
        out[idx] = (r1 + r2) / 2.0
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None, trail_pct=None,
                      max_hold=self.params["max_hold"], tag=self.name)

    def why(self, t, j):
        return "healthy stock down vs market after an OK report; first qualifying day; 22-day rebound hold"
