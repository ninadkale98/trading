"""Strong stocks near 52-week highs where insiders are still buying on the open market."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class LeadersInsidersBuying(FeatureStrategy):
    name = "leaders_insiders_buying"
    version = "1"
    description = ("Relative-strength leaders (rank >= 75) within 12% of their 52-week high and above the 200-day average, "
                   "profitable, mid-size ($500M-$20B), trading >= $3M/day, where at least one insider bought on the open "
                   "market in the last 90 days with net buying of 0.005%-1% of company value. Ranked by net insider "
                   "buying (capped). 20% stop, 25% trailing stop, up to 80 trading days, held through earnings. "
                   "Set params control=1 for the comparison group (net insider buying <= 0, ranked by rs_rank).")
    hypothesis = ("Insiders usually buy after falls and sell after rises. Buying after a strong year near the 52-week high "
                  "goes against that habit and costs them a high price, so it should carry more information than "
                  "dip buying. It may separate leaders whose business justifies the price from crowded momentum names. "
                  "Risk: holders taking profits because the stock has gone up enough.")
    needs_fundamentals = True
    min_adv = 3_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {"min_rs": 75, "max_dist_high": -0.12, "min_net": 0.00005, "max_net": 0.01, "score_cap": 0.002,
              "min_mcap": 5e8, "max_mcap": 2e10, "min_adv20": 3e6, "min_days_to_earn": 14,
              "stop": 0.20, "trail": 0.25, "max_hold": 80, "control": 0}

    def eligible(self, t):
        return super().eligible(t)

    def score(self, t):
        p = self.params
        x = self.x
        rs = x("rs_rank", t)
        net = x("insider_net_buy_90d", t)
        with np.errstate(invalid="ignore"):
            ok = (self.eligible(t)
                  & (rs >= p["min_rs"])
                  & (x("dist_52w_high", t) >= p["max_dist_high"])
                  & (x("dist_sma200", t) > 0)
                  & (x("net_margin", t) > 0)
                  & (x("market_cap", t) >= p["min_mcap"])
                  & (x("market_cap", t) <= p["max_mcap"])
                  & (x("adv20", t) >= p["min_adv20"])
                  & (x("days_to_earnings_est", t) > p["min_days_to_earn"]))
            if p["control"]:
                ok = ok & (net <= 0)
                return np.where(ok, rs, np.nan)
            buyers = x("insider_buyers_90d", t)
            ok = ok & (buyers >= 1) & (net >= p["min_net"]) & (net <= p["max_net"])
            sc = np.minimum(net, p["score_cap"]) + np.nan_to_num(buyers) * 1e-7
        return np.where(ok, sc, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)
