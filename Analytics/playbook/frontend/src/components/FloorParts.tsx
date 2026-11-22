/* eslint-disable react-refresh/only-export-components -- shared helpers live beside the components that use them */
import type { ReceivingFloorReceiver, CalibrationBucket } from '../api'

export const YARDS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
export const CATCHES = [2, 3, 4, 5, 6, 7, 8]

// a model probability is never certain: cap the display at >99% / <1%
export const pct = (p: number | null | undefined, d = 0) => {
  if (p == null) return '–'
  const v = p * 100
  if (v > 99) return '>99%'
  if (v < 1) return '<1%'
  return `${v.toFixed(d)}%`
}
// truncate (never round up) to one decimal, so 0.8996 cannot read "90.0%" next to "fell short of 90%"
export const pctFloor = (p: number) => {
  const v = Math.floor(p * 1000) / 10
  return v > 99 ? '>99%' : v < 1 ? '<1%' : `${v.toFixed(1)}%`
}
const rawPct = (p: number) => `${Math.round(p * 100)}%`

export function Cell({ p }: { p: number | undefined }) {
  // tint is decoration only; the percent text carries the value
  const tint = p == null ? 'transparent' : `color-mix(in oklab, var(--series-1) ${Math.round(p * 38)}%, transparent)`
  return <td className="dm-p" style={{ background: tint }}>{pct(p)}</td>
}

export function Row({ r, mode }: { r: ReceivingFloorReceiver; mode: 'yards' | 'catches' }) {
  return (
    <tr>
      <th scope="row" style={{ textAlign: 'left', fontWeight: 600 }}>
        {r.slot != null && <span className="dm-sub" style={{ marginRight: 6 }}>#{r.slot}</span>}
        {r.name}
        <div className="dm-sub">{r.team} vs {r.opponent}</div>
      </th>
      <td><span className={`dm-tag ${r.edge_bin}`}>{r.edge_bin}</span></td>
      {mode === 'yards' ? (
        <>
          <td className="dm-p">{r.floor == null ? 'none' : `${r.floor}+`}</td>
          {YARDS.map((y) => <Cell key={y} p={r.yard_probs[String(y)]} />)}
        </>
      ) : (
        CATCHES.map((c) => <Cell key={c} p={r.catch_probs[String(c)]} />)
      )}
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
