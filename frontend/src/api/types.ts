/** API shapes (docs/05). Money fields arrive as strings; never parse them with floats for arithmetic. */

export const TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "60m", "1d"] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];
/** Any chart timeframe (C-2, D131): stored ones plus N minutes (1 to 375), weekly, and 1, 3, 6 or 12 months, built on read. */
export type ChartTimeframe = Timeframe | `${number}m` | "1w" | MonthTimeframe;
export type MonthTimeframe = "1mo" | "3mo" | "6mo" | "12mo";

export interface Instrument {
  id: string;
  symbol: string;
  exchange: string;
  segment: string;
  name: string;
  lot_size: number;
  tick_size: string;
  active: boolean;
  underlying_symbol?: string | null;
  expiry_date?: string | null;
  strike?: string | null;
  option_type?: string | null;
  data_source?: string;
  /** False for India VIX and test indices: shown in charts and lists, never traded. Absent on older servers. */
  tradable?: boolean;
  /** The broker's own token for live quotes; null when the instrument has none (synthetic). Absent in older saved watchlists. */
  instrument_token?: string | null;
}

/** [ts_utc_iso, open, high, low, close, volume, open_interest|null, quality_flags] */
export type CandleRow = [
  string,
  string,
  string,
  string,
  string,
  string,
  string | null,
  string[],
];

export interface IngestJob {
  id: string;
  source: string;
  instrument_id: string;
  timeframe: string;
  from: string;
  to: string;
  status: "SUCCEEDED" | "FAILED" | string;
  rows_ingested: number;
  quality_report: Record<string, unknown> | null;
  error: string | null;
  created_at: string | null;
}

/** [ts_utc_iso, value|null]; null marks warm-up bars. */
export type IndicatorRow = [string, string | null];

/** GET /api/v1/indicators response. Values are decimal strings. */
export interface IndicatorResponse {
  name: string;
  timeframe: Timeframe;
  params: Record<string, number>;
  series: Record<string, IndicatorRow[]>;
}

/** GET /api/v1/live/candles response. */
export interface LiveResponse {
  timeframe: Timeframe;
  data_sources: string[];
  market_open: boolean;
  as_of: string;
  rows: CandleRow[];
}

/* ---- Strategies (M4, docs/06 DSL v1) ---- */

export type RuleOperand = string | { const: string };

export interface CompareCondition {
  type: "compare";
  left: RuleOperand;
  op: ">" | ">=" | "<" | "<=" | "==";
  right: RuleOperand;
}

export interface CrossoverCondition {
  type: "crossover";
  left: RuleOperand;
  right: RuleOperand;
  direction: "above" | "below";
}

export interface RuleGroup {
  type: "group";
  op: "AND" | "OR";
  conditions: RuleCondition[];
}

/** Rule document 1.7: an order-flow figure. A yes or no figure has no `op` and `value`. */
export interface OrderFlowCondition {
  type: "orderflow";
  metric: string;
  params: Record<string, string | number>;
  op?: CompareCondition["op"] | null;
  value?: string | null;
}

export type RuleCondition = CompareCondition | CrossoverCondition | OrderFlowCondition | RuleGroup;

export interface StrategyIndicator {
  id: string;
  type: string;
  params: Record<string, number>;
}

export interface StrategyRisk {
  position_sizing: { method: string; value: string };
  stop_loss: { method: string; value: string };
  target?: { method: string; value: string } | null;
  trailing_stop?: { enabled: boolean; method?: "percent" | "atr" | null; value?: string | null };
  max_risk_per_trade?: string | null;
  max_daily_loss?: string | null;
  /** Rule document 1.5, backtest only. */
  partial_exits?: PartialExits | null;
}

export interface PartialExitStep {
  method: string;
  value: string;
  close_percent: string;
}

export interface PartialExits {
  steps: PartialExitStep[];
  move_stop_to_entry: boolean;
}

/** One leg of a multi-leg option strategy (rule document 1.5, backtest only). */
export interface OptionLeg {
  action: "BUY" | "SELL";
  right: "CE" | "PE";
  /** ATM, ATM+n or ATM-n. */
  moneyness: string;
  expiry: "CURRENT_WEEK" | "NEXT_WEEK" | "CURRENT_MONTH";
  ratio: number;
}

/** Rule document 1.8, backtest only: buy the option whose premium rises first. */
export interface PremiumBreakout {
  /** IST HH:MM. The strike and each side's reference premium are taken at this time. */
  reference_time: string;
  rise: { method: "points" | "percent"; value: string };
  /** Strikes out of the money for both sides; negative is in the money. */
  strike_offset: number;
  expiry: "CURRENT_WEEK" | "NEXT_WEEK" | "CURRENT_MONTH";
  sides: "both" | "CE" | "PE";
}

