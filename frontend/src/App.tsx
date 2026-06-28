import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BadgeAlert,
  Bot,
  Clock3,
  Download,
  Gauge,
  Play,
  Power,
  RefreshCw,
  ShieldCheck,
  WalletCards,
} from 'lucide-react';
import { fetchState, runOnce, startLoop, stopLoop } from './api';
import type { AccountPosition, AppState, EquityPoint, ExecutionResult, Round, SymbolDecision } from './types';

type Tab = 'decisions' | 'execution' | 'readme';
type MinuteEquityPoint = EquityPoint & { minuteTime: number; sourceTime: number };
type EquityHover = { x: number; y: number; point: MinuteEquityPoint; flip: boolean };

export function App() {
  const [state, setState] = useState<AppState | null>(null);
  const [tab, setTab] = useState<Tab>('decisions');
  const [error, setError] = useState<string | null>(null);
  const [manualBusy, setManualBusy] = useState(false);
  const [loopBusy, setLoopBusy] = useState(false);
  const [lastRefresh, setLastRefresh] = useState<string>('sync pending');

  const load = async () => {
    const data = await fetchState();
    setState(data);
    setLastRefresh(new Date().toLocaleTimeString());
    setError(null);
  };

  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
    const timer = window.setInterval(() => load().catch((err: Error) => setError(err.message)), 5000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (window.location.hash === '#modelchat') {
      window.location.replace('#trade-records');
    }
  }, []);

  const account = state?.account;
  const positions = account?.positions ?? [];
  const latest = state?.rounds?.at(-1);
  const balanceSampleAt = account?.sampledAt ?? latest?.timestamp ?? new Date().toISOString();
  const nextBalanceSampleAt = account?.nextSampleAt;
  const execution = latest?.execution ?? [];
  const unrealized = positions.reduce((sum, position) => sum + Number(position.unrealized_profit || 0), 0);
  const equity = Number(account?.balance?.USDT || 0) + unrealized;
  const available = Number(account?.balance?.availableBalance || 0);
  const executed = execution.filter((row) => row.status === 'executed' || row.status === 'dry_run').length;
  const rejected = execution.filter((row) => row.status === 'rejected' || row.status === 'error').length;
  const decisions = latest?.ai_response?.decisions ?? [];
  const loopEnabled = Boolean(state?.loop?.enabled || state?.config.autoStartLoop);
  const statusTone = state?.loop?.running ? 'active' : state?.config.autoStartLoop ? 'armed' : 'manual';

  const handleManualRun = async () => {
    setManualBusy(true);
    try {
      const response = await runOnce();
      setError(response.accepted ? null : response.message);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setManualBusy(false);
    }
  };

  const handleLoopToggle = async () => {
    setLoopBusy(true);
    try {
      const response = loopEnabled ? await stopLoop() : await startLoop();
      setError(response.accepted ? null : response.message);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoopBusy(false);
    }
  };

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <div className="brandCopy">
            <span>last refresh {lastRefresh}</span>
          </div>
        </div>
        <div className="toolbar">
          <IconButton label="Refresh" onClick={() => load().catch((err: Error) => setError(err.message))}>
            <RefreshCw size={16} />
          </IconButton>
          <IconButton label="Run one decision round" onClick={handleManualRun} disabled={manualBusy || state?.loop?.running}>
            <Play size={16} />
          </IconButton>
          <button
            className={`loopButton ${loopEnabled ? 'enabled' : ''}`}
            type="button"
            onClick={handleLoopToggle}
            disabled={loopBusy || !state}
            aria-pressed={loopEnabled}
            title={loopEnabled ? 'Stop automatic loop' : 'Start automatic loop'}
          >
            <Power size={15} />
            <span>{loopEnabled ? 'Stop Loop' : 'Start Loop'}</span>
          </button>
          <IconButton label="Export visible state" onClick={() => downloadJson(state)}>
            <Download size={16} />
          </IconButton>
        </div>
      </header>

      <section className="commandDeck" aria-label="system status">
        <StatusCell label="Mode" value={state ? (state.config.dryRun ? 'DRY RUN' : 'LIVE') : 'SYNC'} tone={state?.config.dryRun ? 'blue' : state ? 'red' : undefined} />
        <StatusCell label="Network" value={state ? (state.config.testnet ? 'TESTNET' : 'MAINNET') : '--'} />
        <StatusCell label="Loop" value={state?.loop?.running ? 'RUNNING' : state?.config.autoStartLoop ? 'AUTO' : 'MANUAL'} tone={statusTone} />
        <StatusCell label="Capital" value={money(equity)} />
        <StatusCell label="Last Round" value={latest ? shortTime(latest.timestamp) : 'NONE'} />
        <StatusCell label="Next Run" value={state?.loop?.running ? 'NOW' : shortTime(state?.loop?.nextRunAt ?? undefined)} />
      </section>


      <main className="workspace" id="arena">
        <section className="mainGrid">
          <div className="metricGrid">
            <Metric icon={<WalletCards size={15} />} label="Account Value" value={money(equity)} />
            <Metric icon={<Gauge size={15} />} label="Available" value={money(available)} />
            <Metric icon={<Activity size={15} />} label="Unrealized P&L" value={signed(unrealized)} tone={unrealized >= 0 ? 'green' : 'red'} />
            <Metric icon={<Bot size={15} />} label="Open Positions" value={String(positions.length)} />
            <Metric icon={<Clock3 size={15} />} label="Latest Round" value={latest ? latest.run_id.slice(-8) : '-'} />
            <Metric icon={<ShieldCheck size={15} />} label="Executed" value={String(executed)} tone="green" />
            <Metric icon={<ShieldCheck size={15} />} label="Rejected" value={String(rejected)} tone={rejected ? 'red' : undefined} />
          </div>

          <section className="panel chartPanel">
            <PanelHead
              title="Account Equity Curve"
              right={<ModeStrip state={state} />}
            />
            <EquityChart
              points={state?.equity ?? []}
              current={loopEnabled ? { timestamp: balanceSampleAt, equity, available, positions: positions.length } : undefined}
            />
            <div className="equityFooter">
              <span>Equity</span>
              <b>{money(equity)}</b>
              <small>
                {loopEnabled
                  ? `sampled ${shortTime(balanceSampleAt)}${nextBalanceSampleAt ? ` - next ${shortTime(nextBalanceSampleAt)}` : ''}`
                  : 'loop disabled - not recording equity curve'}
              </small>
            </div>
          </section>

          <div className="lowerGrid">
            <section className="panel tablePanel" id="positions">
              <PanelHead title="Positions" subtitle={`${positions.length} current exchange positions`} />
              <PositionsTable positions={positions} />
            </section>
            <section className="panel chatPanel" id="trade-records">
              <PanelHead title="Trade Records" subtitle={latest ? `${shortTime(latest.timestamp)} latest execution` : 'recent executions'} />
              <TradeRecords rounds={state?.rounds ?? []} />
            </section>
          </div>
        </section>

        <aside className="sidePanel" id="audit">
          <PanelHead title="AI Output" subtitle={state?.loop?.running ? 'decision loop running' : 'decision stream'} />
          <div className="tabs">
            {(['decisions', 'execution', 'readme'] as Tab[]).map((item) => (
              <button key={item} className={tab === item ? 'active' : ''} onClick={() => setTab(item)}>
                {item.toUpperCase()}
              </button>
            ))}
          </div>
          <SideContent tab={tab} decisions={decisions} execution={execution} state={state} />
          {error && <div className="errorLine">{error}</div>}
        </aside>
      </main>
    </div>
  );
}

