import { useMemo } from 'react';
import {
  Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import type { EdgeTrend, EdgeTrendGame } from '../api';

// Theme tokens (index.css): dark lines on light, lifted hues on dark.
const PASS_COLORS: Record<string, string> = {
  'left-short': 'var(--trend-1)',
  'middle-short': 'var(--trend-2)',
  'right-short': 'var(--trend-3)',
  'left-deep': 'var(--trend-4)',
  'middle-deep': 'var(--trend-5)',
  'right-deep': 'var(--trend-6)',
};

const RUN_COLORS: Record<string, string> = {
  'left end': 'var(--trend-1)',
  'left tackle': 'var(--trend-2)',
  'left guard': 'var(--trend-3)',
  'middle': 'var(--trend-4)',
  'right guard': 'var(--trend-5)',
  'right tackle': 'var(--trend-6)',
  'right end': 'var(--trend-7)',
};

// Matches the "strong" tiers in calculate_favorability
const STRONG_EDGE = 0.35;

interface Props {
  trend: EdgeTrend;
  kind: 'pass' | 'run';
  highlightKey: string | null;
  onHighlightKey: (key: string | null) => void;
  offenseAbbr: string;
  defenseAbbr: string;
}

function fmtEdge(v: number | null | undefined): string {
  if (v == null) return '—';
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}`;
}

function describeGame(g: EdgeTrendGame | null, abbr: string): string {
  if (!g) return `${abbr} (no further games)`;
  return `${abbr} wk ${g.week} ${g.is_home ? 'vs' : 'at'} ${g.opponent}`;
}

export function EdgeTrendChart({
  trend, kind, highlightKey, onHighlightKey, offenseAbbr, defenseAbbr,
}: Props) {
  const series = kind === 'pass' ? trend.passing : trend.rushing;
  const colors = kind === 'pass' ? PASS_COLORS : RUN_COLORS;
  const colorOf = (key: string) => colors[key] ?? 'var(--muted)';

  const rows = useMemo(
    () => trend.steps.map((step, i) => {
      const row: Record<string, number | string | null> = { name: `G${step.index}`, step: i };
      for (const s of series) row[s.key] = s.scores[i] ?? null;
      return row;
    }),
    [trend.steps, series],
  );

  if (trend.steps.length < 2) {
    return (
      <div role="status" style={{ maxWidth: 600, margin: '0 auto 12px', fontSize: 12.5, color: 'var(--muted)' }}>
        Need at least 2 games to show a trend.
      </div>
    );
  }

  const dimmed = (key: string) => highlightKey != null && highlightKey !== key;

  return (
    <div style={{ maxWidth: 600, margin: '0 auto 12px' }}>
      <div style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--ink-2)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 4 }}>
        Edge by game ({kind === 'pass' ? 'passing zones' : 'run gaps'})
      </div>
      <div
        style={{ width: '100%', height: 180 }}
        role="img"
        aria-label={`Running ${kind === 'pass' ? 'passing zone' : 'run gap'} edge over ${trend.steps.length} games, from defense-favored (-1) to offense-favored (+1)`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: -18 }} onMouseLeave={() => onHighlightKey(null)}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="name" tick={{ fill: 'var(--muted)', fontSize: 11 }} stroke="var(--baseline)" tickLine={false} />
            <YAxis
              domain={[-1, 1]}
              ticks={[-1, -0.5, 0, 0.5, 1]}
              tick={{ fill: 'var(--muted)', fontSize: 11 }}
              stroke="var(--baseline)"
              tickLine={false}
              tickFormatter={(v: number) => (v > 0 ? `+${v}` : `${v}`)}
            />
            <ReferenceLine y={STRONG_EDGE} stroke="var(--grid)" strokeDasharray="3 3" />
            <ReferenceLine y={-STRONG_EDGE} stroke="var(--grid)" strokeDasharray="3 3" />
            <ReferenceLine y={0} stroke="var(--baseline)" />
            <Tooltip
              cursor={{ stroke: 'var(--baseline)' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const idx = Number(payload[0].payload.step);
                const step = trend.steps[idx];
                const ranked = [...series].sort(
                  (a, b) => (b.scores[idx] ?? -Infinity) - (a.scores[idx] ?? -Infinity),
                );
                return (
                  <div className="viz-tooltip">
                    <div className="t">Through game {step.index}</div>
                    <div style={{ color: 'var(--muted)', fontSize: 11.5, marginBottom: 4 }}>
                      <div>{describeGame(step.offense_game, offenseAbbr)}</div>
                      <div>{describeGame(step.defense_game, defenseAbbr)}</div>
                    </div>
                    {ranked.map((s) => (
                      <div
                        key={s.key}
                        style={{ display: 'flex', alignItems: 'center', gap: 6, opacity: dimmed(s.key) ? 0.4 : 1 }}
                      >
                        <span style={{ width: 8, height: 8, borderRadius: 2, background: colorOf(s.key) }} />
                        <span style={{ color: 'var(--ink-2)' }}>{s.label}</span>
                        <span style={{ fontWeight: 700, marginLeft: 'auto', paddingLeft: 10 }}>
                          {fmtEdge(s.scores[idx])}
                        </span>
                      </div>
                    ))}
                  </div>
                );
              }}
            />
            {series.map((s) => {
              const active = highlightKey === s.key;
              return (
                <Area
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={colorOf(s.key)}
                  strokeWidth={2}
                  strokeOpacity={dimmed(s.key) ? 0.25 : 1}
                  fill={colorOf(s.key)}
                  fillOpacity={active ? 0.18 : dimmed(s.key) ? 0.02 : 0.07}
                  connectNulls={false}
                  dot={false}
                  activeDot={{ r: 3 }}
                  isAnimationActive={false}
                />
              );
            })}
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
        {series.map((s) => (
          <button
            key={s.key}
            type="button"
            onMouseEnter={() => onHighlightKey(s.key)}
            onMouseLeave={() => onHighlightKey(null)}
            onFocus={() => onHighlightKey(s.key)}
            onBlur={() => onHighlightKey(null)}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 5, padding: '2px 8px',
              fontSize: 11.5, fontWeight: highlightKey === s.key ? 700 : 500,
              color: 'var(--ink-2)', background: 'var(--surface)',
              border: `1px solid ${highlightKey === s.key ? colorOf(s.key) : 'var(--grid)'}`,
              borderRadius: 999, cursor: 'default',
              opacity: dimmed(s.key) ? 0.5 : 1,
            }}
          >
            <span style={{ width: 8, height: 8, borderRadius: 2, background: colorOf(s.key) }} />
            {s.label}
          </button>
        ))}
      </div>
    </div>
  );
}
