# 18 — Backtest Analytics Definitions (M5)

Source of truth for every metric shown in the backtest report. Implemented in `backend/app/backtest/metrics.py`.
Money is `Decimal` rounded to paise (2 dp). Ratios are `Decimal` rounded to 6 dp. A ratio with a zero denominator
is reported as `null`, never as `0` or infinity.

## Inputs

| Symbol | Meaning |
|---|---|
| $C_0$ | initial capital |
| $E_t$ | mark-to-market equity at the close of bar $t$ (cash plus open position at the close price) |
| $E_T$ | final equity (`final_equity`) |
| $N$ | number of trades |
| $p_i$ | net P&L of trade $i$ (gross P&L minus itemized costs) |
| $\Delta t$ | bar interval in seconds |

## Metrics

| Key | Definition |
|---|---|
| `initial_capital` | $C_0$ |
| `final_equity` | $E_T$ |
| `net_pnl` | $\sum_i p_i$ |
| `gross_pnl` | $\sum_i \text{gross}_i$, before costs |
| `total_costs` | $\sum_i \text{costs}_i$, all legs (brokerage, STT, exchange, SEBI, stamp duty, GST) |
| `net_return` | $(E_T - C_0) / C_0$ |
| `cagr` | $(E_T / C_0)^{1/Y} - 1$, where $Y$ = span from the first to the last equity point in years (365.25 days). `null` if $Y \le 0$ or $E_T \le 0$. |
| `max_drawdown` | $\max_t \frac{\text{peak}_t - E_t}{\text{peak}_t}$, where $\text{peak}_t = \max_{s \le t} E_s$ and peak $> 0$ |
| `number_of_trades` | $N$ |
| `win_rate` | (trades with $p_i > 0$) / $N$. `null` if $N = 0$. |
| `profit_factor` | $\sum_{p_i>0} p_i \,/\, \left|\sum_{p_i<0} p_i\right|$. `null` if there are no losing trades. |
| `expectancy` | $\text{net\_pnl} / N$, average net P&L per trade. `null` if $N = 0$. |
| `avg_win` | mean of $p_i > 0$. `null` if none. |
| `avg_loss` | mean of $p_i < 0$ (negative). `null` if none. |
| `payoff_ratio` | `avg_win` divided by the absolute value of `avg_loss`. `null` if either is missing. |
| `exposure` | bars with a position held during the bar / total equity bars. A bar counts if a position was open after that bar's open fill, or is still open at its close. |
| `turnover` | total traded value (buys plus sells) / $C_0$ |
| `sharpe_like` | see below. This is not a risk-free-adjusted Sharpe ratio. |

### Sharpe-like

Per-bar simple returns $r_t = (E_t - E_{t-1}) / E_{t-1}$ for $E_{t-1} > 0$.

Concretely, with $B_d = 375 \cdot 60 / \Delta t$ bars per session and $B_y = 250 \cdot B_d$ bars per year:

$$
\text{SharpeLike} = \frac{\bar r}{s_r} \cdot \sqrt{B_y}
$$

where $s_r$ is the sample standard deviation ($n-1$). `null` if fewer than 2 returns or zero variance.
No risk-free rate is subtracted. Treat it as a relative indicator only. With very few trades it is not meaningful.

## Equity curve

- One point per bar inside the requested range, marked at the bar close.
- Warm-up bars before `from` never add a point and never fill an order.
- The last bar of each IST session squares off any open position (MIS), so the curve is flat overnight.

## Costs

Itemized per leg by `backend/app/backtest/costs.py` (model `in_equity_intraday_v1`). Rates are approximate and must be
reviewed before anyone relies on cost figures. The UI shows this caveat next to the cost table.

## Reproducibility

The report stores `result_sha256`, a SHA-256 of the canonical JSON of the results. A rerun with the same inputs
(strategy version, instrument, range, capital, slippage, cost model) produces the same hash. The UI "Re-run and
compare" action checks this.
