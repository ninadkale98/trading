# sue_drift_loose v1: validation on 2023–2024 (2026-12-17)

**Verdict: FAILED.** Rules unchanged. 2025–2026 (holdout) was not loaded in this run.

Verdict rules, written before the run: *holds up* = beats SPY and fair random picks, t ≥ 2 vs the picks;
*inconclusive* = positive on both, t < 2; *fails* = zero or negative on either.

| Test | Trades | Avg return | vs SPY per trade | Fair random picks vs SPY | Strategy minus picks |
|---|---|---|---|---|---|
| 2016–2022, the 83 stocks covered on 2026-11-11 | 88 | +5.31% | +3.56% (t 2.44) | +1.38% | +2.19% (t 1.48) |
| 2016–2022, ~600 stocks covered now | 460 | +3.04% | +1.16% (t 2.21) | +0.63% | +0.53% (t 0.99) |
| **2023–2024, ~600 stocks** | 166 | +2.54% | **−2.19% (t −2.74)** | −0.26% | **−1.93% (t −2.31)** |

- 2023: −2.7% vs SPY (82 trades). 2024: −1.7% (84 trades). 40% of trades beat SPY. Without the 18 trades cut off by
  the end of the test: −2.85%. Same picks held 55 days with no stops: −2.28%, so the stops are not the cause.
- The first row reproduces the original lab run (id 25) exactly, so the light method matches the lab's.

The per-trade t-values ignore that trades cluster in earnings weeks. Monthly-cluster bootstrap, 90% range of the 2023–2024
excess vs SPY: −3.4% to −1.2%. Read the comparison with the picks as "did not beat them", not "proven worse than random".

## Why the original looked better
1. **Small sample.** On the 83 stocks the edge over fair picks was +2.19% (t 1.48, 88 trades); on ~600 stocks it was
   +0.53% (t 0.99, 460 trades).
2. **Coverage chosen with hindsight.** Alpha Vantage surprise history is loaded for today's most-traded stocks, biggest
   first (`_history_queue`, core/jobs/earnings.py): 83 stocks on 2026-11-11. Random picks from those 83 made +1.38% vs SPY,
   against about +0.57% for the lab's twin, which draws from ALL eligible stocks. So the lab's twin gap was inflated by
   roughly 0.8 points.

Average 60-day return vs SPY, with no price or liquidity filter (means, lifted by a few huge winners; in 2023–2024 the
covered stocks that pass the strategy's basic filters averaged +0.84% over 55 days, median −1.03%):

| | 2016–2022 | 2023–2024 |
|---|---|---|
| 600 most traded at the time | −0.10% | −1.41% |
| ~600 covered now (chosen in 2026) | +1.62% | +4.14% |
| Original 83 (chosen in 2026) | +2.31% | +5.46% |

Other strategies using `eps_surprise` / `eps_surprise_px` share the coverage problem and are suspect until re-tested with the
twin limited to covered stocks. Only sue_drift_loose was measured here.

Method: the lab engine, costs and SPY comparison, with prices loaded only for covered stocks; rs_rank ranked across the whole
market (checked against features_daily: median difference 0). Fair picks = RandomTwin limited to covered stocks, 20 seeds.
Not recorded in backtest_runs.
