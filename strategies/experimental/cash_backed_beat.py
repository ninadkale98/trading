"""Post-earnings drift after an EPS beat, only where free cash flow margin backs up net margin (low accruals)."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class CashBackedBeat(FeatureStrategy):
    name = "cash_backed_beat"
    version = "1"
    description = ("Stock reported 2-10 trading days ago with an EPS beat (surprise/price >= 0.001), a market reaction of at "
                   "least +2% vs SPY, revenue growth >= 5%, company >= $1B and >= $5M/day traded, and the next report more than "
                   "30 days away. Also requires positive free cash flow yield and net margin, with free-cash-flow margin "
                   "(fcf_yield x ps) no more than 3 points below net margin, i.e. profits backed by cash. Skips lowered "
                   "guidance or negative release tone. First eligible day per report only. Ranked by surprise, reaction and cash "
                   "conversion. 20% stop, 20% trailing stop, exit just before the next report, max hold 55 days.")
    hypothesis = ("Sloan's accrual anomaly: profits made of accruals tend to reverse while cash-backed profits persist. A beat "
                  "at a company whose free-cash-flow margin is near or above its net margin is more likely a real improvement "
                  "that analysts keep revising toward, so the post-earnings drift should last longer. Removing accrual-driven "
                  "beats should raise the edge per trade. Caveat: trailing-12-month values mostly reflect habitual earnings "
                  "quality, and capex-heavy firms look worse than under a true accruals ratio.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    params = {"dse_min": 2, "dse_max": 10, "min_surp": 0.001, "surp_cap": 0.05, "min_react": 0.02, "react_cap": 0.25,
              "min_rev_q": 0.05, "min_mcap": 1e9, "min_adv20": 5e6, "min_days_next": 30, "cash_gap": 0.03,
              "gap_cap": 0.2, "stop": 0.20, "trail": 0.20, "exit_days_to_earn": 3, "max_hold": 55}

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def helper_cond(self, t):
        p = self.params
        f = self.f
        n = len(self.m.symbols)
        dse = f["days_since_earnings"][t]
        sp = f["eps_surprise_px"][t]
        rx = f["earnings_reaction"][t]
        fy = f["fcf_yield"][t]
        ps = f["ps"][t]
        nm = f["net_margin"][t]
        fm = fy * ps
        gc = f["guidance_change"][t]
        rt = f["release_tone"][t]
        with np.errstate(invalid="ignore"):
            ok = ((dse >= p["dse_min"]) & (dse <= p["dse_max"]) & (sp >= p["min_surp"]) & (rx >= p["min_react"])
                  & (f["rev_growth_q"][t] >= p["min_rev_q"]) & (f["market_cap"][t] >= p["min_mcap"])
                  & (f["adv20"][t] >= p["min_adv20"]) & (f["days_to_earnings_est"][t] > p["min_days_next"])
                  & (fy > 0) & (nm > 0) & (fm >= nm - p["cash_gap"]))
            veto = (gc == -1) | (rt < 0)
        ok = ok & ~veto & np.isfinite(fy) & np.isfinite(ps) & np.isfinite(nm)
        return ok & np.ones(n, dtype=bool)

    def helper_pct(self, x, mask):
        out = np.full(len(x), np.nan)
        idx = np.where(mask)[0]
        if len(idx) == 0:
            return out
        order = np.argsort(x[idx], kind="stable")
        r = np.empty(len(idx))
        r[order] = np.arange(len(idx))
        out[idx] = (r + 1) / len(idx)
        return out

    def score(self, t):
        p = self.params
        f = self.f
        n = len(self.m.symbols)
        base = self.eligible(t) & self.helper_cond(t)
        if not base.any():
            return np.full(n, np.nan)
        dse = f["days_since_earnings"][t]
        # only the first eligible day per report
        for k in range(1, p["dse_max"] - p["dse_min"] + 1):
            if t - k < 0 or not base.any():
                break
            prev = self.helper_cond(t - k)
            with np.errstate(invalid="ignore"):
                same = f["days_since_earnings"][t - k] == (dse - k)
            base = base & ~(prev & same)
        if not base.any():
            return np.full(n, np.nan)
        sp = np.minimum(f["eps_surprise_px"][t], p["surp_cap"])
        rx = np.minimum(f["earnings_reaction"][t], p["react_cap"])
        gap = np.minimum(f["fcf_yield"][t] * f["ps"][t] - f["net_margin"][t], p["gap_cap"])
        s = (self.helper_pct(sp, base) + self.helper_pct(rx, base) + self.helper_pct(gap, base)) / 3.0
        return np.where(base, s, np.nan)

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None,
                      trail_pct=self.params["trail"], max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        d = self.f["days_to_earnings_est"][t]
        idx = {s: i for i, s in enumerate(self.m.symbols)}
        out = []
        for s in held:
            i = idx.get(s)
            if i is None:
                continue
            v = d[i]
            if np.isfinite(v) and v <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def why(self, t, j):
        return "EPS beat + reaction, cash-backed profits (FCF margin ~ net margin)"
