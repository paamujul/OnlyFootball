/* eslint-disable react-refresh/only-export-components -- shared helpers live beside the components that use them */
import type { CalibrationBucket } from '../api'
import { useParlay, legId } from '../parlay'
import type { Leg, Market } from '../parlay'

export const YARDS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
export const CATCHES = [2, 3, 4, 5, 6, 7, 8]
export const RUSH_YARDS = YARDS
export const CARRIES = [5, 10, 15, 20, 25]

export type RowMode = 'yards' | 'catches' | 'rush_yards' | 'carries'
// which probability map and thresholds each mode shows
export const MODE_COLS: Record<RowMode, number[]> = {
  yards: YARDS, catches: CATCHES, rush_yards: RUSH_YARDS, carries: CARRIES,
}
const MODE_PROBS = {
  yards: 'yard_probs', catches: 'catch_probs', rush_yards: 'yard_probs', carries: 'carry_probs',
} as const

// the fields every table row needs, whichever report it came from
export interface RowPlayer {
  player_id: string
  name: string
  team: string
  opponent: string
  edge_bin: 'tough' | 'neutral' | 'soft'
  slot?: number
  yard_probs: Record<string, number>
  catch_probs?: Record<string, number>
  carry_probs?: Record<string, number>
}

// a model probability is never certain: cap the display at >99% / <1%
export const pct = (p: number | null | undefined, d = 0) => {
  if (p == null) return '–'
  const v = p * 100
  if (v > 99) return '>99%'
  if (v < 1) return '<1%'
  return `${v.toFixed(d)}%`
}
const rawPct = (p: number) => `${Math.round(p * 100)}%`

const MODE_MARKET: Record<RowMode, Market> = {
  yards: 'rec_yds', catches: 'receptions', rush_yards: 'rush_yds', carries: 'rush_att',
}
const MARKET_LABEL: Record<Market, string> = {
  rec_yds: 'receiving yards', receptions: 'catches', rush_yds: 'rushing yards', rush_att: 'carries',
}

// a selectable tile; the td keeps the tint, the button fills it and carries the toggle
export function Cell({ p, leg }: { p: number | undefined; leg?: Leg }) {
  const { toggleLeg, isSelected } = useParlay()
  // tint is decoration only; the percent text carries the value
  const tint = p == null ? 'transparent' : `color-mix(in oklab, var(--series-1) ${Math.round(p * 38)}%, transparent)`
  if (!leg || p == null) return <td className="dm-p" style={{ background: tint }}>{pct(p)}</td>
  const on = isSelected(leg.id)
  return (
    <td className="dm-p" style={{ background: tint }}>
      <button
        type="button"
        className={`dm-tile${on ? ' on' : ''}`}
        aria-pressed={on}
        aria-label={`Select ${leg.name} ${leg.threshold}+ ${MARKET_LABEL[leg.market]}, model ${pct(p)}`}
        onClick={() => toggleLeg(leg)}
      >
        <span className="dm-tile-check" aria-hidden="true">{on ? '✓' : ''}</span>
        {pct(p)}
      </button>
    </td>
  )
}

export function Row({ r, mode, gameId, week }: { r: RowPlayer; mode: RowMode; gameId?: string; week?: number }) {
  const probs = r[MODE_PROBS[mode]] ?? {}
  const market = MODE_MARKET[mode]
  const legFor = (t: number, p: number | undefined): Leg | undefined =>
    gameId == null || week == null || p == null ? undefined : {
      id: legId(gameId, r.player_id, market, t), market, threshold: t, player_id: r.player_id,
      name: r.name, team: r.team, opponent: r.opponent, game_id: gameId, week, model_p: p,
    }
  return (
    <tr data-game={gameId} data-player={r.player_id}>
      <th scope="row" style={{ textAlign: 'left', fontWeight: 600 }}>
        {r.slot != null && <span className="dm-sub" style={{ marginRight: 6 }}>#{r.slot}</span>}
        {r.name}
        <div className="dm-sub">{r.team} vs {r.opponent}</div>
      </th>
      <td><span className={`dm-tag ${r.edge_bin}`}>{r.edge_bin}</span></td>
      {MODE_COLS[mode].map((t) => <Cell key={t} p={probs[String(t)]} leg={legFor(t, probs[String(t)])} />)}
    </tr>
  )
}

export function Calibration({ title, rows }: { title: string; rows: CalibrationBucket[] }) {
  return (
    <details>
      <summary>{title}</summary>
      <div className="dm-scroll">
        <table className="data">
          <thead>
            <tr><th scope="col">Bucket</th><th scope="col">Predicted</th><th scope="col">Actual</th><th scope="col">n</th></tr>
          </thead>
          <tbody>
            {rows.map((b, i) => (
              <tr key={i}>
                <th scope="row" style={{ textAlign: 'left', fontWeight: 400 }}>{rawPct(b.low)} to {rawPct(b.high)}</th>
                <td className="dm-p">{pct(b.predicted, 1)}</td>
                <td className="dm-p">{pct(b.actual, 1)}</td>
                <td className="dm-p">{b.n}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

const TIMEOUT_TEXT = 'The model is still computing. Try again in a moment.'
const FAIL_TEXT = "Couldn't load the model results."
export function friendlyError(e: unknown): string {
  const name = e instanceof Error ? e.name : ''
  const msg = e instanceof Error ? e.message : String(e)
  return name === 'AbortError' || name === 'TimeoutError' || /abort|timed? ?out/i.test(msg) ? TIMEOUT_TEXT : FAIL_TEXT
}
