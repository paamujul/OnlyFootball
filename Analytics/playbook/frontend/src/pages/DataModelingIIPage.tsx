import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorIIReport } from '../api'
import { YARDS, CATCHES, friendlyError, Row, Calibration } from '../components/FloorParts'

type Res = { report: ReceivingFloorIIReport } | { error: string }

export default function DataModelingIIPage() {
  const [mode, setMode] = useState<'yards' | 'catches'>('yards')
  const [res, setRes] = useState<Res | null>(null)

  useEffect(() => {
    let alive = true
    api.receivingFloorII()
      .then((report) => { if (alive) setRes({ report }) })
      .catch((e) => { if (alive) setRes({ error: friendlyError(e) }) })
    return () => { alive = false }
  }, [])

  const cols = mode === 'yards' ? YARDS : CATCHES

  let body = null
  if (!res) {
    body = <div className="loading">Loading...</div>
  } else if ('error' in res) {
    body = <div className="error-box">{res.error}</div>
  } else {
    const { report } = res
    const bt = report.backtest
    const weeks = bt && bt.test_weeks.length > 0
      ? `weeks ${Math.min(...bt.test_weeks)} to ${Math.max(...bt.test_weeks)}`
      : null
    body = (
      <>
        {report.note && <p className="verdict warn">{report.note}</p>}

        <div className="controls">
          <div className="seg" role="group" aria-label="Stat">
            <button type="button" className={mode === 'yards' ? 'on' : ''} aria-pressed={mode === 'yards'} onClick={() => setMode('yards')}>Yards</button>
            <button type="button" className={mode === 'catches' ? 'on' : ''} aria-pressed={mode === 'catches'} onClick={() => setMode('catches')}>Catches</button>
          </div>
        </div>

        {report.games.length === 0 ? (
          <p className="note">Predictions begin in Week 4, once both teams have three prior games. Each team's top 3 receivers by recent targets appear here.</p>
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
                    {g.receivers.map((r) => <Row key={r.player_id} r={r} mode={mode} />)}
                  </tbody>
                </table>
              </div>
            </section>
          ))
        )}

        <section className="dm-bt">
          <h2 className="dm-game" style={{ marginTop: 0 }}>How it tested</h2>
          {!bt || !weeks ? (
            <p className="note">No test window yet.</p>
          ) : (
            <div>
              <p>Tested on {weeks}: {bt.games} receiver-games.</p>
              <Calibration title="Calibration (yards)" rows={bt.calibration.yards} />
              <Calibration title="Calibration (catches)" rows={bt.calibration.catches} />
            </div>
          )}
        </section>
      </>
    )
  }

  return (
    <div>
      <div className="page-head">
        <h1>Data modeling II</h1>
        <span className="sub">Chance each receiver clears a yardage or catch number, from a Naive Bayes model fit on 2026 games only. It covers each team's top 3 receivers by recent targets. The numbers depend only on matchup tier (3) and recent-form tier (4), so receivers in the same group show the same numbers. This rests on one season of data. A missing slot (for example a team showing only #2 and #3) means that receiver was not in his team's latest game or lacked enough games.</span>
      </div>
      {body}
    </div>
  )
}