/** One day of a premium breakout run, from the backtest report. */
export interface BreakoutDay {
  date: string;
  reference_ts: string | null;
  index_close: string | null;
  references: { right: "CE" | "PE"; symbol: string; strike: string; expiry: string; premium: string }[];
  breakout_ts: string | null;
  side: "CE" | "PE" | null;
  premium: string | null;
  note: string;
}

export interface StrategyDsl {
  dsl_schema_version: string;
  meta: { name: string; description?: string };
  context: {
    timeframe: Timeframe;
    session_filter: { start: string; end: string } | null;
    /** IST HH:MM, DSL 1.3. Open positions close at the first bar starting at or after it. */
    exit_time?: string | null;
    /** Forex centres (sydney, tokyo, london, new_york), DSL 1.4. Runs on a Forex pair only. */
    market_sessions?: string[];
  };
  indicators: StrategyIndicator[];
  entry: RuleGroup;
  exit: RuleGroup;
  /** A saved version returns absent blocks as null. */
  short_entry?: RuleGroup | null;
  short_exit?: RuleGroup | null;
  option?: { right: "CE" | "PE"; moneyness: string; expiry: "CURRENT_WEEK" | "NEXT_WEEK" | "CURRENT_MONTH" } | null;
  /** 2 to 4 legs; replaces `option`. Rule document 1.5, backtest only. */
  options?: OptionLeg[] | null;
  /** Replaces the entry and exit rules. Rule document 1.8, backtest only. */
  premium_breakout?: PremiumBreakout | null;
  risk: StrategyRisk;
}

/** The two sides of the app. */
export type AppSide = "india" | "forex";

export interface StrategyTemplate {
  id: string;
  name: string;
  /** "signals" marks the template for outside-signal deployments. */
  category?: string;
  description: string;
  /** The sides of the app that offer it. */
  markets?: AppSide[];
  dsl_json: StrategyDsl;
}

export interface StrategySummary {
  id: string;
  name: string;
  description: string;
  created_at: string;
  /** The sides of the app that list it, from its rules and where it has been run. */
  markets?: AppSide[];
}

export interface StrategyVersion {
  id: string;
  strategy_id: string;
  version_int: number;
  dsl_schema_version: string;
  validated: boolean;
  created_at: string;
  dsl_json: StrategyDsl;
}

export interface ValidationIssue {
  path: string;
  message: string;
}

export interface ValidationResult {
  valid: boolean;
  errors: ValidationIssue[];
}

export interface StrategySignal {
  ts: string;
  type: "ENTER_LONG" | "EXIT" | "ENTER_SHORT" | "EXIT_SHORT";
  reason: string;
}

/** GET /api/v1/strategies/{id}/versions/{n}/signals response. */
export interface SignalsResponse {
  instrument_id: string;
  timeframe: Timeframe;
  to: string | null;
  signals: StrategySignal[];
}

/* ---- Backtests (M5, docs/07 Part A) ---- */

/** Cost leg or total: every value is a 2dp decimal string. */
export type CostBreakdown = Record<string, string>;

/** Metric values are decimal strings, integers, or null when a ratio has no denominator. */
export type BacktestMetrics = Record<string, string | number | null>;

/** POST /api/v1/backtests and GET /api/v1/backtests/{id} response. */
export interface BacktestRun {
  id: string;
  strategy_version_id: string;
  instrument_id: string;
  timeframe: Timeframe;
  from_ts: string;
  to_ts: string;
  status: string;
  cost_model: Record<string, string>;
  config: Record<string, unknown>;
  data_snapshot: Record<string, unknown>;
  result_sha256: string;
  metrics: BacktestMetrics;
  costs_itemized: CostBreakdown;
  /** null for a run that trades no option. */
  premium_source?: PremiumSource | null;
  created_at: string;
  finished_at: string;
}

/** Where an option backtest's premiums came from: stored real contract candles, or a model on the synthetic underlying. */
export interface PremiumSource {
  source: "MODEL" | "REAL";
  label: string;
  reason?: string;
  note?: string;
}

/** GET /api/v1/backtests/{id}/trades item. */
export interface BacktestTrade {
  seq: number;
  side: string;
  qty: number;
  entry_ts: string;
  entry_price: string;
  exit_ts: string;
  exit_price: string;
  exit_reason: string;
  gross_pnl: string;
  costs: string;
  pnl: string;
  mae: string;
  mfe: string;
  margin?: string | null;
  /** `position`, `structure` and `legs` are present only for partial-exit and multi-leg runs. */
  costs_json: { buy: CostBreakdown; sell: CostBreakdown; position?: number; structure?: "NET_DEBIT" | "NET_CREDIT"; legs?: TradeLeg[] };
}

