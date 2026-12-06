"""Buy strong post-report stocks that gave back the gain with no new bad news and healthy filed numbers."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class BeatGivebackRebuy(FeatureStrategy):
    name = "beat_giveback_rebuy"
    version = "1"
    description = ("8-30 trading days after a well-received earnings report (stock beat SPY by 4-25% on the reaction day), "
                   "the stock has given back at least 60% of that jump (but is not down more than 10% from the pre-report "
                   "close), selling has stopped (5-day return >= -2%), no fresh heavy-volume selling, and the filed numbers "
                   "are healthy (quarterly sales growth >= 5%, positive operating margin). Skips negative EPS surprise, "
                   "lowered guidance, negative release tone or major bad news. Company >= $1B, >= $5M/day traded, next "
                   "report > 25 days away. Only the first eligible day per report. 20% stop, 20% trail, sell before the "
                   "next report, max 45 days. Param opposite=1 trades the comparison group that held its gain.")
    hypothesis = ("After a strong report, short-term traders take profit and a weak tape can drag the stock back to its "
                  "pre-report price. If no new bad news arrived and the numbers are healthy, the information behind the "
                  "jump is still true, and slower investors and analysts revising estimates should lift the price again. "
                  "Counter-view: a faded jump may mean the market reconsidered and rejected the news; comparing with "
                  "stocks that held their gain tests this directly.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"dse_min": 8, "dse_max": 30, "react_min": 0.04, "react_cap": 0.25, "keep_max": 0.4, "floor": 0.90,
              "ret5_min": -0.02, "heavy_age_min": 3, "min_rev_q": 0.05, "min_mcap": 1e9, "min_adv20": 5e6,
              "min_days_next": 25, "stop": 0.2, "trail": 0.2, "exit_days_to_earn": 3, "max_hold": 45, "opposite": 0}

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def helper_core(self, u, js, r):
        """Eligibility conditions evaluated on day u for stocks js whose reaction day is r (arrays)."""
        p = self.params
        f = self.f
        cl = self.m.close
        c = cl[u, js]
        p0 = cl[r - 1, js]
        cr = cl[r, js]
        er = f["earnings_reaction"][r, js]
        with np.errstate(invalid="ignore"):
            ok = (er >= p["react_min"]) & (er <= p["react_cap"])
            if p["opposite"] >= 0.5:
                ok &= c >= cr
            else:
                ok &= c <= p0 * (1 + p["keep_max"] * er)
            ok &= c >= p0 * p["floor"]
            ok &= f["ret_5d"][u][js] >= p["ret5_min"]
            h = f["heavy_sell_age"][u][js]
            ok &= ~(h <= p["heavy_age_min"])
            ok &= f["rev_growth_q"][u][js] >= p["min_rev_q"]
            ok &= f["op_margin"][u][js] > 0
            ok &= f["market_cap"][u][js] >= p["min_mcap"]
            ok &= f["adv20"][u][js] >= p["min_adv20"]
            ok &= f["days_to_earnings_est"][u][js] > p["min_days_next"]
            ok &= ~(f["eps_surprise_px"][u][js] < 0)
            ok &= ~(f["guidance_change"][u][js] == -1)
            ok &= ~(f["release_tone"][u][js] < 0)
            ok &= ~(f["news_major_5d"][u][js] <= -4)
        return ok

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        out = np.full(n, np.nan)
        if t < p["dse_max"] + 3:
            return out
        dse = self.f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            win = (dse >= p["dse_min"]) & (dse <= p["dse_max"])
        base = self.eligible(t) & win
        js = np.where(base)[0]
        if len(js) == 0:
            return out
        d = dse[js].astype(int)
        r = t - d
        ok = (r >= 1) & self.helper_core(t, js, np.maximum(r, 1))
        js, d, r = js[ok], d[ok], r[ok]
        if len(js) == 0:
            return out
        # only the first eligible day per report: no earlier day in the window qualified
        first = np.ones(len(js), dtype=bool)
        for k in range(1, p["dse_max"] - p["dse_min"] + 1):
            valid = (d - k >= p["dse_min"]) & first
            if not valid.any():
                break
            idx = np.where(valid)[0]
            prev = self.helper_core(t - k, js[idx], r[idx])
            first[idx[prev]] = False
        js, r = js[first], r[first]
        if len(js) == 0:
            return out
        er = np.minimum(self.f["earnings_reaction"][r, js], p["react_cap"])
        if p["opposite"] >= 0.5:
            sc = er
        else:
            p0 = self.m.close[r - 1, js]
            gb = 1 - (self.m.close[t, js] / p0 - 1) / self.f["earnings_reaction"][r, js]
            gb = np.clip(gb, 0.0, 1.1)
            sc = er * np.maximum(gb, 0.01)
        out[js] = sc
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None,
                      trail_pct=self.params["trail"], max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        pos = {s: i for i, s in enumerate(self.m.symbols)}
        dte = self.f["days_to_earnings_est"][t]
        out = []
        for s in held:
            i = pos.get(s)
            if i is None:
                continue
            v = dte[i]
            if v == v and v <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def why(self, t, j):
        d = self.f["days_since_earnings"][t][j]
        return "report jump faded %d days after the report, no new bad news" % int(d) if d == d else "faded report jump"
