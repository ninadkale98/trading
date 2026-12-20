"""Earnings beat drift, bought only when the stock is not already stretched far above its 50-day average."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class SueDriftUnstretched(FeatureStrategy):
    name = "sue_drift_unstretched"
    version = "1"
    description = ("Companies that just beat earnings estimates (2 to 10 trading days ago), rose at least 2% more than "
                   "SPY on the news and grew quarterly sales at least 5%. Company worth ≥ $1B, trading ≥ $5M/day, next "
                   "report more than 30 days away. Only the first day a report qualifies counts, and the stock is "
                   "skipped for that report if it is then more than 15% above its 50-day average. Sold before the next "
                   "report, on a 20% stop or trailing stop, or after 55 trading days.")
    hypothesis = ("Mechanism: analysts and funds update slowly after a confirmed beat, so the price drifts for weeks. "
                  "If the stock is already far above its 50-day average, fast traders have probably taken much of that "
                  "drift, and the buyer is paying the profit-takers. Beats in stocks that are not stretched should have "
                  "more drift left. The other side is holders who sell a modest rise because it looks like enough. "
                  "Counter-view: strong momentum plus a beat may be the best combination (sue_drift_loose did well), in "
                  "which case this filter removes the winners. One change versus the parent: a cap on distance above "
                  "the 50-day average. Expected trades: roughly 150-220 (a guess; the parent had 252). PROVEN WRONG if "
                  "any of these hold: excess vs SPY per trade is not above the parent's +1.52%; t_vs_twin < 1.5; excess "
                  "without its best year <= 0.5%; fewer than 100 trades; or the main group does not beat the opposite=1 "
                  "group by at least 1.0% per trade. After 64 backtests, a t below about 2.8 counts only as a sign of "
                  "life.")
    needs_fundamentals = True
    holds_through_earnings = False
    params = {
        "min_days_since": 2, "max_days_since": 10,
        "min_surprise": 0.001, "min_reaction": 0.02, "min_rev_growth": 0.05,
        "min_mcap": 1e9, "min_adv20": 5e6, "min_days_to_earnings": 30,
        "max_dist_sma50": 0.15, "opposite": 0,
        "surprise_cap": 0.05, "reaction_cap": 0.25,
        "stop": 0.20, "trail": 0.20, "exit_days_to_earnings": 3, "max_hold": 55,
    }

    def helper_features_ok(self, d, idx):
        """The parent's feature thresholds on day d, for the stocks in idx only."""
        p = self.params
        f = self.f
        with np.errstate(invalid="ignore"):
            return ((f["eps_surprise_px"][d][idx] >= p["min_surprise"])
                    & (f["earnings_reaction"][d][idx] >= p["min_reaction"])
                    & (f["rev_growth_q"][d][idx] >= p["min_rev_growth"])
                    & (f["market_cap"][d][idx] >= p["min_mcap"])
                    & (f["adv20"][d][idx] >= p["min_adv20"])
                    & (f["days_to_earnings_est"][d][idx] > p["min_days_to_earnings"]))

    def eligible(self, t):
        p = self.params
        out = np.zeros(len(self.m.symbols), dtype=bool)
        dse = self.f["days_since_earnings"][t]
        with np.errstate(invalid="ignore"):
            idx = np.flatnonzero((dse >= p["min_days_since"]) & (dse <= p["max_days_since"]))
        if idx.size == 0:
            return out
        idx = idx[self.helper_features_ok(t, idx)]
        if idx.size == 0:
            return out
        base = super().eligible(t) & earnings_clear(self.f, t)
        idx = idx[base[idx]]
        if idx.size == 0:
            return out

        # Did the same report already pass the parent's conditions on an earlier day?
        since = dse[idx]
        prior = np.zeros(idx.size, dtype=bool)
        lookback = min(t, int(since.max()) - p["min_days_since"])
        for k in range(1, lookback + 1):
            d = t - k
            same_report = (self.f["days_since_earnings"][d][idx] == since - k) & (since - k >= p["min_days_since"])
            passed = same_report & ~prior
            if not passed.any():
                continue
            passed = passed & self.helper_features_ok(d, idx)
            if not passed.any():
                continue
            base = super().eligible(d) & earnings_clear(self.f, d)
            prior = prior | (passed & base[idx])
        idx = idx[~prior]

        # The stretch filter is applied only on that first day.
        dist = self.f["dist_sma50"][t][idx]
        with np.errstate(invalid="ignore"):
            if p["opposite"]:
                side = dist > p["max_dist_sma50"]
            else:
                side = dist <= p["max_dist_sma50"]
        out[idx[side]] = True
        return out

    def score(self, t):
        p = self.params
        out = np.full(len(self.m.symbols), np.nan)
        idx = np.flatnonzero(self.eligible(t))
        n = idx.size
        if n == 0:
            return out
        total = np.zeros(n)
        for feature, cap in (("eps_surprise_px", p["surprise_cap"]), ("earnings_reaction", p["reaction_cap"])):
            values = np.minimum(self.f[feature][t][idx], cap)
            ordered = np.sort(values)
            # Average rank, so values tied at the cap get the same percentile.
            total += (np.searchsorted(ordered, values, side="left")
                      + np.searchsorted(ordered, values, side="right")) / (2.0 * n)
        out[idx] = total / 2.0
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
        days = self.f["days_to_earnings_est"][t]
        limit = self.params["exit_days_to_earnings"]
        return [s for s in held if s in index and np.isfinite(days[index[s]]) and days[index[s]] <= limit]

    def why(self, t, j):
        return (f"Earnings beat of {self.f['eps_surprise_px'][t, j]:.2%} of the share price, "
                f"{self.f['earnings_reaction'][t, j]:+.1%} vs SPY on the report, "
                f"{self.f['dist_sma50'][t, j]:+.1%} from the 50-day average.")
