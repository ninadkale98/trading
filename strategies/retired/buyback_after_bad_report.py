"""Buyback after a bad report: a company shrinking its share count gets punished on earnings, then has room to buy its own stock."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy


class BuybackAfterBadReport(FeatureStrategy):
    name = "buyback_after_bad_report"
    version = "1"
    description = (
        "Company that has been shrinking its share count gets punished on earnings. Share count (company value ÷ price) "
        "down 3% to 15% over a year, earnings 3 to 15 trading days ago with a move of -5% to -30% against SPY, free cash "
        "flow yield at least 4%, profitable, debt-to-equity 0 to 2, week return no worse than -5%, worth ≥ $1B, trading "
        "≥ $5M/day, next report more than 30 days away. Skips lowered guidance and major bad news. Only the first "
        "qualifying day per report. 25% stop, no trailing stop, hold up to 80 trading days (through the next report). "
        "Set opposite=1 for the comparison group of share issuers (count up 3% to 15%). Caution: the share count assumes "
        "company value and close use the same price adjustment; verify that and hand-check 10 names against filings "
        "before trusting results.")
    hypothesis = (
        "Mechanism: companies that buy back stock have tended to outperform later, and the effect is linked to the market "
        "overreacting to bad news beforehand (Ikenberry, Lakonishok & Vermaelen 1995; Peyer & Vermaelen 2009). A company "
        "that cut its share count by 3% or more in a year and has the cash flow to continue can buy more once its usual "
        "trading blackout ends after the report. That is a steady buyer facing headline sellers and funds that cut "
        "positions after a bad quarter. It is the company-level version of insider_buys_the_drop. The edge may persist "
        "because share-count changes sit in filings and get less attention than EPS. Counter-view: many companies buy "
        "back at bad prices, published effects shrink, and a bad report may mean cash flow is about to fall and the "
        "buyback will stop. Expected trades: roughly 200-500 (a guess). PROVEN WRONG if any of these hold: excess vs SPY "
        "per trade < +1.0%; t_vs_twin < 1.5; excess without its best year <= 0.3%; fewer than 100 trades; or the main "
        "group does not beat the opposite=1 group (share issuers) by at least 1.5% per trade. A t below about 2.8 is only "
        "a sign of life.")
    needs_fundamentals = True
    holds_through_earnings = True
    min_adv = 5_000_000
    max_new_per_day = 3
    params = {
        "opposite": 0,
        "share_lookback": 250, "min_chg": 0.03, "max_chg": 0.15, "max_day_jump": 0.10,
        "min_days_since": 3, "max_days_since": 15,
        "min_reaction": -0.30, "max_reaction": -0.05,
        "min_fcf_yield": 0.04, "min_net_margin": 0.0, "min_de": 0.0, "max_de": 2.0,
        "min_ret_5d": -0.05, "min_mcap": 1e9, "min_adv20": 5e6, "min_days_to_earnings": 30,
        "veto_guidance": -1, "veto_news": -4,
        "rank_chg_cap": 0.10, "rank_fcf_cap": 0.15,
        "stop": 0.25, "max_hold": 80,
    }

    def helper_shares(self, start, end, cols):
        """Share count for rows start..end (inclusive) and the given stock columns."""
        with np.errstate(invalid="ignore", divide="ignore"):
            return self.f["market_cap"][start:end + 1][:, cols] / self.m.close[start:end + 1][:, cols]

    def helper_change(self, t):
        """Signed share change, flipped so that a positive value is the wanted direction."""
        every = slice(None)
        now = self.helper_shares(t, t, every)[0]
        then_row = t - self.params["share_lookback"]
        then = self.helper_shares(then_row, then_row, every)[0]
        with np.errstate(invalid="ignore", divide="ignore"):
            chg = now / then - 1.0
        return chg if self.params["opposite"] else -chg

    def helper_qual(self, t):
        """All eligibility rules and vetoes on day t, without the first-day rule."""
        p = self.params
        none = np.zeros(len(self.m.symbols), dtype=bool)
        if t < p["share_lookback"]:
            return none
        f = self.f
        with np.errstate(invalid="ignore"):
            since = f["days_since_earnings"][t]
            reaction = f["earnings_reaction"][t]
            de = f["debt_to_equity"][t]
            mask = (
                (since >= p["min_days_since"]) & (since <= p["max_days_since"])
                & (reaction >= p["min_reaction"]) & (reaction <= p["max_reaction"])
                & (f["fcf_yield"][t] >= p["min_fcf_yield"])
                & (f["net_margin"][t] > p["min_net_margin"])
                & (de >= p["min_de"]) & (de <= p["max_de"])
                & (f["ret_5d"][t] >= p["min_ret_5d"])
                & (f["market_cap"][t] >= p["min_mcap"])
                & (f["adv20"][t] >= p["min_adv20"])
                & (f["days_to_earnings_est"][t] > p["min_days_to_earnings"])
                & ~(f["guidance_change"][t] == p["veto_guidance"])
                & ~(f["news_major_5d"][t] <= p["veto_news"])
            )
        if not mask.any():
            return none
        mask = mask & super().eligible(t)
        x = self.helper_change(t)
        with np.errstate(invalid="ignore"):
            mask = mask & (x >= p["min_chg"]) & (x <= p["max_chg"])
        cols = np.flatnonzero(mask)
        if cols.size == 0:
            return none
        shares = self.helper_shares(t - p["share_lookback"], t, cols)
        with np.errstate(invalid="ignore", divide="ignore"):
            moves = np.abs(shares[1:] / shares[:-1] - 1.0)
            jumped = (moves > p["max_day_jump"]).any(axis=0)
        mask[cols[jumped]] = False
        return mask

    def helper_first(self, t):
        """Qualifying stocks on day t that had not already qualified for the same report."""
        p = self.params
        mask = self.helper_qual(t)
        since = self.f["days_since_earnings"]
        for k in range(1, p["max_days_since"] - p["min_days_since"] + 1):
            if not mask.any() or t - k < p["share_lookback"]:
                break
            with np.errstate(invalid="ignore"):
                same_report = since[t - k] == since[t] - k
            if not (mask & same_report).any():
                continue
            mask = mask & ~(same_report & self.helper_qual(t - k))
        return mask

    def eligible(self, t):
        return self.helper_first(t)

    def score(self, t):
        p = self.params
        out = np.full(len(self.m.symbols), np.nan)
        cols = np.flatnonzero(self.helper_first(t))
        if cols.size == 0:
            return out
        chg = np.minimum(self.helper_change(t)[cols], p["rank_chg_cap"])
        fcf = np.minimum(self.f["fcf_yield"][t][cols], p["rank_fcf_cap"])
        chg_pct = (chg[:, None] >= chg[None, :]).mean(axis=1)
        fcf_pct = (fcf[:, None] >= fcf[None, :]).mean(axis=1)
        out[cols] = (chg_pct + fcf_pct) / 2.0
        return out

    def plan(self, t, j):
        p = self.params
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - p["stop"]), target=None, trail_pct=None,
                      max_hold=p["max_hold"], tag=self.name)

    def why(self, t, j):
        since = int(self.f["days_since_earnings"][t][j])
        reaction = self.f["earnings_reaction"][t][j]
        fcf = self.f["fcf_yield"][t][j]
        chg = self.helper_change(t)[j]
        direction = "up" if self.params["opposite"] else "down"
        return (f"Share count {direction} {chg:.1%} in a year; fell {reaction:.1%} vs SPY on earnings "
                f"{since} trading days ago; free cash flow yield {fcf:.1%}.")
