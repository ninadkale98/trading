"""Healthy quality stocks that lag the market after an OK earnings report tend to catch up, tested only in calm markets."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class OkReportCalmMarket(FeatureStrategy):
    name = "ok_report_calm_market"
    version = "1"
    description = ("3-6 weeks after an earnings report that was not bad (reaction >= -2%), a profitable, cash-generating "
                   "company worth >= $3B has lagged the typical $1B+ stock by 12%+ over 20 days, and the last 5 days show "
                   "the fall has stopped. No major bad news, no lowered guidance, no earnings within 2 weeks. Only "
                   "trades when the market regime gate passes (default: calm market, SPY up over 3 and 6 months, "
                   "implied from large stocks). 25% stop, hold up to 60 days.")
    hypothesis = ("Drops in healthy companies with no bad news tend to reverse as the selling (rotation, fund outflows) "
                  "fades (Chan 2003). The parent only earned its result in 2020, so we test whether it also works in "
                  "calm markets, where the lag is not a crash. If it only works in stress it is a panic-rebound trade.")
    needs_fundamentals = True
    min_adv = 20_000_000
    max_new_per_day = 3
    params = {
        "regime": 1, "spy60_calm": 0.0, "spy120_calm": 0.0, "spy60_stress": -0.05,
        "min_days_since": 21, "max_days_since": 45, "min_reaction": -0.02,
        "lag": 0.12, "min_ret5": 0.0, "min_mcap": 3e9, "ref_mcap": 1e9, "regime_mcap": 1e10,
        "min_adv20": 20e6, "min_fcf_yield": 0.02, "max_de": 2.0, "news_veto": -4,
        "min_days_to_earn": 14, "stop": 0.25, "max_hold": 60,
    }

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def helper_regime_ok(self, t):
        p = self.params
        mode = p["regime"]
        if mode == 0:
            return True
        big = self.f["market_cap"][t] >= p["regime_mcap"]
        r60 = (self.f["ret_60d"][t] - self.f["rs_spy_60"][t])[big]
        r60 = r60[np.isfinite(r60)]
        if len(r60) < 20:
            return False
        s60 = float(np.median(r60))
        if mode == -1:
            return s60 <= p["spy60_stress"]
        r120 = (self.f["ret_120d"][t] - self.f["rs_spy_120"][t])[big]
        r120 = r120[np.isfinite(r120)]
        if len(r120) < 20:
            return False
        s120 = float(np.median(r120))
        return (s60 >= p["spy60_calm"]) and (s120 >= p["spy120_calm"])

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        if not self.helper_regime_ok(t):
            return out
        f = self.f
        ret20 = f["ret_20d"][t]
        ref = ret20[f["market_cap"][t] >= p["ref_mcap"]]
        ref = ref[np.isfinite(ref)]
        if len(ref) < 20:
            return out
        rel = ret20 - float(np.median(ref))
        news = f["news_major_5d"][t]
        guid = f["guidance_change"][t]
        dte = f["days_to_earnings_est"][t]
        with np.errstate(invalid="ignore"):
            ok = (
                (f["days_since_earnings"][t] >= p["min_days_since"])
                & (f["days_since_earnings"][t] <= p["max_days_since"])
                & (f["earnings_reaction"][t] >= p["min_reaction"])
                & (rel <= -p["lag"])
                & (f["ret_5d"][t] >= p["min_ret5"])
                & (f["market_cap"][t] >= p["min_mcap"])
                & (f["adv20"][t] >= p["min_adv20"])
                & (f["net_margin"][t] > 0)
                & (f["fcf_yield"][t] >= p["min_fcf_yield"])
                & (f["rev_growth_q"][t] >= 0)
                & (f["debt_to_equity"][t] >= 0)
                & (f["debt_to_equity"][t] <= p["max_de"])
                & ~(news <= p["news_veto"])
                & ~(guid == -1)
                & ~(dte <= p["min_days_to_earn"])
            )
            ok = ok & self.eligible(t)
        return np.where(ok, -rel, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]),
                      max_hold=self.params["max_hold"], tag=self.name)
