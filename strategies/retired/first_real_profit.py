"""Net 12-month profit crosses above zero (with positive operating profit), opening the stock to buyers who need profits."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class FirstRealProfit(FeatureStrategy):
    name = "first_real_profit"
    version = "1"
    description = ("Finds companies whose 12-month net profit margin just turned positive (new filing within 10 days) "
                   "after being negative 60, 120 and 180 days ago, while the operating margin is also positive. "
                   "Needs market cap >= $1B, $5M/day traded, non-negative quarterly sales growth, no bad earnings "
                   "reaction, no lowered guidance or major bad news, and the next report more than 14 days away. "
                   "Only the first day a stock qualifies (not in the previous 60 days). Ranked by operating margin "
                   "improvement and free cash flow yield. Held through earnings with a 25% stop, 25% trailing stop, "
                   "80 day max hold, and sold if net margin falls back to zero or below.")
    hypothesis = ("Many funds cannot own companies that lose money: quality and value screens drop them, P/E is blank, "
                  "and index rules ask for positive GAAP earnings. When 12-month profit turns positive after a long "
                  "run of losses and the core business is profitable too, the stock opens to these buyers, who act on "
                  "review schedules so buying spreads over months. The limit comes from fund rules, not lack of "
                  "information, so the edge should persist. Comparison group (opposite=1): profit from non-operating "
                  "items only.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = True
    params = {"min_mcap": 1e9, "min_adv20": 5e6, "min_rev_q": 0.0, "min_reaction": -0.05,
              "min_days_to_earn": 14, "news_veto": -4, "lag_gap": 10, "first_window": 60,
              "stop": 0.25, "trail": 0.25, "max_hold": 80, "opposite": 0,
              "opm_cap": 0.20, "fcf_lo": -0.05, "fcf_hi": 0.10}

    def helper_blk(self, name, lo, hi, idx):
        arr = np.asarray(self.f[name][lo:hi])
        return arr[:, idx]

    def helper_rules(self, lo, hi, idx):
        """Rule mask for days lo..hi-1 (rows) over stock indices idx."""
        p = self.params
        g = p["lag_gap"]
        with np.errstate(invalid="ignore"):
            ok = (self.helper_blk("net_margin", lo, hi, idx) > 0)
            ok &= (self.helper_blk("net_margin", lo - g, hi - g, idx) <= 0)
            ok &= (self.helper_blk("net_margin", lo - 60, hi - 60, idx) <= 0)
            ok &= (self.helper_blk("net_margin", lo - 120, hi - 120, idx) <= 0)
            ok &= (self.helper_blk("net_margin", lo - 180, hi - 180, idx) <= 0)
            opm = self.helper_blk("op_margin", lo, hi, idx)
            if p["opposite"] == 1:
                ok &= (opm <= 0)
            else:
                ok &= (opm > 0)
            ok &= (self.helper_blk("market_cap", lo, hi, idx) >= p["min_mcap"])
            ok &= (self.helper_blk("adv20", lo, hi, idx) >= p["min_adv20"])
            ok &= (self.helper_blk("rev_growth_q", lo, hi, idx) >= p["min_rev_q"])
            ok &= (self.helper_blk("earnings_reaction", lo, hi, idx) >= p["min_reaction"])
            ok &= (self.helper_blk("days_to_earnings_est", lo, hi, idx) > p["min_days_to_earn"])
            ok &= ~(self.helper_blk("guidance_change", lo, hi, idx) == -1)
            ok &= ~(self.helper_blk("news_major_5d", lo, hi, idx) <= p["news_veto"])
        return ok

    def helper_rank(self, x):
        n = len(x)
        out = np.full(n, 0.5)
        valid = ~np.isnan(x)
        k = int(valid.sum())
        if k < 2:
            return out
        order = np.argsort(np.argsort(x[valid]))
        out[valid] = order / (k - 1.0)
        return out

    def eligible(self, t):
        return super().eligible(t)

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        res = np.full(n, np.nan)
        if t < 180 + p["first_window"] + 1:
            return res
        base = super().eligible(t)
        idx = np.where(base)[0]
        if len(idx) == 0:
            return res
        ok = self.helper_rules(t, t + 1, idx)[0]
        idx = idx[ok]
        if len(idx) == 0:
            return res
        w = p["first_window"]
        prev = self.helper_rules(t - w, t, idx)
        keep = ~prev.any(axis=0)
        idx = idx[keep]
        if len(idx) == 0:
            return res
        opc = np.minimum(np.asarray(self.f["op_margin_chg"][t])[idx], p["opm_cap"])
        fcf = np.clip(np.asarray(self.f["fcf_yield"][t])[idx], p["fcf_lo"], p["fcf_hi"])
        res[idx] = (self.helper_rank(opc) + self.helper_rank(fcf)) / 2.0
        return res

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None,
                      trail_pct=self.params["trail"], max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        pos = {s: i for i, s in enumerate(self.m.symbols)}
        nm = self.f["net_margin"][t]
        out = []
        for sym in held:
            j = pos.get(sym)
            if j is None:
                continue
            v = nm[j]
            if not np.isnan(v) and v <= 0:
                out.append(sym)
        return out

    def why(self, t, j):
        return "12-month net profit just turned positive; op margin %.1f%%" % (100 * self.f["op_margin"][t][j])
