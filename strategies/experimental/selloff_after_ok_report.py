"""Buy profitable companies that lagged the market by 12%+ after an acceptable report, with no new earnings news."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class SelloffAfterOkReport(FeatureStrategy):
    name = "selloff_after_ok_report"
    version = "1"
    description = ("Profitable, cash-generating company (market cap >= $3B, trading >= $20M/day) whose last earnings "
                   "reaction was fine (>= -2% vs SPY), 21-45 trading days ago, and whose stock has since fallen at "
                   "least 12% behind the typical stock over 20 days but has stopped falling over the last 5 days. "
                   "Positive net margin, free cash flow yield >= 2%, sales not shrinking, debt/equity 0-2. Skips "
                   "stocks with major bad news or lowered guidance. Next report must be > 14 days away. "
                   "Hold up to 60 trading days (through the next report) with a 25% stop.")
    hypothesis = ("Drops caused by real news tend to continue, drops without news tend to reverse (Chan 2003). "
                  "If a healthy company's report was received fine and the stock then lagged the market by 12%+, "
                  "the selling is more likely fund outflows or rotation than new facts, so buyers get paid when "
                  "the next report shows the business is intact. Main risk: unseen non-earnings bad news.")
    needs_fundamentals = True
    holds_through_earnings = True
    min_adv = 20_000_000
    max_new_per_day = 3
    params = {"min_days": 21, "max_days": 45, "min_reaction": -0.02, "rel_drop": -0.12,
              "min_mcap": 3e9, "univ_mcap": 1e9, "min_fcf": 0.02, "max_de": 2.0,
              "min_adv20": 2e7, "min_days_to_er": 14, "score_cap": 0.30,
              "stop": 0.25, "max_hold": 60, "opposite": 0, "opp_reaction": -0.05}

    def helper_rel20(self, t):
        r = self.f["ret_20d"][t]
        mc = self.f["market_cap"][t]
        with np.errstate(invalid="ignore"):
            u = (mc >= self.params["univ_mcap"]) & np.isfinite(r)
        if not u.any():
            return np.full(len(r), np.nan)
        return r - np.median(r[u])

    def helper_ok(self, t):
        p = self.params
        f = self.f
        rel = self.helper_rel20(t)
        react = f["earnings_reaction"][t]
        with np.errstate(invalid="ignore"):
            d = f["days_since_earnings"][t]
            ok = (d >= p["min_days"]) & (d <= p["max_days"])
            if p["opposite"]:
                ok &= react < p["opp_reaction"]
            else:
                ok &= react >= p["min_reaction"]
            ok &= rel <= p["rel_drop"]
            ok &= f["ret_5d"][t] >= 0
            ok &= f["net_margin"][t] > 0
            ok &= f["fcf_yield"][t] >= p["min_fcf"]
            ok &= f["rev_growth_q"][t] >= 0
            de = f["debt_to_equity"][t]
            ok &= (de >= 0) & (de <= p["max_de"])
            ok &= f["market_cap"][t] >= p["min_mcap"]
            ok &= f["adv20"][t] >= p["min_adv20"]
            ok &= f["days_to_earnings_est"][t] > p["min_days_to_er"]
            veto = (f["news_major_5d"][t] <= -4) | (f["guidance_change"][t] == -1)
            ok &= ~veto
        return ok, rel

    def eligible(self, t):
        return super().eligible(t)

    def score(self, t):
        ok, rel = self.helper_ok(t)
        ok = ok & self.eligible(t)
        s = np.minimum(-rel, self.params["score_cap"])
        return np.where(ok, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]),
                      max_hold=self.params["max_hold"], tag=self.name)