function IconButton({ children, label, onClick, disabled }: { children: React.ReactNode; label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button className="iconButton" type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled}>
      {children}
    </button>
  );
}

function StatusCell({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div className={`statusCell ${tone ?? ''}`}>
      <span>{label}</span>
      <b>{value}</b>
    </div>
  );
}

function Metric({ icon, label, value, tone }: { icon: React.ReactNode; label: string; value: string; tone?: 'green' | 'red' }) {
  return (
    <div className="metric">
      <span className="metricLabel">
        {icon}
        {label}
      </span>
      <b className={tone}>{value}</b>
    </div>
  );
}

function PanelHead({ title, subtitle, right }: { title: string; subtitle?: string; right?: React.ReactNode }) {
  return (
    <div className="panelHead">
      <div className="panelTitle">
        <b>{title}</b>
        {subtitle && <span>{subtitle}</span>}
      </div>
      {right}
    </div>
  );
}

function ModeStrip({ state }: { state: AppState | null }) {
  if (!state) {
    return (
      <div className="modeStrip">
        <span>SYNC</span>
        <span>--</span>
        <span>MANUAL</span>
      </div>
    );
  }
  return (
    <div className="modeStrip">
      <span className={state.config.dryRun ? 'blue' : 'red'}>{state.config.dryRun ? 'DRY RUN' : 'LIVE'}</span>
      <span>{state.config.testnet ? 'TESTNET' : 'MAINNET'}</span>
      <span>{state.loop.running ? 'RUNNING' : state.config.autoStartLoop ? `${state.config.loopIntervalSeconds ?? 0}s` : 'MANUAL'}</span>
    </div>
  );
}

