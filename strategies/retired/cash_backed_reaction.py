"""Cash-backed earnings reaction: strong post-earnings pop in a profitable, cash-generating company (with an accrual-heavy comparison group)."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class CashBackedReaction(FeatureStrategy):
    name = "cash_backed_reaction"
    version = "1"
    description = ("Buys 2-10 days after an earnings report when the stock reacted at least +3% (up to +25%) versus SPY, "
                   "sales grew at least 5% in the quarter, the company is profitable with positive free cash flow, and "
                   "cash profit is not far below accounting profit (free-cash-flow margin no more than 3 points below net margin). "
                   "Only the first eligible day per report. Company worth >= $1B, trading >= $5M/day, next report > 30 days away. "
                   "Skips negative EPS surprise, lowered guidance, negative press-release tone or major bad news. "
                   "Set params group='accrual' to trade the comparison group (FCF margin 5+ points below net margin). "
                   "Exits: 20% stop, 20% trailing stop, sell just before the next report, max 55 trading days.")
    hypothesis = ("Investors who treat accrual-based and cash-based profits alike underreact to cash-backed earnings "
                  "(Sloan accrual anomaly), so a strong reaction to a cash-backed beat keeps drifting up. The accrual-heavy "
                  "comparison group tests whether cash backing, not just the reaction, drives the edge.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    params = {"group": "cash", "react_lo": 0.03, "react_hi": 0.25, "react_cap": 0.25, "gap_cap": 0.2,
              "min_rev_q": 0.05, "min_mcap": 1e9, "min_adv20": 5e6, "min_days_next": 30,
              "dse_lo": 2, "dse_hi": 10, "gap_cash": -0.03, "gap_accrual": -0.05,
              "stop": 0.20, "trail": 0.20, "exit_days_to_earn": 3, "max_hold": 55}

    def helper_cond(self, t):
        p = self.params
        f = self.f
        n = len(self.m.symbols)
        if t < 1:
            return np.zeros(n, dtype=bool), np.full(n, np.nan)
        dse = f["days_since_earnings"][t]
        react = f["earnings_reaction"][t]
        ps = f["ps"][t]
        gap = f["fcf_yield"][t] * ps - f["net_margin"][t]
        with np.errstate(invalid="ignore"):
            ok = (dse >= p["dse_lo"]) & (dse <= p["dse_hi"])
            ok &= (react >= p["react_lo"]) & (react <= p["react_hi"])
            ok &= f["rev_growth_q"][t] >= p["min_rev_q"]
            ok &= f["net_margin"][t] > 0
            ok &= f["fcf_yield"][t] > 0
            if p["group"] == "accrual":
                ok &= gap <= p["gap_accrual"]
            else:
                ok &= gap >= p["gap_cash"]
            ok &= f["market_cap"][t] >= p["min_mcap"]
            ok &= f["adv20"][t] >= p["min_adv20"]
            ok &= f["days_to_earnings_est"][t] > p["min_days_next"]
            ok &= ~(f["eps_surprise_px"][t] < 0)
            ok &= ~(f["guidance_change"][t] == -1)
            ok &= ~(f["release_tone"][t] < 0)
            ok &= ~(f["news_major_5d"][t] <= -4)
        return ok, gap

    def helper_pct(self, x, valid):
        out = np.full(len(x), np.nan)
        idx = np.where(valid)[0]
        if len(idx) == 0:
            return out
        order = np.argsort(x[idx], kind="stable")
        r = np.empty(len(idx))
        r[order] = np.arange(len(idx))
        out[idx] = (r + 1.0) / len(idx)
        return out

    def eligible(self, t):
        base = super().eligible(t) & earnings_clear(self.f, t)
        ok, _ = self.helper_cond(t)
        if t < 1:
            return base & ok
        prev, _ = self.helper_cond(t - 1)
        d0 = self.f["days_since_earnings"][t]
        d1 = self.f["days_since_earnings"][t - 1]
        with np.errstate(invalid="ignore"):
            continuing = prev & (d1 == d0 - 1)
        return base & ok & ~continuing

    def score(self, t):
        n = len(self.m.symbols)
        el = self.eligible(t)
        if not el.any():
            return np.full(n, np.nan)
        _, gap = self.helper_cond(t)
        react = np.minimum(self.f["earnings_reaction"][t], self.params["react_cap"])
        g = np.minimum(gap, self.params["gap_cap"])
        valid = el & ~np.isnan(react) & ~np.isnan(g)
        s = (self.helper_pct(react, valid) + self.helper_pct(g, valid)) / 2.0
        return np.where(valid, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), target=None, trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        out = []
        if len(held) == 0:
            return out
        d = self.f["days_to_earnings_est"][t]
        syms = list(self.m.symbols)
        for s in held:
            if s in syms:
                v = d[syms.index(s)]
                if v == v and v <= self.params["exit_days_to_earn"]:
                    out.append(s)
        return out

    def why(self, t, j):
        return "post-earnings reaction %+.1f%% vs SPY, cash-backed profit" % (100 * self.f["earnings_reaction"][t][j])
