"""Earnings beats reported on crowded days (many companies at once) drift up because inattentive investors under-react."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class BusyDayBeat(FeatureStrategy):
    name = "busy_day_beat"
    version = "1"
    description = ("Looks for companies that beat EPS estimates 2-10 trading days ago on a crowded reporting day "
                   "(at least 4% of all recently reporting companies reacted the same day), with a modest price "
                   "reaction (-3% to +10% vs SPY), growing quarterly sales, market cap >= $1B, >= $5M/day traded, "
                   "next report > 30 days away, and no lowered guidance or negative release tone. Ranked by "
                   "size of the surprise. Hold up to 55 days with 20% initial and trailing stops; sell before "
                   "the next earnings report.")
    hypothesis = ("When hundreds of companies report on the same day, analysts and investors cannot read them all, "
                  "so good news is priced more slowly (Hirshleifer, Lim & Teoh 2009). Distracted holders sell or "
                  "ignore a real beat. The edge should persist because reporting dates stay bunched together. "
                  "This measures inattention directly from the calendar instead of from a small price reaction.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {"busy_min": 0.04, "busy_max": 1.0, "dse_min": 2, "dse_max": 10, "min_surprise": 0.001,
              "surprise_cap": 0.03, "react_min": -0.03, "react_max": 0.10, "min_mcap": 1e9,
              "min_adv20": 5e6, "min_days_to_earn": 30, "exit_days_to_earn": 3,
              "stop": 0.20, "trail": 0.20, "max_hold": 55}

    def eligible(self, t):
        return super().eligible(t)

    def helper_busy(self, t):
        d = self.f["days_since_earnings"][t]
        n = len(d)
        with np.errstate(invalid="ignore"):
            win = (d >= 0) & (d <= 65)
        out = np.full(n, np.nan)
        total = int(win.sum())
        if total == 0:
            return out
        di = np.where(win, d, 0).astype(int)
        counts = np.bincount(di[win], minlength=70)
        out[win] = counts[di[win]] / total
        return out

    def score(self, t):
        p = self.params
        f = self.f
        d = f["days_since_earnings"][t]
        busy = self.helper_busy(t)
        sur = f["eps_surprise_px"][t]
        react = f["earnings_reaction"][t]
        gc = f["guidance_change"][t]
        tone = f["release_tone"][t]
        with np.errstate(invalid="ignore"):
            ok = (d >= p["dse_min"]) & (d <= p["dse_max"])
            ok &= (busy >= p["busy_min"]) & (busy < p["busy_max"])
            ok &= sur >= p["min_surprise"]
            ok &= (react >= p["react_min"]) & (react <= p["react_max"])
            ok &= f["rev_growth_q"][t] >= 0
            ok &= f["market_cap"][t] >= p["min_mcap"]
            ok &= f["adv20"][t] >= p["min_adv20"]
            ok &= f["days_to_earnings_est"][t] > p["min_days_to_earn"]
            ok &= ~(gc == -1)
            ok &= ~(tone < 0)
            ok &= self.eligible(t)
        return np.where(ok, np.minimum(sur, p["surprise_cap"]), np.nan)

    def exits(self, t, m, held):
        dte = self.f["days_to_earnings_est"][t]
        syms = np.asarray(self.m.symbols)
        out = []
        for s in held:
            idx = np.where(syms == s)[0]
            if len(idx) == 0:
                continue
            v = dte[idx[0]]
            if np.isfinite(v) and v <= self.params["exit_days_to_earn"]:
                out.append(s)
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        p = self.params
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def why(self, t, j):
        return "EPS beat on a crowded reporting day, modest reaction"
