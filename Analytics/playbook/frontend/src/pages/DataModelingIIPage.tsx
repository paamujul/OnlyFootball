import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorIIReport } from '../api'
import { YARDS, CATCHES, pct, pctFloor, friendlyError, Row, Calibration } from '../components/FloorParts'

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
    const rate = bt ? bt.floor_hit_rate : null
    const n = bt ? bt.floor_games : null
    const weeks = bt && bt.test_weeks.length > 0
      ? `weeks ${Math.min(...bt.test_weeks)} to ${Math.max(...bt.test_weeks)}`
      : null
    let status: string
    if (bt && weeks && rate != null && n != null) {
      const shown = report.safe ? pct(rate, 1) : pctFloor(rate)
      const tested = `Tested on ${weeks} of ${report.season}: ${n} receiver-games got a floor and ${shown} of those floors held.`
      if (report.safe) {
        status = `${tested} The method held on those test weeks.`
      } else {
        const why: string[] = []
        if (rate < 0.9) why.push(`the hit rate was under 90%`)
        if (n < 30) why.push(`there were only ${n} floor games, under 30`)
        if (!bt.tuned || report.cutoff_source !== 'tuned') why.push('the cutoff is untuned')
        status = `Not verified: ${tested}${why.length ? ` Here ${why.join('; ')}.` : ''}`
      }
    } else if (bt && weeks) {
      status = `Not verified: the test window gave no floors (${weeks} of ${report.season}).`
    } else {
      status = 'Not verified: no test window yet, since there are not enough weeks of data.'
    }
    body = (
      <>
        <p className="verdict">
          {status}
          {report.games.length > 0 && (
            <> Floors use a {report.cutoff_used} cutoff ({report.cutoff_source === 'tuned' ? 'tuned on earlier 2026 weeks' : 'default, untuned — not verified'}).</>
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
          {!bt || !weeks ? (
            <p className="note">No test window yet.</p>
          ) : (
            <div>
              <p>
                Tested on {weeks}: {bt.games} receiver-games, {bt.floor_games} got a floor, floors held {report.safe || bt.floor_hit_rate == null ? pct(bt.floor_hit_rate, 1) : pctFloor(bt.floor_hit_rate)}{' '}
                <span className="note">(cutoff {bt.floor_cutoff_used}, {bt.tuned ? 'tuned' : 'not tuned'})</span>
              </p>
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
        <span className="sub">Chance each receiver clears a yardage or catch number, from a Naive Bayes model fit on 2026 games only. It covers each team's top 3 receivers by recent targets. The numbers depend only on matchup tier (3) and recent-form tier (4), so receivers in the same group show the same numbers. "none" means no yardage reached the cutoff. This rests on one season of data. A missing slot (for example a team showing only #2 and #3) means that receiver was not in his team's latest game or lacked enough games.</span>
      </div>
      {body}
    </div>
  )
}