export interface TradeLeg {
  leg: number;
  action: "BUY" | "SELL";
  right: "CE" | "PE";
  strike: string | number;
  expiry: string;
  symbol: string;
  ratio: number;
  qty: number;
  entry_price: string;
  exit_price: string;
  gross_pnl: string;
  costs: string;
  net_pnl: string;
  margin: string | null;
}

/** One line per position in the report; its rows are trade `seq` numbers. */
export interface ReportPosition {
  position: number;
  rows: number[];
  qty: number;
  entry_ts: string;
  exit_ts: string;
  exit_reason: string;
  gross_pnl: string;
  costs: string;
  net_pnl: string;
}

/** GET /api/v1/backtests/{id}/report response. */
export interface BacktestReport {
  run_id: string;
  result_sha256: string;
  config: Record<string, unknown>;
  cost_model: Record<string, string>;
  costs_itemized: CostBreakdown;
  metrics: BacktestMetrics;
  skipped: { ts: string; reason: string }[];
  equity_curve: { ts: string; equity: string }[];
  data_snapshot: Record<string, unknown>;
  premium_source?: PremiumSource | null;
  positions?: ReportPosition[];
  multi_leg?: { legs: OptionLeg[]; margin: { rule: string; note: string }; level_test: string };
  premium_breakout?: { rule: PremiumBreakout; days: BreakoutDay[]; note: string };
}

/* ---- Paper trading (M6, docs/05, docs/07 Part B). Money fields are decimal strings. ---- */

export interface PaperAccount {
  id: string;
  name: string;
  mode: string;
  base_currency: string;
  capital: string;
  created_at: string;
}

/** How a table names a contract (docs/20): symbol, expiry, strike and CE or PE. */
export interface InstrumentDisplay {
  symbol: string;
  segment: string;
  expiry: string | null;
  strike: string | null;
  option_type: string | null;
}

export interface PaperPosition {
  instrument_id: string;
  instrument?: InstrumentDisplay | null;
  net_qty: number;
  avg_price: string;
  mark_price: string;
  market_value: string;
  blocked_margin: string;
  unrealized_pnl: string;
  realized_pnl: string;
}

/** GET /api/v1/paper/accounts/{id} response. */
export interface PaperAccountView {
  id: string;
  name: string;
  mode: string;
  base_currency: string;
  capital: string;
  cash: string;
  equity: string;
  realized_pnl: string;
  kill_switch: boolean;
  risk_profile: {
    max_order_qty: number;
    max_notional: string;
    max_open_positions: number;
    max_daily_loss: string;
    max_trade_loss?: string;
    version: number;
  };
  positions: PaperPosition[];
  created_at: string;
}

export interface PaperDeployment {
  id: string;
  account_id: string;
  strategy_version_id: string;
  instrument_id: string;
  instrument?: InstrumentDisplay | null;
  mode: string;
  timeframe: Timeframe;
  from_ts: string;
  slippage_bps: string;
  cost_model_id: string;
  enabled: boolean;
  cursor_ts: string | null;
  pending: string | null;
  has_position: boolean;
  data_halt_ts: string | null;
  blocked_days: string[];
  realized_by_day: Record<string, string>;
  signal_source?: "rules" | "external";
  signal_webhook_enabled?: boolean;
  created_at: string;
}

/** POST /api/v1/paper/deployments/{id}/step response. */
export interface PaperStepResult {
  deployment_id: string;
  bars_available: number;
  bars_used: number;
  processed: number;
  cursor_ts: string | null;
  filled: number;
  rejected: number;
  blocked: number;
  order_ids: string[];
  data_halted_at: string | null;
  cash: string;
}

export interface PaperOrder {
  id: string;
  account_id: string;
  deployment_id: string | null;
  instrument_id: string;
  instrument?: InstrumentDisplay | null;
  mode: string;
  side: "BUY" | "SELL" | string;
  order_type: string;
  qty: number;
  ref_price: string | null;
  status: string;
  reason: string;
  decided_ts: string | null;
}

export interface PaperOrderEvent {
  seq: number;
  event_type: string;
  payload: Record<string, unknown> | null;
  ts_utc: string | null;
}

export interface PaperExecution {
  seq: number;
  side: string;
  qty: number;
  price: string;
  fee: string;
  ts_utc: string | null;
}

