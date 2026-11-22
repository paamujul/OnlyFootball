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
      .catch((e) => { if (alive) setReportRes({ key, error: String(e) }) })
    api.receivingFloorBacktest(season)
      .then((backtest) => { if (alive) setBtRes({ key, backtest }) })
      .catch((e) => { if (alive) setBtRes({ key, error: String(e) }) })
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
    const sea = report.verified_season
    const rate = report.verified_hit_rate
    const n = report.verified_floor_games
    const haveFacts = sea != null && rate != null && n != null
    const factsText = haveFacts ? `in ${sea}, floors held ${pct(rate, 1)} of the time over ${n} games.` : null
    let status: string
    if (report.safe) {
      status = factsText ? `Safe floor verified: ${factsText}` : 'Safe (details unavailable).'
    } else if (bt && 'error' in bt) {
      status = 'Not verified: the backtest could not be loaded.'
    } else if (factsText && rate != null && n != null) {
      const why: string[] = []
      if (rate < 0.9) why.push('the hit rate fell short of 90%')
      if (n < 30) why.push(`only ${n} games`)
      status = `Not verified: ${factsText} A floor counts as verified only if it held at least 90% of the time over at least 30 games.${why.length ? ` Here ${why.join(' and ')}.` : ''}`
    } else {
      status = 'Not verified: no backtest available yet.'
    }
    body = (
      <>
        <p className="verdict">
          {status}
          {report.cutoff != null && (
            <> Floors use a {report.cutoff} cutoff ({report.cutoff_source === 'tuned' ? 'tuned on last season' : 'default, untuned'}).</>
          )}
        </p>
        {report.note && <p className="verdict warn">{report.note}</p>}

        <div className="controls">
          <div className="seg" role="group" aria-label="Stat">
            <button type="button" className={mode === 'yards' ? 'on' : ''} aria-pressed={mode === 'yards'} onClick={() => setMode('yards')}>Yards</button>
            <button type="button" className={mode === 'catches' ? 'on' : ''} aria-pressed={mode === 'catches'} onClick={() => setMode('catches')}>Catches</button>
          </div>
        </div>

        {report.games.length === 0 ? (
          <p className="note">No upcoming games with qualifying receivers. Predictions start in week 4 of a season, and only receivers who played at least 85% of snaps appear.</p>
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
      </>
    )
  }

  return (
    <div>
      <div className="page-head">
        <h1>Data modeling</h1>
        <span className="sub">Chance each receiver clears a yardage or catch number, from a Naive Bayes model.</span>
      </div>
      {body}
    </div>
  )
}
