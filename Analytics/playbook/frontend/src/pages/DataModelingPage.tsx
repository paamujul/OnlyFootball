import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorBacktest, ReceivingFloorReport } from '../api'
import { useSeason } from '../state'
import { YARDS, CATCHES, pct, pctFloor, friendlyError, Row, Calibration } from '../components/FloorParts'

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
                  Tested on {w.test_season}: {w.games} games, {w.floor_games} got a floor, floors held {report.safe || w.floor_hit_rate == null ? pct(w.floor_hit_rate, 1) : pctFloor(w.floor_hit_rate)}{' '}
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
