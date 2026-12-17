"""Stocks that reported well, then dropped in sympathy with rivals' bad reports, bought for a rebound."""
import numpy as np

from core.backtest.engine import Signal
from core.strategy.base import FeatureStrategy, earnings_clear


class PeerContagionRebound(FeatureStrategy):
    name = "peer_contagion_rebound"
    version = "1"
    description = ("Stock reported 8-40 days ago and was received well (reaction >= +1%), has fallen at least 4% "
                   "more than the market over 5 days but is no longer falling today. Meanwhile at least 5 large "
                   "peers in its sector (market cap >= $2B) just reported (0-4 days ago) with an average clipped "
                   "reaction <= -1.5%. Profitable, growing, liquid, no bad news, no lowered guidance, no negative "
                   "EPS surprise. First eligible day per report only. Hold up to 25 days, 20% stop, sell before "
                   "the next report.")
    hypothesis = ("When several large companies in a sector report badly, investors sell the whole sector through "
                  "ETFs and baskets. A company that already reported well has shown its own numbers, so its "
                  "sympathy drop should partly reverse within about a month as stock pickers separate it from the "
                  "group. Basket selling is faster and cheaper than checking each member, so the edge can persist. "
                  "Risk: the rivals' bad news may be real sector news that hits this company next quarter.")
    needs_fundamentals = True
    min_adv = 5_000_000
    max_new_per_day = 3
    holds_through_earnings = False
    params = {
        "opposite": 0, "min_group": 30, "peer_cap": 2e9, "min_peers": 5, "peer_clip": 0.15,
        "peer_thresh": -0.015, "dse_min": 8, "dse_max": 40, "min_react": 0.01, "rel_drop": -0.04,
        "min_cap": 1e9, "min_adv20": 5e6, "min_days_to_earn": 20, "cap_score": 0.15,
        "stop": 0.20, "max_hold": 25, "exit_days_to_earn": 3, "new_report_dse": 2,
    }

    fired_arr = None
    last_t = -1
    sym_idx = None

    def eligible(self, t):
        return super().eligible(t) & earnings_clear(self.f, t)

    def score(self, t):
        p = self.params
        n = len(self.m.symbols)
        nan = np.full(n, np.nan)
        if self.fired_arr is None or t <= self.last_t:
            self.fired_arr = np.full(n, -1.0)
        self.last_t = t

        # cheap early exit: need enough recently reporting large peers
        dse = self.x("days_since_earnings", t)
        cap = self.x("market_cap", t)
        react = self.x("earnings_reaction", t)
        with np.errstate(invalid="ignore"):
            peer = (cap >= p["peer_cap"]) & (dse >= 0) & (dse <= 4) & np.isfinite(react)
        if int(peer.sum()) < p["min_peers"]:
            return nan

        ret60 = self.x("ret_60d", t)
        rss = self.x("rs_sector_60", t)
        with np.errstate(invalid="ignore"):
            key = np.round(ret60 - rss, 5)
            valid = np.isfinite(key)
        vi = np.where(valid)[0]
        if len(vi) == 0:
            return nan
        _, inv, counts = np.unique(key[vi], return_inverse=True, return_counts=True)
        inv = np.asarray(inv).reshape(-1)
        g = len(counts)
        pm = peer[vi]
        r = np.clip(np.nan_to_num(react[vi]), -p["peer_clip"], p["peer_clip"])
        sums = np.bincount(inv[pm], weights=r[pm], minlength=g)
        cnt = np.bincount(inv[pm], minlength=g)
        with np.errstate(invalid="ignore", divide="ignore"):
            avg = np.where((cnt >= p["min_peers"]) & (counts >= p["min_group"]), sums / np.maximum(cnt, 1), np.nan)
        peer_avg = nan.copy()
        peer_avg[vi] = avg[inv]
        # peers exclude the stock itself: remove own contribution
        own = np.zeros(n, dtype=bool)
        own[vi] = pm
        cnt_o = np.full(n, np.nan)
        cnt_o[vi] = cnt[inv]
        sum_o = np.full(n, np.nan)
        sum_o[vi] = sums[inv]
        rr = np.zeros(n)
        rr[vi] = r
        with np.errstate(invalid="ignore", divide="ignore"):
            cn = cnt_o - own
            pa = np.where((cn >= p["min_peers"]) & np.isfinite(peer_avg), (sum_o - np.where(own, rr, 0.0)) / np.maximum(cn, 1), np.nan)

        with np.errstate(invalid="ignore"):
            if p["opposite"]:
                ok = pa >= 0
            else:
                ok = pa <= p["peer_thresh"]
            ok &= (dse >= p["dse_min"]) & (dse <= p["dse_max"]) & (react >= p["min_react"]) & (cap >= p["min_cap"])
        if not ok.any():
            return nan

        r5 = self.x("ret_5d", t)
        r1 = self.x("ret_1d", t)
        with np.errstate(invalid="ignore"):
            big = cap >= 1e9
            med = np.nanmedian(r5[big]) if big.any() else np.nan
            rel = r5 - med
            ok &= (rel <= p["rel_drop"]) & (r1 >= 0)
        if not ok.any():
            return nan

        adv = self.x("adv20", t)
        opm = self.x("op_margin", t)
        rg = self.x("rev_growth_q", t)
        dte = self.x("days_to_earnings_est", t)
        news = self.x("news_major_5d", t)
        guid = self.x("guidance_change", t)
        eps = self.x("eps_surprise_px", t)
        with np.errstate(invalid="ignore"):
            ok &= (adv >= p["min_adv20"]) & (opm > 0) & (rg >= 0) & (dte > p["min_days_to_earn"])
            ok &= ~(news <= -4)
            ok &= ~(guid == -1)
            ok &= ~(eps < 0)
            rid = t - np.nan_to_num(dse, nan=-999.0)
            ok &= (self.fired_arr != rid)
        if not ok.any():
            return nan
        ok &= self.eligible(t)

        idx = np.where(ok)[0]
        if len(idx) == 0:
            return nan
        self.fired_arr[idx] = rid[idx]
        a = np.minimum(react[idx], p["cap_score"])
        b = np.minimum(-rel[idx], p["cap_score"])
        m = len(idx)
        if m > 1:
            ra = np.argsort(np.argsort(a)).astype(float) / (m - 1)
            rb = np.argsort(np.argsort(b)).astype(float) / (m - 1)
        else:
            ra = np.ones(1)
            rb = np.ones(1)
        out = nan.copy()
        out[idx] = (ra + rb) / 2.0
        return out

    def plan(self, t, j):
        c = self.m.close[t, j]
        return Signal(self.m.symbols[j], stop=c * (1 - self.params["stop"]), target=None, trail_pct=None,
                      max_hold=self.params["max_hold"], tag=self.name)

    def exits(self, t, m, held):
        p = self.params
        if not held:
            return []
        if self.sym_idx is None:
            self.sym_idx = {s: i for i, s in enumerate(self.m.symbols)}
        dte = self.x("days_to_earnings_est", t)
        dse = self.x("days_since_earnings", t)
        out = []
        for s in held:
            i = self.sym_idx.get(s)
            if i is None:
                continue
            d1 = dte[i]
            d2 = dse[i]
            if (np.isfinite(d1) and d1 <= p["exit_days_to_earn"]) or (np.isfinite(d2) and d2 <= p["new_report_dse"]):
                out.append(s)
        return out

    def why(self, t, j):
        return "Reported well, sympathy drop while sector peers reported badly; rebound setup"
