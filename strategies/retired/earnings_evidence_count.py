"""Positive earnings reaction confirmed by at least 3 of 5 independent evidence points (surprise, sales, margin, cash, insiders)."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class EarningsEvidenceCount(FeatureStrategy):
    name = "earnings_evidence_count"
    version = "1"
    description = ("After a liked earnings report (stock beat SPY by >= 1% on reaction day, 2-10 trading days ago), count five "
                   "evidence points: EPS beat, quarterly sales growth >= 10%, operating margin up >= 1pt, free cash flow "
                   "backing profits, and insider open-market buying. Missing data scores 0. Need >= 3 points, company >= $1B, "
                   "trading >= $5M/day, next report > 30 days away, no negative surprise/guidance/tone. First eligible day "
                   "per report only. 20% stop, 20% trailing stop, exit before next report, max 55 days.")
    hypothesis = ("Each signal alone is noisy, but when several independent sources agree (EPS beat, sales growth, margin "
                  "direction, cash-backed profits, insiders buying) analysts keep revising for weeks, so post-report drift "
                  "should be more reliable. Counting evidence (Piotroski-style) does not depend on sparse surprise data. "
                  "Counter-view: investors fade the reaction as a one-quarter event.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"min_react": 0.01, "cap_react": 0.25, "min_mcap": 1e9, "min_adv20": 5e6, "min_days_to": 30,
              "dse_min": 2, "dse_max": 10, "min_points": 3, "stop": 0.20, "trail": 0.20,
              "exit_days_to": 3, "max_hold": 55}

    def helper_mask(self, t):
        p = self.params
        f = self.f
        n = len(self.m.symbols)
        if t < 0:
            return np.zeros(n, dtype=bool), np.zeros(n)
        g = lambda k: f[k][t]
        dse, react = g("days_since_earnings"), g("earnings_reaction")
        eps, rg, opc = g("eps_surprise_px"), g("rev_growth_q"), g("op_margin_chg")
        fcf, ps, nm = g("fcf_yield"), g("ps"), g("net_margin")
        ib, inb = g("insider_buyers_90d"), g("insider_net_buy_90d")
        gd, tone = g("guidance_change"), g("release_tone")
        with np.errstate(invalid="ignore"):
            base = ((dse >= p["dse_min"]) & (dse <= p["dse_max"]) & (react >= p["min_react"])
                    & (g("market_cap") >= p["min_mcap"]) & (g("adv20") >= p["min_adv20"])
                    & (g("days_to_earnings_est") > p["min_days_to"]))
            veto = (eps < 0) | (gd == -1) | (tone < 0)
            a = eps >= 0.001
            b = rg >= 0.10
            c = opc >= 0.01
            d = (fcf > 0) & (fcf * ps >= nm - 0.03)
            e = (ib >= 1) & (inb > 0)
        pts = a.astype(float) + b + c + d + e
        ok = base & ~veto & (pts >= p["min_points"])
        return ok, pts

    def eligible(self, t):
        ok, _ = self.helper_mask(t)
        prev, _ = self.helper_mask(t - 1)
        return super().eligible(t) & ok & ~prev

    def score(self, t):
        n = len(self.m.symbols)
        el = self.eligible(t)
        out = np.full(n, np.nan)
        idx = np.where(el)[0]
        if len(idx) == 0:
            return out
        _, pts = self.helper_mask(t)
        r = np.minimum(self.f["earnings_reaction"][t][idx], self.params["cap_react"])
        order = np.argsort(np.argsort(r))
        pct = order / max(len(idx) - 1, 1)
        out[idx] = pts[idx] + 0.5 * pct
        return out

    def plan(self, t, j):
        p = self.params
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        dte = self.f["days_to_earnings_est"][t]
        out = []
        for h in held:
            i = idx.get(h)
            if i is None:
                continue
            v = dte[i]
            if v == v and v <= self.params["exit_days_to"]:
                out.append(h)
        return out

    def why(self, t, j):
        _, pts = self.helper_mask(t)
        return "liked report, %d of 5 evidence points" % int(pts[j])
