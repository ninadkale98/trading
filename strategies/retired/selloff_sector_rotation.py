"""Selloff sector rotation: a healthy company that dropped after an OK report while its whole sector was being sold."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class SelloffSectorRotation(FeatureStrategy):
    name = "selloff_sector_rotation"
    version = "1"
    description = ("A profitable company worth at least $3B with positive free cash flow and no sales decline, whose last "
                   "earnings report (21 to 45 trading days ago) got an OK market reaction. Its 1-month return is now at "
                   "least 10 points worse than the typical stock of $1B or more, AND its sector fund has lagged SPY by at "
                   "least 3 points over 3 months. It has stopped falling over the last week, has no major bad news and no "
                   "lowered outlook, and reports again more than 2 weeks from now. Buy at the next open on the first day "
                   "it qualifies after that report. Safety stop 25% below the decision-day close (a stand-in for the "
                   "entry price, which is not yet known), hold up to 60 trading days, including through the next report.")
    hypothesis = ("Mechanism: the parent assumes the selling is rotation or fund outflows, not hidden bad news, but never "
                  "checks. If the sector itself lagged SPY, the drop is more likely basket and ETF selling that ignores "
                  "company quality, and it should fade. If the sector held up and only this stock fell, someone may know "
                  "something, and drops caused by real news tend to continue (Chan 2003). The other side is sector-fund "
                  "investors selling everything at once. Counter-view: weak industries can keep lagging for months "
                  "(Moskowitz & Grinblatt 1999), so the opposite group could win. Expected trades: roughly 100-180 (a "
                  "guess; the parent had 229 at a stricter drop). PROVEN WRONG if any of these hold: excess vs SPY per "
                  "trade < +1.4% (the parent's level); t_vs_twin < 1.5; excess without its best year <= 0.5%; fewer than "
                  "80 trades; or the main group does not beat the opposite=1 group by at least 1.0% per trade. A win by "
                  "the opposite group is also useful, because it would point to changing the parent. A t below about 2.8 "
                  "is only a sign of life.")
    needs_fundamentals = True
    min_adv = 20_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {
        "min_days_since": 21, "max_days_since": 45, "min_reaction": -0.02, "min_mcap": 3e9, "min_adv20": 2e7,
        "min_net_margin": 0.0, "min_fcf_yield": 0.02, "min_rev_growth_q": 0.0, "min_debt_to_equity": 0.0,
        "max_debt_to_equity": 2.0, "min_ret_5d": 0.0, "min_days_to_earnings": 14,
        "median_mcap": 1e9, "max_rel20": -0.10,
        "sector_filter": 1, "opposite": 0, "max_sector_lag": -0.03, "opposite_min_sector_lag": 0.0,
        "veto_news_major": -4, "veto_guidance": -1,
        "drop_cap": 0.30, "fcf_cap": 0.15,
        "stop": 0.25, "max_hold": 60,
    }

    def eligible(self, t):
        p = self.params
        f = self.f
        with np.errstate(invalid="ignore"):
            ok = ((f["days_since_earnings"][t] >= p["min_days_since"])
                  & (f["days_since_earnings"][t] <= p["max_days_since"])
                  & (f["earnings_reaction"][t] >= p["min_reaction"])
                  & (f["market_cap"][t] >= p["min_mcap"])
                  & (f["adv20"][t] >= p["min_adv20"])
                  & (f["net_margin"][t] > p["min_net_margin"])
                  & (f["fcf_yield"][t] >= p["min_fcf_yield"])
                  & (f["rev_growth_q"][t] >= p["min_rev_growth_q"])
                  & (f["debt_to_equity"][t] >= p["min_debt_to_equity"])
                  & (f["debt_to_equity"][t] <= p["max_debt_to_equity"])
                  & (f["ret_5d"][t] >= p["min_ret_5d"])
                  & (f["days_to_earnings_est"][t] > p["min_days_to_earnings"])
                  & np.isfinite(f["ret_20d"][t]))
        return super().eligible(t) & earnings_clear(f, t) & ok

    def helper_rel20(self, t):
        ret = self.f["ret_20d"][t]
        with np.errstate(invalid="ignore"):
            universe = (self.f["market_cap"][t] >= self.params["median_mcap"]) & np.isfinite(ret)
        if not universe.any():
            return np.full(len(self.m.symbols), np.nan)
        return ret - np.median(ret[universe])

    def helper_qualifies(self, t):
        p = self.params
        with np.errstate(invalid="ignore"):
            ok = self.eligible(t) & (self.helper_rel20(t) <= p["max_rel20"])
            if p["sector_filter"]:
                # (stock - SPY) - (stock - sector) = sector - SPY over 60 days
                lag = self.f["rs_spy_60"][t] - self.f["rs_sector_60"][t]
                if p["opposite"]:
                    ok = ok & (lag >= p["opposite_min_sector_lag"])
                else:
                    ok = ok & (lag <= p["max_sector_lag"])
            ok = ok & ~(self.f["news_major_5d"][t] <= p["veto_news_major"])
            ok = ok & ~(self.f["guidance_change"][t] == p["veto_guidance"])
        return ok

    def helper_first_day(self, t):
        ok = self.helper_qualifies(t)
        if not ok.any():
            return ok
        since = self.f["days_since_earnings"][t]
        # earlier days of the same report that could have been inside the 21-45 window
        lookback = min(self.params["max_days_since"] - self.params["min_days_since"], t)
        for d in range(1, lookback + 1):
            with np.errstate(invalid="ignore"):
                same_report = self.f["days_since_earnings"][t - d] == since - d
            if (ok & same_report).any():
                ok = ok & ~(same_report & self.helper_qualifies(t - d))
        return ok

    def helper_percentile(self, values, mask):
        out = np.full(len(values), np.nan)
        pool = values[mask]
        if pool.size:
            ordered = np.sort(pool)
            low = np.searchsorted(ordered, pool, side="left")
            high = np.searchsorted(ordered, pool, side="right")
            out[mask] = (low + high + 1) / (2.0 * pool.size)
        return out

    def score(self, t):
        p = self.params
        final = self.helper_first_day(t)
        if not final.any():
            return np.full(len(self.m.symbols), np.nan)
        pool = self.eligible(t)
        drop = np.minimum(-self.helper_rel20(t), p["drop_cap"])
        fcf = np.minimum(self.f["fcf_yield"][t], p["fcf_cap"])
        total = (self.helper_percentile(drop, pool) + self.helper_percentile(fcf, pool)) / 2.0
        return np.where(final, total, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None, trail_pct=None,
                      max_hold=self.params["max_hold"], tag=self.name)

    def why(self, t, j):
        rel = self.helper_rel20(t)[j]
        lag = self.f["rs_spy_60"][t, j] - self.f["rs_sector_60"][t, j]
        return (f"1-month return {rel:+.0%} vs the typical large stock; sector vs SPY over 3 months {lag:+.0%}; "
                f"free cash flow yield {self.f['fcf_yield'][t, j]:.1%}")