/** GET /api/v1/paper/orders/{id} response. */
export interface PaperOrderDetail extends PaperOrder {
  events: PaperOrderEvent[];
  executions: PaperExecution[];
}

export interface PaperLedgerRow {
  seq: number;
  entry_type: string;
  amount: string;
  balance_after: string;
  ref_order_id: string | null;
  ts_utc: string | null;
}

export interface PaperRiskEvent {
  seq: number;
  deployment_id: string | null;
  order_id: string | null;
  rule: string;
  decision: "REJECT" | "HALT" | "INFO" | string;
  reason: string;
  ts_utc: string | null;
}

export interface PaperSignal {
  id: string;
  deployment_id: string;
  source: string;
  action: "ENTER_LONG" | "ENTER_SHORT" | "EXIT";
  received_at: string;
  status: "PENDING" | "CONSUMED" | "IGNORED" | "EXPIRED";
  status_reason: string;
  bar_ts: string | null;
  note: string;
  /** True for a PENDING signal no stored bar can decide yet (D103). */
  waiting_for_bars?: boolean;
  waiting_note?: string;
  last_bar_ts?: string | null;
}

export interface ReconcileCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface ReconcilePosition {
  instrument_id: string;
  rebuilt_qty: number;
  stored_qty: number;
  rebuilt_realized: string;
  stored_realized: string;
  ok: boolean;
}

/** GET /api/v1/paper/accounts/{id}/reconciliation response. Reports only; never corrects. */
export interface ReconcileReport {
  status: "OK" | "MISMATCH" | string;
  checks: ReconcileCheck[];
  positions: ReconcilePosition[];
  cash: { ledger: string; expected: string };
}

/** One option row of GET /api/v1/fno/chain and /fno/chain/live. Numbers are decimal strings. */
export interface ChainRow {
  symbol: string;
  right: "CE" | "PE";
  strike: string;
  premium: string | null;
  bid: string | null;
  ask: string | null;
  oi: string | null;
  iv: string | null;
  delta: string | null;
  gamma: string | null;
  theta: string | null;
  vega: string | null;
  /** Live rows only: the quote passed the fill rules, so IV and Greeks come from it. */
  usable?: boolean;
  quote_at?: string | null;
  /** Live rows only: open interest change since the previous close; null when the quote does not say. */
  oi_change?: string | null;
  /** Live rows only: seconds since this leg's quote; null with no quote. */
  quote_age_seconds?: number | null;
  /** Live rows only: "live" (stream or a timed quote call), "stored", or null. */
  quote_source?: string | null;
}

export interface OptionChain {
  underlying: string;
  expiry: string;
  as_of: string;
  spot: string;
  strike_step: string;
  atm_strike: string;
  /** "synthetic" for the as-of chain, "flattrade_live" for the live chain. */
  data_source: string;
  /** "assumed" (placeholder vol) or "market" (solved from quotes). */
  iv_source: string;
  rates_status: string;
  caveat: string;
  /** Live chain only. Null when not enough open interest is known. */
  put_call_ratio?: string | null;
  max_pain?: string | null;
  /** Live chain only: the nearest future expiring on or after the option expiry. */
  futures_price?: string | null;
  futures_symbol?: string | null;
  futures_expiry?: string | null;
  spot_source?: string | null;
  quotes_refused?: number;
  rest_error?: string | null;
  rows: ChainRow[];
}

export interface ExpiryList {
  underlying: string;
  expiries: string[];
}

/** GET /api/v1/alerts/status. Channel names only; no secret is ever returned. */
export interface AlertStatus {
  channels: string[];
  throttle_seconds: number;
  daily_summary: boolean;
}

export interface AlertTestResult {
  channel: string;
  ok: boolean;
  error: string;
}

/** POST /api/v1/alerts/test response. */
export interface AlertTestResponse {
  configured: boolean;
  results: AlertTestResult[];
}

/** One account of GET /api/v1/paper/summary. Money is a decimal string; null means "not known". */
export interface DailySummaryAccount {
  account_id: string;
  account_name: string;
  day: string;
  mode: string;
  trades: number;
  wins: number;
  losses: number;
  gross_pnl: string;
  costs: string;
  realized_pnl: string;
  /** Today only: a past day's mark cannot be rebuilt. */
  unrealized_pnl: string | null;
  open_positions: number;
  max_drawdown: string;
  risk_events: { rule: string; decision: string; count: number }[];
  data_gaps: { ts: string; reason: string }[];
}

export interface DailySummary {
  day: string;
  mode: string;
  accounts: DailySummaryAccount[];
}