function EquityChart({ points, current }: { points: EquityPoint[]; current?: EquityPoint }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [hover, setHover] = useState<EquityHover | null>(null);
  const series = useMemo(() => {
    const buckets = new Map<number, MinuteEquityPoint>();
    const sourcePoints = current ? [...points, current] : points;
    sourcePoints.forEach((point) => {
      const sourceTime = new Date(point.timestamp).getTime();
      if (!Number.isFinite(point.equity) || !Number.isFinite(sourceTime)) return;
      const minuteTime = Math.floor(sourceTime / 60000) * 60000;
      const previous = buckets.get(minuteTime);
      if (!previous || sourceTime >= previous.sourceTime) {
        buckets.set(minuteTime, {
          ...point,
          timestamp: new Date(minuteTime).toISOString(),
          minuteTime,
          sourceTime,
        });
      }
    });
    return [...buckets.values()].sort((a, b) => a.minuteTime - b.minuteTime);
  }, [points, current]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const box = canvas?.parentElement;
    if (!canvas || !box) return;
    const dpr = window.devicePixelRatio || 1;
    const width = Math.max(420, box.clientWidth);
    const height = Math.max(170, box.clientHeight);
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!series.length) {
      ctx.fillStyle = '#6c746d';
      ctx.font = '12px ui-monospace, SFMono-Regular, Consolas, monospace';
      ctx.fillText('Loop disabled · no equity samples recorded', 24, 34);
      return;
    }

    const pad = { l: 58, r: 24, t: 26, b: 32 };
    const plotW = width - pad.l - pad.r;
    const plotH = height - pad.t - pad.b;
    const moneyValues = series.map((point) => point.equity);
    let minMoney = Math.min(...moneyValues);
    let maxMoney = Math.max(...moneyValues);
    const spread = maxMoney - minMoney;
    const padding = Math.max(spread * 0.18, 2);
    minMoney -= padding;
    maxMoney += padding;
    if (maxMoney - minMoney < 10) {
      const center = (maxMoney + minMoney) / 2;
      minMoney = center - 5;
      maxMoney = center + 5;
    }
    const firstTime = series[0]?.minuteTime ?? Date.now();
    const lastTime = series.at(-1)?.minuteTime ?? firstTime + 60000;
    const timeSpan = Math.max(lastTime - firstTime, 60000);
    const xAt = (point: MinuteEquityPoint) => pad.l + ((point.minuteTime - firstTime) / timeSpan) * plotW;
    const yMoney = (value: number) => pad.t + plotH - ((value - minMoney) / (maxMoney - minMoney)) * plotH;

    ctx.font = '11px ui-monospace, SFMono-Regular, Consolas, monospace';
    ctx.strokeStyle = '#d7d2c5';
    ctx.fillStyle = '#6c746d';
    for (let index = 0; index <= 4; index += 1) {
      const y = pad.t + (plotH * index) / 4;
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(width - pad.r, y);
      ctx.stroke();
      ctx.fillText((maxMoney - ((maxMoney - minMoney) * index) / 4).toFixed(0), 14, y + 4);
    }

    const drawLine = (color: string, yGetter: (point: EquityPoint) => number, lineWidth: number) => {
      if (!series.length) return;
      ctx.beginPath();
      series.forEach((point, index) => {
        const x = xAt(point);
        const y = yGetter(point);
        if (index === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = lineWidth;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.stroke();
    };

    drawLine('#138455', (point) => yMoney(point.equity), 2.8);

    const last = series.at(-1);
    if (last) {
      const x = xAt(last);
      ctx.fillStyle = '#138455';
      ctx.beginPath();
      ctx.arc(x, yMoney(last.equity), 4, 0, Math.PI * 2);
      ctx.fill();
    }
    if (hover && series.some((point) => point.minuteTime === hover.point.minuteTime)) {
      ctx.save();
      ctx.strokeStyle = 'rgba(17, 19, 18, 0.34)';
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(hover.x, pad.t);
      ctx.lineTo(hover.x, pad.t + plotH);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#fffdf6';
      ctx.strokeStyle = '#138455';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(hover.x, hover.y, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }
    ctx.fillStyle = '#6c746d';
    ctx.fillText(series[0]?.timestamp ? minuteTime(series[0].timestamp) : '-', pad.l, height - 14);
    const endLabel = series.at(-1)?.timestamp ? minuteTime(series.at(-1)?.timestamp) : '-';
    ctx.fillText(endLabel, width - pad.r - ctx.measureText(endLabel).width, height - 14);
  }, [hover, series]);

  const handlePointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const box = canvas?.parentElement;
    if (!canvas || !box || !series.length) return;

    const rect = canvas.getBoundingClientRect();
    const width = Math.max(420, box.clientWidth);
    const height = Math.max(170, box.clientHeight);
    const pad = { l: 58, r: 24, t: 26, b: 32 };
    const plotW = width - pad.l - pad.r;
    const plotH = height - pad.t - pad.b;
    const firstTime = series[0]?.minuteTime ?? Date.now();
    const lastTime = series.at(-1)?.minuteTime ?? firstTime + 60000;
    const timeSpan = Math.max(lastTime - firstTime, 60000);
    const xAt = (point: MinuteEquityPoint) => pad.l + ((point.minuteTime - firstTime) / timeSpan) * plotW;

    const moneyValues = series.map((point) => point.equity);
    let minMoney = Math.min(...moneyValues);
    let maxMoney = Math.max(...moneyValues);
    const spread = maxMoney - minMoney;
    const padding = Math.max(spread * 0.18, 2);
    minMoney -= padding;
    maxMoney += padding;
    if (maxMoney - minMoney < 10) {
      const center = (maxMoney + minMoney) / 2;
      minMoney = center - 5;
      maxMoney = center + 5;
    }
    const yMoney = (value: number) => pad.t + plotH - ((value - minMoney) / (maxMoney - minMoney)) * plotH;
    const mouseX = Math.min(Math.max(event.clientX - rect.left, pad.l), width - pad.r);
    const nearest = series.reduce((best, point) => (Math.abs(xAt(point) - mouseX) < Math.abs(xAt(best) - mouseX) ? point : best), series[0]);
    const hoverX = xAt(nearest);
    setHover({ x: hoverX, y: yMoney(nearest.equity), point: nearest, flip: hoverX > width - 170 });
  };

  return (
    <div className="chartStage">
      <canvas ref={canvasRef} onPointerMove={handlePointerMove} onPointerLeave={() => setHover(null)} />
      <div className="chartLegend">
        <span className="equityDot">5m Balance</span>
      </div>
      {hover && (
        <div className={`equityTooltip ${hover.flip ? 'flip' : ''}`} style={{ left: hover.x, top: hover.y }}>
          <time>{minuteDateTime(hover.point.timestamp)}</time>
          <b>{money(hover.point.equity)}</b>
        </div>
      )}
    </div>
  );
}

function PositionsTable({ positions }: { positions: AccountPosition[] }) {
  if (!positions.length) {
    return (
      <div className="emptyState">
        <BadgeAlert size={22} />
        <span>No open positions</span>
      </div>
    );
  }
  return (
    <div className="tableScroll">
      <table>
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Side</th>
            <th>Qty</th>
            <th>Entry</th>
            <th>Mark</th>
            <th>P&L</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((position) => (
            <tr key={position.symbol}>
              <td>
                <b>{position.symbol}</b>
              </td>
              <td className={position.side === 'LONG' ? 'blue' : 'red'}>{position.side}</td>
              <td>{num(position.quantity, 4)}</td>
              <td>{num(position.entry_price, 6)}</td>
              <td>{num(position.mark_price, 6)}</td>
              <td className={position.unrealized_profit >= 0 ? 'green' : 'red'}>{signed(position.unrealized_profit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TradeRecords({ rounds }: { rounds: Round[] }) {
  const rows = rounds
    .flatMap((round) =>
      (round.execution ?? []).map((execution) => ({
        ...execution,
        runId: round.run_id,
        timestamp: round.timestamp,
      })),
    )
    .reverse()
    .slice(0, 30);

  if (!rows.length) {
    return <EmptyPanel text="No trade records." />;
  }

  return (
    <div className="tableScroll">
      <table className="recordTable">
        <thead>
          <tr>
            <th>Time</th>
            <th>Symbol</th>
            <th>Action</th>
            <th>Status</th>
            <th>Message</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.runId}-${row.symbol}-${index}`}>
              <td>{shortTime(row.timestamp)}</td>
              <td>
                <b>{row.symbol}</b>
              </td>
              <td className={row.action === 'LONG' ? 'blue' : row.action === 'SHORT' ? 'red' : undefined}>{row.action}</td>
              <td>
                <span className={`statusTag ${row.status}`}>{row.status}</span>
              </td>
              <td className="recordMessage">{row.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModelChat({ latest }: { latest?: Round }) {
  if (!latest) {
    return (
      <div className="emptyState">
        <Bot size={22} />
        <span>AI output will appear after the first round.</span>
      </div>
    );
  }
  const decisions = latest.ai_response.decisions ?? [];
  return (
    <div className="chatList">
      <ChatCard title="Portfolio" avatar="PF" color="#138455" body={latest.ai_response.portfolio_summary || 'No summary.'} timestamp={latest.timestamp} />
      {decisions.slice(0, 5).map((decision, index) => (
        <ChatCard
          key={`${decision.symbol}-${index}`}
          title={`${decision.symbol} / ${decision.action}`}
          avatar={String(decision.opportunity_rank || index + 1)}
          color={decision.action === 'LONG' ? '#2f5cff' : decision.action === 'SHORT' ? '#c53d36' : '#9d9a90'}
          body={decision.public_commentary || decision.reasoning || '-'}
          timestamp={latest.timestamp}
        />
      ))}
    </div>
  );
}

function ChatCard({ title, avatar, color, body, timestamp }: { title: string; avatar: string; color: string; body: string; timestamp: string }) {
  return (
    <article className="chatCard" style={{ borderColor: color }}>
      <span className="avatar" style={{ backgroundColor: color }}>
        {avatar.slice(0, 2)}
      </span>
      <div>
        <header>
          <b>{title}</b>
          <time>{shortTime(timestamp)}</time>
        </header>
        <p>{body}</p>
      </div>
    </article>
  );
}

function SideContent({ tab, decisions, execution, state }: { tab: Tab; decisions: SymbolDecision[]; execution: ExecutionResult[]; state: AppState | null }) {
  if (tab === 'execution') {
    return (
      <div className="sideScroll">
        {execution.length ? execution.map((row, index) => <ExecutionCard key={`${row.symbol}-${index}`} row={row} />) : <EmptyPanel text="No execution rows." />}
      </div>
    );
  }
  if (tab === 'readme') {
    return (
      <div className="sideScroll prose">
        <h3>A Better Benchmark</h3>
        <p>FastAPI owns the account snapshot, DeepSeek decision loop, risk guard, execution path, optional scheduler, and JSONL audit store.</p>
        <p>React renders the arena: account curve, model tape, current positions, decision audit, and a manual round trigger.</p>
        <dl>
          <dt>Mode</dt>
          <dd>{state?.config.dryRun ? 'DRY RUN' : 'LIVE'}</dd>
          <dt>Network</dt>
          <dd>{state?.config.testnet ? 'TESTNET' : 'MAINNET'}</dd>
          <dt>Symbols</dt>
          <dd>{state?.config.symbols.length ?? 0}</dd>
          <dt>Scheduler</dt>
          <dd>{state?.config.autoStartLoop ? 'AUTO' : 'MANUAL'}</dd>
          <dt>Tokens</dt>
          <dd>{formatTokens(state?.rounds?.at(-1)?.ai_cost_cny)}</dd>
        </dl>
      </div>
    );
  }
  return (
    <div className="sideScroll">
      {decisions.length ? decisions.map((decision, index) => <DecisionCard key={`${decision.symbol}-${index}`} decision={decision} />) : <EmptyPanel text="No decisions." />}
    </div>
  );
}

function EmptyPanel({ text }: { text: string }) {
  return (
    <div className="emptyState">
      <BadgeAlert size={22} />
      <span>{text}</span>
    </div>
  );
}

function DecisionCard({ decision }: { decision: SymbolDecision }) {
  const stopLoss = decision.stop_loss ?? decision.exit_plan?.stop_loss ?? '-';
  const takeProfit = decision.take_profit ?? decision.exit_plan?.take_profit ?? '-';
  return (
    <article className={`decisionCard ${decision.action.toLowerCase()}`}>
      <header>
        <b>DeepSeek / {decision.symbol}</b>
        <span>{decision.action}</span>
      </header>
      <div className="pillGrid">
        <Pill label="Confidence" value={String(decision.confidence ?? '-')} />
        <Pill label="Rank" value={String(decision.opportunity_rank ?? '-')} />
        <Pill label="Risk" value={decision.risk_level ?? '-'} />
        <Pill label="SL / TP" value={`${stopLoss} / ${takeProfit}`} />
      </div>
      <p>{decision.thesis || decision.reasoning || '-'}</p>
      <small>{decision.trigger_price_area || decision.exit_plan?.invalidation_condition || decision.invalidation_condition || '-'}</small>
    </article>
  );
}

function ExecutionCard({ row }: { row: ExecutionResult }) {
  return (
    <article className={`decisionCard ${row.status}`}>
      <header>
        <b>{row.symbol}</b>
        <span>{row.status}</span>
      </header>
      <p>{row.message}</p>
    </article>
  );
}

function Pill({ label, value }: { label: string; value: string }) {
  return (
    <span className="pill">
      {label}
      <b>{value}</b>
    </span>
  );
}

function money(value: number) {
  return `${Number(value || 0).toFixed(2)} USDT`;
}

function signed(value: number) {
  const number = Number(value || 0);
  return `${number >= 0 ? '+' : ''}${number.toFixed(4)}`;
}

function num(value: number, digits: number) {
  return Number(value || 0).toFixed(digits);
}

function formatTokens(cost?: Round['ai_cost_cny']) {
  if (!cost) return '-';
  const hit = Number(cost.prompt_cache_hit_tokens || 0);
  const miss = Number(cost.prompt_cache_miss_tokens || 0);
  const out = Number(cost.completion_tokens || 0);
  return `${Number(cost.total_tokens || hit + miss + out).toLocaleString()} total / in ${hit + miss} / out ${out}`;
}

function shortTime(ts?: string) {
  if (!ts) return '-';
  const date = new Date(ts);
  return Number.isNaN(date.getTime()) ? '-' : date.toLocaleTimeString();
}

function minuteTime(ts?: string) {
  if (!ts) return '-';
  const date = new Date(ts);
  return Number.isNaN(date.getTime()) ? '-' : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function minuteDateTime(ts?: string) {
  if (!ts) return '-';
  const date = new Date(ts);
  return Number.isNaN(date.getTime())
    ? '-'
    : date.toLocaleString([], { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function downloadJson(state: AppState | null) {
  if (!state) return;
  const blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `ai-trading-state-${Date.now()}.json`;
  link.click();
  URL.revokeObjectURL(link.href);
}

