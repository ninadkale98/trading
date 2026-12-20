"""Good earnings reaction on a day the whole market fell: good news that may be priced too slowly."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class GoodNewsBadTape(FeatureStrategy):
    name = "good_news_bad_tape"
    version = "1"
    description = ("Good earnings reaction on a day the whole market fell. SPY dropped 1% or more on the reaction day, "
                   "yet the stock still rose and beat SPY by 3% to 25%. Sales are growing, the company is profitable, "
                   "worth at least $1B and trades at least $5M a day. Buy 2 to 10 trading days after the report, on the "
                   "first day it qualifies. 20% safety stop and 20% trailing stop, hold up to 55 trading days, and sell "
                   "before the next report. Setting opposite=1 runs the comparison group (market did not fall).")
    hypothesis = ("When the market drops 1% or more, investors focus on the market and on cutting risk. A company that "
                  "reports well that day rises less in plain price terms, is less visible on gainer lists, and may be "
                  "sold by funds reducing overall exposure. Its good news is therefore priced less completely, leaving "
                  "more drift. The other side is sellers acting for market reasons, not company reasons. Counter-view: "
                  "rising on a bad day may attract extra attention, and the group may simply hold defensive, low-beta "
                  "stocks.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {
        "opposite": 0,
        "min_days_since": 2,
        "max_days_since": 10,
        "spy_down": -0.01,
        "spy_tolerance": 0.002,
        "min_raw_ret": 0.0,
        "min_reaction": 0.03,
        "max_reaction": 0.25,
        "min_rev_growth": 0.05,
        "min_net_margin": 0.0,
        "min_mcap": 1e9,
        "min_adv20": 5e6,
        "min_days_to_earnings": 30,
        "min_news_major": -4,
        "z_cap": 8.0,
        "growth_cap": 0.5,
        "stop": 0.20,
        "trail": 0.20,
        "max_hold": 55,
        "exit_days_to_earnings": 3,
    }

    def helper_company(self, s, cols):
        """The rules that can change from day to day, for day s and the stocks in cols. Vetoes: NaN passes."""
        p = self.params
        f = self.f
        with np.errstate(invalid="ignore"):
            ok = ((f["rev_growth_q"][s][cols] >= p["min_rev_growth"])
                  & (f["net_margin"][s][cols] > p["min_net_margin"])
                  & (f["market_cap"][s][cols] >= p["min_mcap"])
                  & (f["adv20"][s][cols] >= p["min_adv20"])
                  & (f["days_to_earnings_est"][s][cols] > p["min_days_to_earnings"]))
            ok &= ~(f["eps_surprise_px"][s][cols] < 0)
            ok &= ~(f["guidance_change"][s][cols] == -1)
            ok &= ~(f["release_tone"][s][cols] < 0)
            ok &= ~(f["news_major_5d"][s][cols] <= p["min_news_major"])
        return ok

    def helper_spy_median(self, t):
        """SPY's reaction-day return for each days-since value: the median over all stocks sharing that day."""
        p = self.params
        lo, hi = p["min_days_since"], p["max_days_since"]
        dse = self.f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            cols = np.flatnonzero((dse >= lo) & (dse <= min(hi, t - 1)))
        days = dse[cols].astype(int)
        spy = self.f["ret_1d"][t - days, cols] - self.f["earnings_reaction"][t][cols]
        finite = np.isfinite(spy)
        days, spy = days[finite], spy[finite]
        med = np.full(hi - lo + 1, np.nan)
        if len(spy) == 0:
            return med
        order = np.lexsort((spy, days))
        days, spy = days[order], spy[order]
        wanted = np.arange(lo, hi + 1)
        start = np.searchsorted(days, wanted, side="left")
        count = np.searchsorted(days, wanted, side="right") - start
        has = count > 0
        first, n = start[has], count[has]
        med[has] = (spy[first + (n - 1) // 2] + spy[first + n // 2]) / 2.0
        return med

    def helper_candidates(self, t):
        """Columns that pass every rule today for the first time for this report, with their pre-reaction volatility."""
        p = self.params
        lo, hi = p["min_days_since"], p["max_days_since"]
        none = (np.zeros(0, dtype=int), np.zeros(0))
        dse = self.f["days_since_earnings"][t]
        reaction = self.f["earnings_reaction"][t]
        with np.errstate(invalid="ignore"):
            cols = np.flatnonzero((dse >= lo) & (dse <= min(hi, t - 1))
                                  & (reaction >= p["min_reaction"]) & (reaction <= p["max_reaction"]))
        if len(cols) == 0:
            return none

        # These figures are fixed by the report: reaction-day return, SPY's return, volatility the day before.
        days = dse[cols].astype(int)
        r = t - days
        raw = self.f["ret_1d"][r, cols]
        spy = raw - reaction[cols]
        vol = self.f["vol60"][r - 1, cols]
        with np.errstate(invalid="ignore"):
            market = spy >= 0 if p["opposite"] else spy <= p["spy_down"]
            keep = market & (raw >= p["min_raw_ret"]) & (vol > 0) & np.isfinite(vol)
        keep &= self.helper_company(t, cols)
        if not keep.any():
            return none
        cols, days, spy, vol = cols[keep], days[keep], spy[keep], vol[keep]

        # Drop outliers (bad data): SPY's return must agree across stocks that share a reaction day.
        with np.errstate(invalid="ignore"):
            keep = np.abs(spy - self.helper_spy_median(t)[days - lo]) <= p["spy_tolerance"]
        cols, days, vol = cols[keep], days[keep], vol[keep]
        if len(cols) == 0:
            return none

        keep = super().eligible(t)[cols] & earnings_clear(self.f, t)[cols]
        cols, days, vol = cols[keep], days[keep], vol[keep]

        # First qualifying day only: look back over earlier days of the same report.
        first = np.ones(len(cols), dtype=bool)
        for k in range(1, hi - lo + 1):
            check = np.flatnonzero(first & (days - k >= lo))
            if len(check) == 0 or t - k < 0:
                break
            past = cols[check]
            passed = ((self.f["days_since_earnings"][t - k][past] == days[check] - k)
                      & self.helper_company(t - k, past))
            if not passed.any():
                continue
            check, past = check[passed], past[passed]
            passed = super().eligible(t - k)[past] & earnings_clear(self.f, t - k)[past]
            first[check[passed]] = False
        return cols[first], vol[first]

    def eligible(self, t):
        ok = np.zeros(len(self.m.symbols), dtype=bool)
        ok[self.helper_candidates(t)[0]] = True
        return ok

    def helper_percentile(self, values):
        """Percentile (0 to 1) of each value within the array; ties share the same rank."""
        ordered = np.sort(values)
        low = np.searchsorted(ordered, values, side="left")
        high = np.searchsorted(ordered, values, side="right")
        return (low + high) / (2.0 * len(values))

    def score(self, t):
        p = self.params
        out = np.full(len(self.m.symbols), np.nan)
        cols, vol = self.helper_candidates(t)
        if len(cols) == 0:
            return out
        z = np.minimum(self.f["earnings_reaction"][t][cols] / (vol / np.sqrt(252.0)), p["z_cap"])
        growth = np.minimum(self.f["rev_growth_q"][t][cols], p["growth_cap"])
        out[cols] = (self.helper_percentile(z) + self.helper_percentile(growth)) / 2.0
        return out

    def plan(self, t, j):
        p = self.params
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), target=None, trail_pct=p["trail"],
                      max_hold=p["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        if not held:
            return []
        index = {symbol: j for j, symbol in enumerate(self.m.symbols)}
        left = self.f["days_to_earnings_est"][t]
        sells = []
        for symbol in held:
            j = index.get(symbol)
            if j is not None and np.isfinite(left[j]) and left[j] <= self.params["exit_days_to_earnings"]:
                sells.append(symbol)
        return sells

    def why(self, t, j):
        reaction = self.f["earnings_reaction"][t][j]
        days = int(self.f["days_since_earnings"][t][j])
        spy = self.f["ret_1d"][t - days, j] - reaction
        growth = self.f["rev_growth_q"][t][j]
        beta = self.f["beta_250"][t][j]
        beta_text = f"{beta:.2f}" if np.isfinite(beta) else "unknown"
        return (f"Beat SPY by {reaction:.1%} on its earnings reaction day while SPY moved {spy:.1%}; "
                f"quarterly sales growth {growth:.0%}; beta {beta_text}.")
