export type Action = 'LONG' | 'SHORT' | 'HOLD' | 'CLOSE';

export interface AccountPosition {
  symbol: string;
  side: 'LONG' | 'SHORT';
  quantity: number;
  entry_price: number;
  mark_price: number;
  leverage: number;
  unrealized_profit: number;
  margin_mode?: string;
}

export interface AccountSnapshot {
  balance: { USDT: number; availableBalance: number };
  positions: AccountPosition[];
  open_positions_count?: number;
  error?: string;
  sampledAt?: string;
  nextSampleAt?: string;
  sampleIntervalSeconds?: number;
}

export interface SymbolDecision {
  symbol: string;
  action: Action;
  confidence?: number;
  leverage?: number;
  position_size_percent?: number;
  reasoning?: string;
  market_regime?: string;
  opportunity_level?: string;
  opportunity_rank?: number;
  relative_strength_note?: string;
  trigger_price_area?: string;
  previous_decision_review?: string;
  thesis?: string;
  opportunity_cost_note?: string;
  public_commentary?: string;
  risk_level?: string;
  stop_loss?: number | null;
  take_profit?: number | null;
  invalidation_condition?: string;
  exit_plan?: {
    stop_loss?: number | null;
    take_profit?: number | null;
    invalidation_condition?: string;
    review_cadence?: string;
  };
}

export interface ExecutionResult {
  symbol: string;
  action: Action;
  status: 'executed' | 'skipped' | 'rejected' | 'error' | 'dry_run';
  message: string;
  raw?: unknown;
}

export interface Round {
  run_id: string;
  timestamp: string;
  ai_response: {
    decisions?: SymbolDecision[];
    portfolio_summary?: string;
    position_reports?: unknown[];
  };
  ai_usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
    prompt_cache_hit_tokens?: number;
    prompt_cache_miss_tokens?: number;
  };
  ai_cost_cny?: {
    model?: string;
    pricing_model?: string;
    currency?: string;
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
    prompt_cache_hit_tokens?: number;
    prompt_cache_miss_tokens?: number;
    input_cny?: number;
    output_cny?: number;
    estimated_cny?: number;
    unit_prices_per_million_tokens?: Record<string, number>;
  };
  ai_elapsed_ms?: number;
  execution: ExecutionResult[];
  prompt_chars?: number;
}

export interface EquityPoint {
  timestamp: string;
  equity: number;
  available: number;
  positions: number;
}

export interface LoopStatus {
  enabled: boolean;
  running: boolean;
  intervalSeconds: number;
  lastStartedAt: string | null;
  lastFinishedAt: string | null;
  nextRunAt: string | null;
  lastError: string | null;
}

export interface AppState {
  rounds: Round[];
  equity: EquityPoint[];
  decisions: SymbolDecision[];
  account: AccountSnapshot;
  loop: LoopStatus;
  config: {
    dryRun: boolean;
    testnet: boolean;
    symbols: string[];
    loopIntervalSeconds: number;
    autoStartLoop?: boolean;
  };
}
