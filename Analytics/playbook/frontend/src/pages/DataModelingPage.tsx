import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorBacktest, ReceivingFloorReport, ReceivingFloorReceiver, CalibrationBucket } from '../api'
import { useSeason } from '../state'

const YARDS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
const CATCHES = [2, 3, 4, 5, 6, 7, 8]

// a model probability is never certain: cap the display at >99% / <1%
const pct = (p: number | null | undefined, d = 0) => {
  if (p == null) return '–'
  const v = p * 100
  if (v > 99) return '>99%'
  if (v < 1) return '<1%'
  return `${v.toFixed(d)}%`
}
// truncate (never round up) to one decimal, so 0.8996 cannot read "90.0%" next to "fell short of 90%"
const pctFloor = (p: number) => {
  const v = Math.floor(p * 1000) / 10
  return v > 99 ? '>99%' : v < 1 ? '<1%' : `${v.toFixed(1)}%`
}
const rawPct = (p: number) => `${Math.round(p * 100)}%`

function Cell({ p }: { p: number | undefined }) {
  // tint is decoration only; the percent text carries the value
  const tint = p == null ? 'transparent' : `color-mix(in oklab, var(--series-1) ${Math.round(p * 38)}%, transparent)`
  return <td className="dm-p" style={{ background: tint }}>{pct(p)}</td>
}

