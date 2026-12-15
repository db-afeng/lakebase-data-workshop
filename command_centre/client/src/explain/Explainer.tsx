import { Button } from '@databricks/appkit-ui/react';
import { Pause, Play, ShoppingCart } from 'lucide-react';
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { ago } from '@/lib/format';
import type { LiveState } from '@/lib/live';
import { useNow } from '@/lib/live';
import { Sim, ageTone, sawSvg, timelineSvg, type SimParams } from './sim';

// ─────────────────────────────── small building blocks ───────────────────────────────

const Code = ({ children }: { children: ReactNode }) => (
  <code className="rounded bg-muted px-1.5 py-px font-mono text-[0.88em]">{children}</code>
);

function Section({ n, title, intro, children }: { n: number; title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <section className="mt-12 first:mt-0">
      <h2 className="text-xl font-semibold tracking-tight">
        <span className="mr-2 text-muted-foreground tabular-nums">{n}</span>
        {title}
      </h2>
      {intro && <div className="mt-2 max-w-[80ch] text-[15px] leading-relaxed text-muted-foreground">{intro}</div>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const Panel = ({ className = '', children }: { className?: string; children: ReactNode }) => (
  <div className={`rounded-xl border bg-card p-5 text-card-foreground ${className}`}>{children}</div>
);

/** Dark code block; stays dark in both themes so the coloured terms read the same. */
const Formula = ({ children }: { children: ReactNode }) => (
  <div className="my-3 overflow-x-auto rounded-lg bg-[#1b3139] px-4 py-2.5 font-mono text-[13px] leading-relaxed whitespace-nowrap text-white dark:bg-black/50">
    {children}
  </div>
);
const Cmt = ({ children }: { children: ReactNode }) => <span className="text-[#9fb3bb]">{children}</span>;

// ─────────────────────────────── 0. the real numbers, right now ───────────────────────────────

function RealNow({ live }: { live: LiveState }) {
  const now = useNow(100);
  const f = live.freshness;
  const age = f?.newestOrderMs ? now + live.skewMs - f.newestOrderMs : null;
  const lag = f?.snapshotMs && f.newestOrderMs ? f.snapshotMs - f.newestOrderMs : null;
  return (
    <div className="mt-5 inline-flex flex-wrap items-baseline gap-x-6 gap-y-1 rounded-lg border bg-muted/50 px-4 py-2.5 text-sm">
      <span className="font-medium">On this dashboard right now:</span>
      <span>
        data age{' '}
        <b className="tabular-nums" style={{ color: age === null ? undefined : ageTone(age) }}>
          {age === null ? '–' : ago(age)}
        </b>
      </span>
      <span>
        snapshot lag <b className="tabular-nums">{lag === null ? '–' : ago(Math.max(0, lag))}</b>
      </span>
      <span className="text-muted-foreground">(the same numbers as the header, from the real Real-Time warehouse)</span>
    </div>
  );
}

// ─────────────────────────────── 2. pipeline stepper ───────────────────────────────

const STEPS: { t: string; body: ReactNode; hi: string[] }[] = [
  {
    t: 'Order commits',
    body: (
      <>
        The storefront or the traffic notebook inserts into <Code>ecommerce.orders</Code>. Postgres stamps{' '}
        <Code>created_at = NOW()</Code> on <b>Lakebase&apos;s clock</b>. The newest of these that the query can see
        becomes <Code>newest_order_ms</Code>.
      </>
    ),
    hi: ['pg', 'tNew'],
  },
  {
    t: 'Query starts',
    body: (
      <>
        The poller sends the <Code>live</Code> statement to the Real-Time warehouse. When the query starts, Spark fixes{' '}
        <Code>current_timestamp()</Code> on the <b>warehouse&apos;s clock</b>. That&apos;s <Code>snapshot_ms</Code>. The
        gap between the two is <b>snapshot lag</b>.
      </>
    ),
    hi: ['rt', 'tSnap', 'bLag'],
  },
  {
    t: 'Query runs',
    body: (
      <>
        RT reads the live Lakebase rows and the Delta history in one statement. This round trip is the &quot;Live query
        p50&quot; stat, typically a few hundred ms. Heavy write traffic makes it slower.
      </>
    ),
    hi: ['rt', 'bQ'],
  },
  {
    t: 'Push to browser',
    body: (
      <>
        The app server parses the result, waits 25 ms to batch it with other results, and sends an SSE frame stamped
        with <Code>sentAt</Code> on the <b>app server&apos;s clock</b>. All viewers share this one poller.
      </>
    ),
    hi: ['app', 'bPush'],
  },
  {
    t: 'On screen, ageing',
    body: (
      <>
        The browser recomputes <Code>(Date.now() + skewMs) − newest_order_ms</Code> every 100 ms. Data age keeps
        climbing until the next frame arrives. The whole bracket is <b>data age</b>.
      </>
    ),
    hi: ['br', 'tNow', 'bAge'],
  },
];

function PipelineStepper() {
  const [step, setStep] = useState(0);
  const H = new Set(STEPS[step].hi);
  const op = (k: string) => (H.has(k) ? 1 : 0.25);
  const X = { new: 170, snap: 300, res: 610, arr: 760, now: 930 };
  const lane = (y: number, label: string, color: string, k: string) => (
    <g opacity={op(k)}>
      <text x="0" y={y + 4} fontSize="13" fontWeight="600" fill={color}>
        {label}
      </text>
      <line x1="150" x2="990" y1={y} y2={y} stroke={color} strokeOpacity=".25" strokeWidth="2" />
    </g>
  );
  const brk = (x1: number, x2: number, y: number, label: string, color: string, k: string) => (
    <g opacity={op(k)}>
      <path d={`M${x1} ${y - 6} V${y} H${x2} V${y - 6}`} fill="none" stroke={color} strokeWidth="2.5" />
      <text x={(x1 + x2) / 2} y={y + 17} textAnchor="middle" fontSize="13" fontWeight="700" fill={color}>
        {label}
      </text>
    </g>
  );
  const tick = (x: number, y1: number, y2: number, label: string, color: string, k: string) => (
    <g opacity={op(k)}>
      <line x1={x} x2={x} y1={y1} y2={y2} stroke={color} strokeDasharray="4 3" strokeWidth="1.5" />
      <text x={x} y={y1 - 6} textAnchor="middle" fontSize="12" fontFamily="ui-monospace,Menlo,monospace" fill={color}>
        {label}
      </text>
    </g>
  );
  return (
    <Panel>
      <div className="flex flex-wrap gap-2">
        {STEPS.map((s, i) => (
          <Button key={s.t} size="sm" variant={i === step ? 'default' : 'outline'} onClick={() => setStep(i)}>
            {i + 1}. {s.t}
          </Button>
        ))}
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setStep((step + 1) % STEPS.length)}>
          Next →
        </Button>
      </div>
      <svg viewBox="0 0 1000 255" className="mt-3 w-full text-foreground" role="img" aria-label="Pipeline timeline">
        <defs>
          <marker id="ltap-ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M0 0 L10 5 L0 10 z" fill="var(--x-app)" />
          </marker>
        </defs>
        {lane(40, 'Lakebase', 'var(--lakebase-ink)', 'pg')}
        {lane(85, 'RT warehouse', 'var(--x-rt)', 'rt')}
        {lane(130, 'App server', 'var(--x-app)', 'app')}
        {lane(175, 'Browser', 'var(--foreground)', 'br')}
        <g opacity={op('pg')}>
          {[110, 135, 150, 170].map((x) => (
            <circle key={x} cx={x} cy="40" r="5" fill="var(--lakebase)" />
          ))}
        </g>
        <rect x={X.snap} y="76" width={X.res - X.snap} height="18" rx="4" fill="var(--x-rt)" opacity={op('rt')} />
        <path
          d={`M${X.res} 94 L${X.res} 130 L${X.arr} 130 L${X.arr} 168`}
          fill="none"
          stroke="var(--x-app)"
          strokeWidth="2"
          opacity={op('app')}
          markerEnd="url(#ltap-ah)"
        />
        <circle cx={X.arr} cy="175" r="6" fill="var(--x-app)" opacity={op('br')} />
        {tick(X.new, 20, 210, 'newest_order_ms', 'var(--lakebase-ink)', 'tNew')}
        {tick(X.snap, 66, 210, 'snapshot_ms', 'var(--x-rt)', 'tSnap')}
        {tick(X.now, 155, 210, 'now + skewMs', 'var(--foreground)', 'tNow')}
        {brk(X.new, X.snap, 205, 'snapshot lag', 'var(--lakebase-ink)', 'bLag')}
        {brk(X.snap, X.res, 115, 'query time', 'var(--x-rt)', 'bQ')}
        {brk(X.res, X.arr, 160, 'push', 'var(--x-app)', 'bPush')}
        {brk(X.new, X.now, 240, 'data age', 'var(--warn-ink)', 'bAge')}
      </svg>
      <p className="mt-2 min-h-[4.5rem] max-w-[90ch] text-[15px] leading-relaxed">
        <b>
          {step + 1}. {STEPS[step].t}.
        </b>{' '}
        {STEPS[step].body}
      </p>
    </Panel>
  );
}

// ─────────────────────────────── 3–5. simulator, sawtooth, decomposition ───────────────────────────────

const CONTROLS: {
  k: keyof SimParams;
  label: string;
  min: number;
  max: number;
  step: number;
  fmt: (v: number) => string;
  hint: string;
}[] = [
  {
    k: 'rate',
    label: 'Order rate',
    min: 1,
    max: 100,
    step: 1,
    fmt: (v) => `${v}/s`,
    hint: 'Writes into Lakebase. The demo default is 15/s.',
  },
  {
    k: 'interval',
    label: 'Poll interval',
    min: 250,
    max: 5000,
    step: 50,
    fmt: ago,
    hint: 'every_s of the live group. A slow query delays the next run.',
  },
  {
    k: 'query',
    label: 'RT query time',
    min: 80,
    max: 4000,
    step: 20,
    fmt: ago,
    hint: 'Median round trip, with ±15% jitter. It rises with write load on RT-on-Lakebase.',
  },
  {
    k: 'stale',
    label: 'Snapshot staleness',
    min: 0,
    max: 5000,
    step: 50,
    fmt: ago,
    hint: 'How far behind the data the query reads is. 0 = a truly live read (LTAP).',
  },
  {
    k: 'drift',
    label: 'Postgres clock offset',
    min: -300,
    max: 300,
    step: 10,
    fmt: (v) => `${v > 0 ? '+' : ''}${v} ms`,
    hint: 'Lakebase clock vs the warehouse/app clocks. A positive offset can make raw lag negative.',
  },
  {
    k: 'speed',
    label: 'Playback speed',
    min: 0.1,
    max: 1,
    step: 0.05,
    fmt: (v) => `${v.toFixed(2)}×`,
    hint: 'Slow it down to watch a single frame land.',
  },
];

type PresetName = 'healthy' | 'flash' | 'slowpoll' | 'stale' | 'drift';
const PRESETS: Record<PresetName, { label: string; p: Omit<SimParams, 'speed'>; note: ReactNode }> = {
  healthy: {
    label: 'Healthy demo (15/s)',
    p: { rate: 15, interval: 1000, query: 450, stale: 0, drift: 0 },
    note: (
      <>
        <b>The demo&apos;s normal state.</b> Lag stays in the tens of ms, so every commit is visible. Data age moves in
        a sawtooth between ~0.5 s and ~1.5 s, almost all of it from polling, not from Lakebase.
      </>
    ),
  },
  flash: {
    label: 'Flash sale: heavy writes',
    p: { rate: 80, interval: 1000, query: 1900, stale: 0, drift: 0 },
    note: (
      <>
        <b>Heavy writes slow down RT queries on Lakebase.</b> Lag is <i>still</i> near zero (the snapshot is current),
        but data age rises because each query takes longer and frames arrive less often. That&apos;s why the load
        generator defaults to 15/s.
      </>
    ),
  },
  slowpoll: {
    label: 'Slow poll',
    p: { rate: 15, interval: 4000, query: 450, stale: 0, drift: 0 },
    note: (
      <>
        <b>Polling less often.</b> The low points are unchanged, but the sawtooth is taller, because each frame sits on
        screen for 4 s. Lag is unaffected. Polling only changes data age.
      </>
    ),
  },
  stale: {
    label: 'Stale snapshot (what a sync job looks like)',
    p: { rate: 15, interval: 1000, query: 450, stale: 3000, drift: 0 },
    note: (
      <>
        <b>The query reads a copy that&apos;s 3 s behind</b>, like a CDC or sync pipeline would. Lag jumps to ~3 s and
        the red hollow dots show orders that were committed but not seen. This is the problem the lag number is there to
        catch.
      </>
    ),
  },
  drift: {
    label: 'Postgres clock 150 ms ahead',
    p: { rate: 15, interval: 1000, query: 450, stale: 0, drift: 150 },
    note: (
      <>
        <b>Postgres&apos;s clock runs 150 ms ahead</b>, so <Code>created_at</Code> values look like they&apos;re from
        the future. Raw lag goes negative and the header clamps it to 0 ms. Data age is also understated by 150 ms.
        Nothing is actually different, only the clocks.
      </>
    ),
  },
};

interface Readout {
  age: number | null;
  lag: number | null;
  query: number | null;
  fps: number;
  parts: { name: string; ms: number; color: string }[];
  follow: ReactNode;
}

function followText(sim: Sim): ReactNode {
  const f = sim.followed;
  if (!f) {
    return (
      <span className="text-muted-foreground">
        Tip: press <b>Place a storefront order</b> and slow playback to follow one order from commit to screen.
      </span>
    );
  }
  if (f.seenAt === undefined) {
    return (
      <>
        🛒 Your order committed <b>{ago(sim.t - f.c)}</b> ago. Waiting for a query whose snapshot includes it…
      </>
    );
  }
  if (sim.t < f.seenAt) return <>🛒 A query that includes your order is running…</>;
  const onScreen = f.arriveAt !== undefined && sim.t >= f.arriveAt;
  return (
    <>
      🛒 Your order reached the app server <b>{ago(f.seenAt - f.c)}</b> after checkout (this is{' '}
      <Code>seen_after_ms</Code> in <i>From the storefront app</i>)
      {onScreen && f.arriveAt !== undefined ? `, and was on screen ${ago(f.arriveAt - f.c)} after checkout.` : '…'}
    </>
  );
}

function readout(sim: Sim): Readout {
  const f = sim.current();
  const recent = sim.queries.filter((q) => q.arrive <= sim.t && q.arrive > sim.t - 10_000).length;
  if (!f || f.newestPg == null)
    return { age: null, lag: null, query: null, fps: recent / 10, parts: [], follow: followText(sim) };
  return {
    age: sim.t - f.newestPg,
    lag: f.start - f.newestPg,
    query: f.end - f.start,
    fps: recent / 10,
    parts: [
      { name: 'snapshot lag', ms: f.start - f.newestPg, color: 'var(--lakebase)' },
      { name: 'query time', ms: f.end - f.start, color: 'var(--x-rt)' },
      { name: 'push', ms: f.arrive - f.end, color: 'var(--x-app)' },
      { name: 'since frame landed', ms: sim.t - f.arrive, color: 'var(--warn)' },
    ],
    follow: followText(sim),
  };
}

function Dot({ style }: { style: CSSProperties }) {
  return <i className="mr-1.5 inline-block h-2.5 w-2.5 rounded-full align-[-1px]" style={style} />;
}

function Simulator() {
  const [params, setParams] = useState<SimParams>({ ...PRESETS.healthy.p, speed: 1 });
  const [preset, setPreset] = useState<PresetName | null>('healthy');
  const [paused, setPaused] = useState(false);
  const [ro, setRo] = useState<Readout | null>(null);
  const simRef = useRef<Sim | null>(null);
  const pausedRef = useRef(false);
  const tlRef = useRef<SVGSVGElement>(null);
  const sawRef = useRef<SVGSVGElement>(null);

  // The animation loop lives outside React: it writes SVG strings straight into the two <svg>s each frame and
  // only pushes the small readout into state ~10×/s (the real header ticks every 100 ms too).
  useEffect(() => {
    const sim = new Sim({ ...PRESETS.healthy.p, speed: 1 });
    sim.advance(9000); // pre-roll so the timeline starts populated
    simRef.current = sim;
    let raf = 0;
    let last = performance.now();
    let lastRo = 0;
    const tick = (now: number) => {
      const dt = Math.min(100, now - last);
      last = now;
      if (!pausedRef.current) sim.advance(dt * sim.p.speed);
      if (tlRef.current) tlRef.current.innerHTML = timelineSvg(sim);
      if (sawRef.current) sawRef.current.innerHTML = sawSvg(sim);
      if (now - lastRo > 90) {
        lastRo = now;
        setRo(readout(sim));
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  const set = (k: keyof SimParams, v: number) => {
    setParams((p) => {
      const next = { ...p, [k]: v };
      if (simRef.current) simRef.current.p = next;
      return next;
    });
    if (k !== 'speed') setPreset(null);
  };
  const apply = (name: PresetName) => {
    setParams((p) => {
      const next = { ...PRESETS[name].p, speed: p.speed };
      if (simRef.current) simRef.current.p = next;
      return next;
    });
    setPreset(name);
  };
  const togglePause = () => {
    pausedRef.current = !pausedRef.current;
    setPaused(pausedRef.current);
  };

  const total = ro?.parts.reduce((a, p) => a + Math.max(0, p.ms), 0) || 1;

  return (
    <>
      <Section
        n={3}
        title="Live simulator"
        intro={
          <>
            Orders (dots) commit into Lakebase at random. The poller runs the <Code>live</Code> group back to back on
            the Real-Time warehouse, at most once per poll interval. Each result is pushed to the browser over SSE. The
            brackets show the two measurements for the frame that&apos;s on screen right now.
          </>
        }
      >
        <Panel>
          <div className="flex flex-wrap items-end gap-x-7 gap-y-3 border-b pb-4">
            <div>
              <div className="text-xs text-muted-foreground">Data age</div>
              <div
                className="text-4xl leading-tight font-bold tabular-nums"
                style={{ color: ro?.age == null ? undefined : ageTone(ro.age) }}
              >
                {ro?.age == null ? '–' : ago(ro.age)}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Snapshot lag</div>
              <div className="text-lg font-semibold tabular-nums">
                {ro?.lag == null ? '–' : ago(Math.max(0, ro.lag))}
              </div>
              <div className="h-4 text-xs text-muted-foreground tabular-nums">
                {ro?.lag != null && ro.lag < 0 ? `raw ${Math.round(ro.lag)} ms, clamped` : ''}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Live query (this frame)</div>
              <div className="text-lg font-semibold tabular-nums">{ro?.query == null ? '–' : ago(ro.query)}</div>
              <div className="h-4" />
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Frames / s</div>
              <div className="text-lg font-semibold tabular-nums">{ro ? ro.fps.toFixed(1) : '–'}</div>
              <div className="h-4" />
            </div>
            <div className="ml-auto flex gap-2 self-center">
              <Button size="sm" variant="outline" onClick={togglePause}>
                {paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />} {paused ? 'Resume' : 'Pause'}
              </Button>
              <Button
                size="sm"
                onClick={() => simRef.current?.placeOrder()}
                title="Inject one order and follow it to the screen"
              >
                <ShoppingCart className="h-4 w-4" /> Place a storefront order
              </Button>
            </div>
          </div>

          <svg
            ref={tlRef}
            viewBox="0 0 1000 300"
            className="mt-3 w-full text-foreground"
            role="img"
            aria-label="Scrolling timeline"
          />
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>
              <Dot style={{ background: 'var(--lakebase)' }} />
              order on screen (in the current frame)
            </span>
            <span>
              <Dot style={{ border: '2px solid var(--live)' }} />
              committed before the snapshot but <b>not</b> seen (stale)
            </span>
            <span>
              <Dot style={{ border: '2px solid var(--ly)' }} />
              committed after the snapshot (next frame)
            </span>
            <span>
              <Dot style={{ background: 'var(--x-rt)' }} />
              RT query (▲ = snapshot_ms)
            </span>
            <span>
              <Dot style={{ background: 'var(--x-app)' }} />
              SSE frame lands
            </span>
          </div>
          <div className="mt-3 min-h-6 text-sm">{ro?.follow}</div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="mr-1 text-sm font-semibold">Scenarios:</span>
            {(Object.keys(PRESETS) as PresetName[]).map((k) => (
              <Button key={k} size="sm" variant={preset === k ? 'default' : 'outline'} onClick={() => apply(k)}>
                {PRESETS[k].label}
              </Button>
            ))}
          </div>
          <div className="mt-3 min-h-[3.25rem] rounded-r-lg border-l-4 border-[var(--x-rt)] bg-muted/60 px-4 py-2.5 text-sm leading-relaxed">
            {preset ? PRESETS[preset].note : <span className="text-muted-foreground">Custom settings.</span>}
          </div>

          <div className="mt-4 grid grid-cols-1 gap-x-6 gap-y-3 md:grid-cols-3">
            {CONTROLS.map((c) => (
              <div key={c.k}>
                <label htmlFor={`ltap-${c.k}`} className="flex justify-between text-sm font-semibold">
                  {c.label} <span className="font-mono font-normal text-muted-foreground">{c.fmt(params[c.k])}</span>
                </label>
                <input
                  id={`ltap-${c.k}`}
                  type="range"
                  min={c.min}
                  max={c.max}
                  step={c.step}
                  value={params[c.k]}
                  onChange={(e) => set(c.k, Number(e.target.value))}
                  className="w-full accent-[var(--live)]"
                />
                <div className="text-xs leading-snug text-muted-foreground">{c.hint}</div>
              </div>
            ))}
          </div>
        </Panel>
      </Section>

      <Section
        n={4}
        title="Why data age is a sawtooth"
        intro={
          <>
            The browser recalculates data age every 100 ms, but <Code>newest_order_ms</Code> only moves when a new frame
            arrives. Between frames, data age climbs at one second per second. When a frame arrives, it drops back to
            the floor: <b className="text-foreground">snapshot lag + query time + push</b>. The low points show how
            fresh the pipeline is. The high points are the low points plus the gap between frames.
          </>
        }
      >
        <Panel>
          <svg
            ref={sawRef}
            viewBox="0 0 1000 260"
            className="w-full text-foreground"
            role="img"
            aria-label="Data age over time"
          />
          <div className="mt-1 flex flex-wrap gap-x-4 text-xs text-muted-foreground">
            <span>
              <Dot style={{ background: 'var(--warn)' }} />
              data age (what the header shows)
            </span>
            <span>
              <Dot style={{ background: 'var(--lakebase)' }} />
              snapshot lag
            </span>
            <span>
              <Dot style={{ background: 'var(--ly)' }} />
              colour thresholds 2.5 s / 6 s
            </span>
          </div>
        </Panel>
      </Section>

      <Section
        n={5}
        title="What data age is made of"
        intro={
          <>
            If all the clocks agree, data age breaks down exactly into four parts. Only the first is about Lakebase and
            RT freshness. The rest come from how this app polls and pushes. This bar tracks the simulator live.
          </>
        }
      >
        <Panel>
          <Formula>
            <Cmt>{'// Header.tsx'}</Cmt>&nbsp; age = (Date.now() + skewMs) − newestOrderMs
            <br />
            &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;= <span className="text-[#7fe0cf]">snapshot lag</span> +{' '}
            <span className="text-[#a9b8ff]">query time</span> + <span className="text-[#d4bdfb]">push</span> +{' '}
            <span className="text-[#ffd08a]">time since frame landed</span>
          </Formula>
          <div className="my-2 flex h-9 overflow-hidden rounded-md bg-muted">
            {ro?.parts.map((p) => (
              <div
                key={p.name}
                className="flex items-center justify-center overflow-hidden text-xs font-semibold whitespace-nowrap text-white"
                style={{ flex: `0 0 ${(Math.max(0, p.ms) / total) * 100}%`, background: p.color }}
              >
                {p.ms / total > 0.12 ? ago(p.ms) : ''}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2 text-[13px] md:grid-cols-4">
            {ro?.parts.map((p) => (
              <div key={p.name}>
                <i
                  className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm align-[-1px]"
                  style={{ background: p.color }}
                />
                {p.name}: <b className="tabular-nums">{p.ms < 0 ? `${Math.round(p.ms)} ms` : ago(p.ms)}</b>
              </div>
            ))}
            {ro?.age != null && (
              <div className="col-span-full text-muted-foreground">
                Sum = <b className="text-foreground">{ago(ro.age)}</b> = the data age in the header.
                {params.drift ? ' (The Postgres clock offset shows up inside the lag term.)' : ''}
              </div>
            )}
          </div>
        </Panel>
      </Section>
    </>
  );
}

// ─────────────────────────────── page ───────────────────────────────

const CAVEATS: [ReactNode, ReactNode][] = [
  [
    'Three different clocks',
    <>
      Lag compares the <span className="text-lakebase-ink">Postgres</span> clock with the{' '}
      <span className="text-[var(--x-rt)]">warehouse</span> clock. Age compares Postgres with the{' '}
      <span className="text-[var(--x-app)]">app server</span>. Drift between hosts goes straight into both numbers. If
      the Postgres clock runs ahead, the raw lag goes negative, which is why it&apos;s clamped to 0. Try the &quot;clock
      ahead&quot; scenario.
    </>,
  ],
  [
    <>
      <Code>NOW()</Code> = transaction start
    </>,
    <>
      Postgres <Code>NOW()</Code> records when the transaction started, not when it committed. Checkout transactions are
      short, so this adds only a few ms to both numbers.
    </>,
  ],
  [
    'Lag has a natural floor',
    <>
      Even with a perfect snapshot, the newest order is usually a little older than the snapshot, because orders arrive
      in bursts. At 15 orders/s the average gap is ~67 ms, so a healthy lag sits in the tens of ms. At very low order
      rates, lag grows even though nothing is stale.
    </>,
  ],
  [
    'The server log line is lag',
    <>
      <Code>poller.ts</Code> logs <Code>snapshotMs − newestOrderMs</Code> as &quot;data age at snapshot&quot;.
      That&apos;s snapshot lag, not the header&apos;s data age.
    </>,
  ],
  [
    '“From the storefront app” is a third metric',
    <>
      <Code>seen_after_ms</Code> = when the poller first got the order back from RT − the order&apos;s{' '}
      <Code>created_at</Code>. It&apos;s tracked per order, and orders that existed before the poller started get no
      number. Use <i>Place a storefront order</i> in the simulator to see it.
    </>,
  ],
];

export function Explainer({ live }: { live: LiveState }) {
  return (
    <div className="ltap-explain mx-auto max-w-[1180px] pb-16">
      <div className="text-xs font-semibold tracking-widest text-live-ink uppercase">Freshness meter</div>
      <h1 className="mt-1 text-3xl font-semibold tracking-tight">Data age and snapshot lag, explained</h1>
      <p className="mt-2 max-w-[72ch] text-base leading-relaxed text-muted-foreground">
        The header shows two freshness numbers. They answer different questions. This page shows what each one measures,
        how the app works them out, and why they move the way they do. The simulator below runs the same arithmetic as
        the real header, so you can change the settings and watch what happens.
      </p>
      <RealNow live={live} />

      <div className="mt-12" />
      <Section n={1} title="The two questions">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Panel>
            <span className="rounded-full bg-lakebase/15 px-2 py-0.5 text-xs font-semibold text-lakebase-ink">
              Snapshot lag
            </span>
            <div className="mt-2 text-lg font-semibold">
              “When the query ran, could it see everything committed so far?”
            </div>
            <p className="mt-1 text-[15px] leading-relaxed">
              This tests the core LTAP claim: an analytical query on the Real-Time warehouse reads <em>live</em>{' '}
              Lakebase rows, not a copy that&apos;s minutes old. If it&apos;s near zero, the snapshot was current.
            </p>
            <p className="mt-2 text-xs text-muted-foreground">
              It doesn&apos;t depend on poll cadence, query speed or the network. It only checks whether the snapshot
              was current.
            </p>
          </Panel>
          <Panel>
            <span className="rounded-full bg-warn/20 px-2 py-0.5 text-xs font-semibold text-warn-ink">Data age</span>
            <div className="mt-2 text-lg font-semibold">
              “How old is the newest thing I&apos;m looking at, right now?”
            </div>
            <p className="mt-1 text-[15px] leading-relaxed">
              This is what a viewer actually experiences. It covers the whole path from Postgres commit, through the
              query and the push, to the screen, plus however long the current frame has been sitting there.
            </p>
            <p className="mt-2 text-xs text-muted-foreground">
              The big number in the header. Colour: under 2.5 s is fresh, under 6 s is amber, anything above is red.
            </p>
          </Panel>
        </div>
      </Section>

      <Section
        n={2}
        title="Three timestamps, three clocks"
        intro="Both numbers are differences between three timestamps. Step through to see where each one is taken."
      >
        <PipelineStepper />
      </Section>

      <Simulator />

      <Section n={6} title="Exactly how the app computes them">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Panel>
            <h3 className="text-base font-semibold">
              In the RT query (<Code>server/queries/pulse.sql</Code>)
            </h3>
            <Formula>
              max(created_at) <Cmt>→</Cmt> newest_order_ms
              <br />
              current_timestamp() <Cmt>→</Cmt> snapshot_ms
            </Formula>
            <p className="text-[15px] leading-relaxed">
              Both come from the <em>same statement</em>, so they describe the same snapshot. <Code>created_at</Code> is
              set by Postgres <Code>DEFAULT NOW()</Code>. Spark fixes <Code>current_timestamp()</Code> once, when the
              query starts.
            </p>
            <p className="mt-2 text-xs text-muted-foreground">
              The <Code>pulse</Code> tile runs in the <Code>live</Code> group (<Code>groups.json</Code>,{' '}
              <Code>every_s: 1</Code>
              ), UNION ALL&apos;d with live_series, feed and storefront_orders.
            </p>
          </Panel>
          <Panel>
            <h3 className="text-base font-semibold">
              In the browser (<Code>client/src/components/Header.tsx</Code>)
            </h3>
            <Formula>
              lag = snapshotMs − newestOrderMs <Cmt>{'// shown as max(0, lag)'}</Cmt>
              <br />
              age = (now + skewMs) − newestOrderMs <Cmt>{'// every 100 ms'}</Cmt>
            </Formula>
            <p className="text-[15px] leading-relaxed">
              <Code>skewMs</Code> converts browser time to app-server time. It&apos;s the median of the last 20 values
              of <Code>frame.sentAt − browser receive time</Code> (<Code>lib/live.ts</Code>).
            </p>
            <p className="mt-2 text-xs text-muted-foreground">
              The poller passes the two timestamps through unchanged in <Code>frame.freshness</Code> (
              <Code>server/live/poller.ts</Code>).
            </p>
          </Panel>
        </div>
      </Section>

      <Section n={7} title="Things to keep in mind">
        <div className="overflow-hidden rounded-xl border bg-card">
          <table className="w-full text-[14px]">
            <thead>
              <tr className="border-b text-left text-xs tracking-wide text-muted-foreground uppercase">
                <th className="w-[28%] px-4 py-2.5 font-semibold">Caveat</th>
                <th className="px-4 py-2.5 font-semibold">Why it matters</th>
              </tr>
            </thead>
            <tbody>
              {CAVEATS.map(([k, v], i) => (
                // eslint-disable-next-line react/no-array-index-key -- static list
                <tr key={i} className="border-b align-top last:border-0">
                  <td className="px-4 py-3 font-semibold">{k}</td>
                  <td className="px-4 py-3 leading-relaxed">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}
