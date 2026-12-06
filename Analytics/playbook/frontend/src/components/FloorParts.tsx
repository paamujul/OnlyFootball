/* eslint-disable react-refresh/only-export-components -- shared helpers live beside the components that use them */
import type { CalibrationBucket } from '../api'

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

export function Cell({ p }: { p: number | undefined }) {
  // tint is decoration only; the percent text carries the value
  const tint = p == null ? 'transparent' : `color-mix(in oklab, var(--series-1) ${Math.round(p * 38)}%, transparent)`
  return <td className="dm-p" style={{ background: tint }}>{pct(p)}</td>
}

// gameId rides along so a cell can name its player and game (tiles become selectable later)
export function Row({ r, mode, gameId }: { r: RowPlayer; mode: RowMode; gameId?: string }) {
  const probs = r[MODE_PROBS[mode]] ?? {}
  return (
    <tr data-game={gameId} data-player={r.player_id}>
      <th scope="row" style={{ textAlign: 'left', fontWeight: 600 }}>
        {r.slot != null && <span className="dm-sub" style={{ marginRight: 6 }}>#{r.slot}</span>}
        {r.name}
        <div className="dm-sub">{r.team} vs {r.opponent}</div>
      </th>
      <td><span className={`dm-tag ${r.edge_bin}`}>{r.edge_bin}</span></td>
      {MODE_COLS[mode].map((t) => <Cell key={t} p={probs[String(t)]} />)}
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