function Row({ r, mode }: { r: ReceivingFloorReceiver; mode: 'yards' | 'catches' }) {
  return (
    <tr>
      <th scope="row" style={{ textAlign: 'left', fontWeight: 600 }}>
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

function Calibration({ title, rows }: { title: string; rows: CalibrationBucket[] }) {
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
function friendlyError(e: unknown): string {
  const name = e instanceof Error ? e.name : ''
  const msg = e instanceof Error ? e.message : String(e)
  return name === 'AbortError' || name === 'TimeoutError' || /abort|timed? ?out/i.test(msg) ? TIMEOUT_TEXT : FAIL_TEXT
}

type ReportRes = { key: string; report: ReceivingFloorReport } | { key: string; error: string }
type BacktestRes = { key: string; backtest: ReceivingFloorBacktest } | { key: string; error: string }

export default function DataModelingPage() {
  const { season, phase } = useSeason()
  const [mode, setMode] = useState<'yards' | 'catches'>('yards')
  const [reportRes, setReportRes] = useState<ReportRes | null>(null)
  const [btRes, setBtRes] = useState<BacktestRes | null>(null)
  const key = `${season}|${phase}`

  useEffect(() => {
    let alive = true
    api.receivingFloor(season, phase)
      .then((report) => { if (alive) setReportRes({ key, report }) })
      .catch((e) => { if (alive) setReportRes({ key, error: friendlyError(e) }) })
    api.receivingFloorBacktest(season)
      .then((backtest) => { if (alive) setBtRes({ key, backtest }) })
      .catch((e) => { if (alive) setBtRes({ key, error: friendlyError(e) }) })
    return () => { alive = false }
  }, [season, phase, key])

  const loading = !reportRes || reportRes.key !== key
  const bt = btRes && btRes.key === key ? btRes : null
  const cols = mode === 'yards' ? YARDS : CATCHES

  let body = null
  if (loading) {
    body = <div className="loading">Loading...</div>
  } else if ('error' in reportRes) {
    body = <div className="error-box">{reportRes.error}</div>
  } else {
    const { report } = reportRes
    const btWindows = bt && 'backtest' in bt ? bt.backtest.windows : null
    const outOfScope = phase !== 'reg'
      || (report.games.length === 0 && report.verified_season == null && btWindows != null && btWindows.length === 0)
    const sea = report.verified_season
    const rate = report.verified_hit_rate
    const n = report.verified_floor_games
    let status: string
    if (outOfScope) {
      status = 'The model covers regular-season weeks only.'
    } else if (report.safe && sea != null && rate != null && n != null) {
      status = `Method checked on ${sea} games it had never seen: ${n} receiver-games got a floor and ${pct(rate, 1)} of those floors held. Today's numbers use the same method refit on all seasons through this week.`
    } else if (report.safe) {
      status = 'Safe (details unavailable).'
    } else if (sea != null && rate != null && n != null) {
      const why: string[] = []
      if (rate < 0.9) why.push('the hit rate fell short of 90%')
      if (n < 30) why.push(`only ${n} games`)
      if (btWindows && btWindows.length > 0 && !btWindows[btWindows.length - 1].tuned) why.push('the cutoff could not be tuned in that test')
      if (report.cutoff_source !== 'tuned') why.push("today's cutoff is untuned")
      status = `Not verified: in ${sea}, floors held ${pctFloor(rate)} of the time over ${n} games. A floor counts as verified only if it held at least 90% of the time over at least 30 games, with a cutoff tuned on the season before.${why.length ? ` Here ${why.join(' and ')}.` : ''}${bt && 'error' in bt ? ' The detailed backtest could not be loaded.' : ''}`
    } else if (bt && 'error' in bt) {
      status = 'Not verified: the backtest could not be loaded.'
    } else {
      status = 'Not verified: no backtest available yet.'
    }
    body = (
      <>
        <p className="verdict">
          {status}
          {!outOfScope && report.games.length > 0 && (
            <> Floors use a {report.cutoff_used} cutoff ({report.cutoff_source === 'tuned' ? 'tuned on last season' : 'default, untuned — not verified'}).</>
          )}
        </p>
        {report.note && <p className="verdict warn">{report.note}</p>}

        {!outOfScope && (<>
        <div className="controls">
          <div className="seg" role="group" aria-label="Stat">
            <button type="button" className={mode === 'yards' ? 'on' : ''} aria-pressed={mode === 'yards'} onClick={() => setMode('yards')}>Yards</button>
            <button type="button" className={mode === 'catches' ? 'on' : ''} aria-pressed={mode === 'catches'} onClick={() => setMode('catches')}>Catches</button>
          </div>
        </div>

        {report.games.length === 0 ? (
          <p className="note">No upcoming games with qualifying receivers. Predictions begin once both teams have three prior games and only receivers who played at least 85% of snaps appear.</p>
        ) : (
          report.games.map((g) => (
            <section key={g.game_id}>
              <h2 className="dm-game">{g.away} @ {g.home} <span className="note">· Week {g.week}</span></h2>
              <div className="dm-scroll">
                <table className="data">
                  <thead>
                    <tr>
                      <th scope="col">Receiver</th>
                      <th scope="col">Matchup</th>
                      {mode === 'yards' && <th scope="col" style={{ textAlign: 'right' }}>Floor</th>}
                      {cols.map((c) => <th key={c} scope="col" style={{ textAlign: 'right' }}>{c}+</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {g.receivers.map((r) => <Row key={r.player_id} r={r} mode={mode} />)}
                  </tbody>
                </table>
              </div>
            </section>
          ))
        )}

        <section className="dm-bt">
          <h2 className="dm-game" style={{ marginTop: 0 }}>How it tested</h2>
          {!bt ? (
            <p className="loading">Loading...</p>
          ) : 'error' in bt ? (
            <p className="note">Backtest could not be loaded.</p>
          ) : bt.backtest.windows.length === 0 ? (
            <p className="note">No backtest available yet.</p>
          ) : (
            bt.backtest.windows.map((w) => (
              <div key={w.test_season}>
                <p>
                  Tested on {w.test_season}: {w.games} games, {w.floor_games} got a floor, floors held {pct(w.floor_hit_rate, 1)}{' '}
                  <span className="note">(cutoff {w.floor_cutoff_used}, {w.tuned ? 'tuned' : 'not tuned'})</span>
                </p>
                <Calibration title="Calibration (yards)" rows={w.calibration.yards} />
                <Calibration title="Calibration (catches)" rows={w.calibration.catches} />
              </div>
            ))
          )}
        </section>
        </>)}
      </>
    )
  }

  return (
    <div>
      <div className="page-head">
        <h1>Data modeling</h1>
        <span className="sub">Chance each receiver clears a yardage or catch number, from a Naive Bayes model. The numbers depend only on matchup tier (3) and recent-form tier (4), so receivers in the same group show the same numbers. "none" means no yardage reached the cutoff.</span>
      </div>
      {body}
    </div>
  )
}
