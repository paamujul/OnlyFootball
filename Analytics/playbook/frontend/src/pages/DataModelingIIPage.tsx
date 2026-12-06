import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ReceivingFloorIIReport, RushingIIReport } from '../api'
import SlipBar from '../components/SlipBar'
import { MODE_COLS, friendlyError, Row, Calibration } from '../components/FloorParts'
import type { RowMode } from '../components/FloorParts'

type Res<T> = { report: T } | { error: string }

const MODES: { id: RowMode; label: string }[] = [
  { id: 'yards', label: 'Rec yards' },
  { id: 'catches', label: 'Catches' },
  { id: 'rush_yards', label: 'Rush yards' },
  { id: 'carries', label: 'Carries' },
]

export default function DataModelingIIPage() {
  const [mode, setMode] = useState<RowMode>('yards')
  const [res, setRes] = useState<Res<ReceivingFloorIIReport> | null>(null)
  const [rushRes, setRushRes] = useState<Res<RushingIIReport> | null>(null)
  const rushing = mode === 'rush_yards' || mode === 'carries'

  useEffect(() => {
    let alive = true
    api.receivingFloorII()
      .then((report) => { if (alive) setRes({ report }) })
      .catch((e) => { if (alive) setRes({ error: friendlyError(e) }) })
    return () => { alive = false }
  }, [])

  // The rushing report is fetched the first time a rushing mode is opened, then kept.
  useEffect(() => {
    if (!rushing || rushRes) return
    let alive = true
    api.rushingII()
      .then((report) => { if (alive) setRushRes({ report }) })
      .catch((e) => { if (alive) setRushRes({ error: friendlyError(e) }) })
    return () => { alive = false }
  }, [rushing, rushRes])

  const cols = MODE_COLS[mode]
  const active = rushing ? rushRes : res
  const unit = rushing ? 'rusher' : 'receiver'

  let body = null
  if (!active) {
    body = <div className="loading">Loading...</div>
  } else if ('error' in active) {
    body = <div className="error-box">{active.error}</div>
  } else {
    const report = active.report
    const bt = report.backtest
    const weeks = bt && bt.test_weeks.length > 0
      ? `weeks ${Math.min(...bt.test_weeks)} to ${Math.max(...bt.test_weeks)}`
      : null
    const games = 'rushers' in (report.games[0] ?? {})
      ? (report as RushingIIReport).games.map((g) => ({ ...g, players: g.rushers }))
      : (report as ReceivingFloorIIReport).games.map((g) => ({ ...g, players: g.receivers }))
    const calibration = bt && ('carries' in bt.calibration
      ? [{ title: 'Calibration (rush yards)', rows: bt.calibration.yards },
         { title: 'Calibration (carries)', rows: bt.calibration.carries }]
      : [{ title: 'Calibration (yards)', rows: bt.calibration.yards },
         { title: 'Calibration (catches)', rows: bt.calibration.catches }])
    body = (
      <>
        {report.note && <p className="verdict warn">{report.note}</p>}

        {games.length === 0 ? (
          rushing ? (
            <p className="note">Predictions begin in Week 4, once both teams have three prior games. Each team's top 2 running backs by carries over the last four games appear here. Rookies are left out.</p>
          ) : (
            <p className="note">Predictions begin in Week 4, once both teams have three prior games. Each team's top 3 receivers by recent targets appear here.</p>
          )
        ) : (
          games.map((g) => (
            <section key={g.game_id}>
              <h2 className="dm-game">{g.away} @ {g.home} <span className="note">· Week {g.week}</span></h2>
              <div className="dm-scroll">
                <table className="data">
                  <thead>
                    <tr>
                      <th scope="col">{rushing ? 'Rusher' : 'Receiver'}</th>
                      <th scope="col">Matchup</th>
                      {cols.map((c) => <th key={c} scope="col" style={{ textAlign: 'right' }}>{c}+</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {g.players.map((r) => <Row key={r.player_id} r={r} mode={mode} gameId={g.game_id} week={g.week} />)}
                  </tbody>
                </table>
              </div>
            </section>
          ))
        )}

        <section className="dm-bt">
          <h2 className="dm-game" style={{ marginTop: 0 }}>How it tested</h2>
          {!bt || !weeks || !calibration ? (
            <p className="note">No test window yet.</p>
          ) : (
            <div>
              <p>Tested on {weeks}: {bt.games} {unit}-games.</p>
              {calibration.map((c) => <Calibration key={c.title} title={c.title} rows={c.rows} />)}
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
        <span className="sub">
          {rushing
            ? "Chance each running back clears a rushing-yard or carry number, from a Naive Bayes model fit on 2026 games only. It covers each team's top 2 running backs by carries over the last four games; rookies are left out. Matchup tier (3) comes from run-gap scores for the offense and the opposing defense, weighted by where the back runs. Form tier (4) is a recency-weighted average of his rushing yards in all his earlier 2026 games: the latest quarter of games counts 50%, the middle half 30%, the oldest quarter 20%. Backs in the same tier pair show the same numbers. This rests on one season of data. A missing slot means that back was not in his team's latest game or lacked enough games."
            : "Chance each receiver clears a yardage or catch number, from a Naive Bayes model fit on 2026 games only. It covers each team's top 3 receivers by recent targets. The numbers depend only on matchup tier (3) and recent-form tier (4), so receivers in the same group show the same numbers. This rests on one season of data. A missing slot (for example a team showing only #2 and #3) means that receiver was not in his team's latest game or lacked enough games."}
        </span>
      </div>
      <div className="controls">
        <div className="seg" role="group" aria-label="Stat">
          {MODES.map((m) => (
            <button key={m.id} type="button" className={mode === m.id ? 'on' : ''} aria-pressed={mode === m.id} onClick={() => setMode(m.id)}>{m.label}</button>
          ))}
        </div>
      </div>
      {body}
      <SlipBar />
    </div>
  )
}
