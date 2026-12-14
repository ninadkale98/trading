"""Insiders net-bought before a report and the stock then rose >=1% on the report: ride the drift."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class InsiderHeldIntoReport(FeatureStrategy):
    name = "insider_held_into_report"
    version = "1"
    description = ("Insiders were net buyers (at least 1 buyer, small positive net buying) in the 90 days before the "
                   "latest earnings report, and the stock reacted +1% to +25% vs SPY. Entered once per report, 2-10 "
                   "trading days after the reaction. Company >= $500M, >= $2M/day traded, next report > 30 days away. "
                   "Skips bad EPS surprise, lowered guidance, negative release tone or major bad news. "
                   "20% stop, 20% trailing stop, sold before the next report, max 55 days.")
    hypothesis = ("Insiders buy with their own money ahead of results they understand better than anyone. When the "
                  "market then rewards the report, insider information and public news agree. Analysts who do not "
                  "track Form 4 filings revise slowly, so drift should be larger than after a plain good reaction. "
                  "Risk: holders taking profit on the pop. Comparison group: net insider selling and zero buyers.")
    needs_fundamentals = True
    min_adv = 2_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"group": "buyers", "min_dse": 2, "max_dse": 10, "min_buyers": 1,
              "net_lo": 0.00002, "net_hi": 0.01, "sell_net": -0.0005,
              "react_lo": 0.01, "react_hi": 0.25, "min_mcap": 5e8, "min_adv20": 2e6,
              "min_dte": 30, "net_cap": 0.002, "stop": 0.20, "trail": 0.20,
              "exit_dte": 3, "max_hold": 55}

    def helper_cond(self, t):
        p = self.params
        n = len(self.m.symbols)
        bad = np.zeros(n, dtype=bool)
        if t < 2:
            return bad, np.full(n, np.nan), np.full(n, np.nan)
        dse = self.f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            win = (dse >= p["min_dse"]) & (dse <= p["max_dse"])
        r0 = np.where(win, t - np.nan_to_num(dse), 1).astype(int)
        pi = np.maximum(r0 - 1, 0)
        win = win & (r0 >= 1)
        cols = np.arange(n)
        buyers = self.f["insider_buyers_90d"][pi, cols]
        net = self.f["insider_net_buy_90d"][pi, cols]
        react = self.f["earnings_reaction"][r0, cols]
        with np.errstate(invalid="ignore"):
            if p["group"] == "sellers":
                ins = (buyers == 0) & (net <= p["sell_net"])
            else:
                ins = (buyers >= p["min_buyers"]) & (net >= p["net_lo"]) & (net <= p["net_hi"])
            ok = win & ins & (react >= p["react_lo"]) & (react <= p["react_hi"])
            ok &= self.f["market_cap"][t] >= p["min_mcap"]
            ok &= self.f["adv20"][t] >= p["min_adv20"]
            ok &= self.f["days_to_earnings_est"][t] > p["min_dte"]
            ok &= ~(self.f["gross_margin"][t] <= 0)
            ok &= ~(self.f["eps_surprise_px"][t] < 0)
            ok &= ~(self.f["guidance_change"][t] == -1)
            ok &= ~(self.f["release_tone"][t] < 0)
            ok &= ~(self.f["news_major_5d"][t] <= -4)
        return ok, net, react

    def helper_pct(self, x, mask):
        out = np.full(len(x), np.nan)
        idx = np.where(mask & ~np.isnan(x))[0]
        if len(idx) == 0:
            return out
        order = np.argsort(x[idx], kind="stable")
        ranks = np.empty(len(idx))
        ranks[order] = np.arange(len(idx))
        out[idx] = (ranks + 1) / len(idx)
        return out

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def score(self, t):
        n = len(self.m.symbols)
        if t < 3:
            return np.full(n, np.nan)
        ok, net, react = self.helper_cond(t)
        ok = ok & self.eligible(t)
        prev_ok, _, _ = self.helper_cond(t - 1)
        dse = self.f["days_since_earnings"][t]
        dse1 = self.f["days_since_earnings"][t - 1]
        with np.errstate(invalid="ignore"):
            same = (dse1 == dse - 1)
        ok = ok & ~(prev_ok & same)
        if not ok.any():
            return np.full(n, np.nan)
        a = self.helper_pct(np.minimum(net, self.params["net_cap"]), ok)
        b = self.helper_pct(np.minimum(react, self.params["react_hi"]), ok)
        s = (a + b) / 2.0
        return np.where(ok, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        dte = self.f["days_to_earnings_est"][t]
        out = []
        for s in held:
            i = idx.get(s)
            if i is not None and dte[i] <= self.params["exit_dte"]:
                out.append(s)
        return out

    def why(self, t, j):
        return "insiders net bought before report; stock reacted well"
