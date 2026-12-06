import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorBacktest, ReceivingFloorReport } from '../api'
import { useSeason } from '../state'
import SlipBar from '../components/SlipBar'
import { YARDS, CATCHES, friendlyError, Row, Calibration } from '../components/FloorParts'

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
      || (report.games.length === 0 && btWindows != null && btWindows.length === 0)
    body = (
      <>
        {outOfScope && <p className="verdict">The model covers regular-season weeks only.</p>}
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
                      {cols.map((c) => <th key={c} scope="col" style={{ textAlign: 'right' }}>{c}+</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {g.receivers.map((r) => <Row key={r.player_id} r={r} mode={mode} gameId={g.game_id} week={g.week} />)}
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
                <p>Tested on {w.test_season}: {w.games} receiver-games.</p>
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
        <span className="sub">Chance each receiver clears a yardage or catch number, from a Naive Bayes model. The numbers depend only on matchup tier (3) and recent-form tier (4), so receivers in the same group show the same numbers.</span>
      </div>
      {body}
      <SlipBar />
    </div>
  )
}
