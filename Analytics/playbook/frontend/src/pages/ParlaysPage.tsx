import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { pct, friendlyError } from '../components/FloorParts'
import { applyResults, bankrollTotals, betNet, betReturn, bookDecimal, legLabel, money, newBets,
  parseStake, resultKey, signedMoney } from '../betting'
import { americanToDecimal, decimalToAmerican, formatAmerican, parlayProb, probToAmerican, validAmerican } from '../odds'
import { STARTING_BALANCE, useParlay } from '../parlay'
import type { Bet, BetLeg } from '../parlay'

const parseOdds = (t: string | undefined): number | null => {
  if (!t?.trim()) return null
  const v = Number(t)
  return validAmerican(v) ? v : null
}
const dec = (d: number) => d.toFixed(2)
const american = (d: number) => formatAmerican(decimalToAmerican(d))

function Bankroll() {
  const { book, balance, setBook } = useParlay()
  const [confirm, setConfirm] = useState(false)
  const t = bankrollTotals(book)
  return (
    <div className="pk-bank">
      <div><span className="k">Balance</span>
        <span className="v" style={balance < 0 ? { color: 'var(--bad)' } : undefined}>{money(balance)}</span></div>
      <div><span className="k">Wagered</span><span className="v">{money(t.wagered)}</span></div>
      <div><span className="k">Returned</span><span className="v">{money(t.returned)}</span></div>
      <div><span className="k">Net</span><span className="v">{signedMoney(t.net)}</span></div>
      <div className="pk-reset">
        {confirm ? (
          <>
            <span>Erase all bets and start over?</span>
            <button type="button" className="pk-btn" onClick={() => {
              setBook(() => ({ startingBalance: STARTING_BALANCE, bets: [], transactions: [] }))
              setConfirm(false)
            }}>Yes, reset</button>
            <button type="button" className="pk-btn" onClick={() => setConfirm(false)}>Cancel</button>
          </>
        ) : (
          <button type="button" className="pk-btn" onClick={() => setConfirm(true)}>Reset to ${STARTING_BALANCE}</button>
        )}
      </div>
    </div>
  )
}

function SlipPanel() {
  const { slip, removeLeg, clearSlip, setBook } = useParlay()
  const [odds, setOdds] = useState<Record<string, string>>({})
  const [stakeText, setStakeText] = useState('')
  const [mode, setMode] = useState<'parlay' | 'straights'>('parlay')

  const gameCount = useMemo(() => {
    const c: Record<string, number> = {}
    for (const l of slip) c[l.game_id] = (c[l.game_id] ?? 0) + 1
    return c
  }, [slip])

  if (slip.length === 0) {
    return (
      <p className="note">
        Pick tiles on Data modeling to build a bet. <Link to="/data-modeling">Data modeling</Link>{' · '}
        <Link to="/data-modeling-ii">Data modeling II</Link>
      </p>
    )
  }

  const parsed = slip.map((l) => parseOdds(odds[l.id]))
  const allOdds = parsed.every((o) => o !== null)
  const effective = slip.length < 2 ? 'straights' : mode
  const stake = parseStake(stakeText)
  const P = parlayProb(slip)
  const bookD = allOdds ? bookDecimal(slip.map((_, i) => ({ book_odds: parsed[i] as number }))) : null
  const sameGame = Object.values(gameCount).some((n) => n > 1)
  const ready = stake !== null && allOdds
  const potential = ready
    ? effective === 'parlay'
      ? stake * (bookD as number)
      : slip.reduce((a, _, i) => a + stake * americanToDecimal(parsed[i] as number), 0)
    : null

  const place = () => {
    if (!ready) return
    const legs: BetLeg[] = slip.map((l, i) => ({ ...l, book_odds: parsed[i] as number }))
    const { bets, txns } = newBets(legs, effective, stake, new Date().toISOString())
    setBook((b) => ({ ...b, bets: [...b.bets, ...bets], transactions: [...b.transactions, ...txns] }))
    clearSlip()
    setOdds({})
    setStakeText('')
  }

  return (
    <>
      <div className="dm-scroll">
        <table className="data pk-slip">
          <thead>
            <tr><th>Leg</th><th>Game</th><th>Model</th><th>Fair odds</th><th>Book odds</th><th><span className="sr-only">Remove</span></th></tr>
          </thead>
          <tbody>
            {slip.map((l, i) => {
              const bad = !!odds[l.id]?.trim() && parsed[i] === null
              return (
                <tr key={l.id}>
                  <td>
                    {legLabel(l)}
                    {gameCount[l.game_id] > 1 && <span className="pk-chip same">same game</span>}
                  </td>
                  <td className="pk-game">{l.team} vs {l.opponent} · Wk {l.week}</td>
                  <td>{pct(l.model_p)}</td>
                  <td>{formatAmerican(probToAmerican(l.model_p))}</td>
                  <td>
                    <input
                      className={`pk-input${bad ? ' bad' : ''}`} inputMode="numeric" placeholder="-110"
                      aria-label={`Book odds for ${legLabel(l)}`} aria-invalid={bad}
                      value={odds[l.id] ?? ''} onChange={(e) => setOdds((o) => ({ ...o, [l.id]: e.target.value }))}
                    />
                  </td>
                  <td>
                    <button type="button" className="pk-x" aria-label={`Remove ${legLabel(l)}`} onClick={() => removeLeg(l.id)}>×</button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {slip.some((_, i) => !!odds[slip[i].id]?.trim() && parsed[i] === null) &&
        <p className="note">American odds are -100 or lower, or +100 or higher.</p>}

      <h2 className="section">Odds{slip.length > 1 && <small>as one parlay</small>}</h2>
      <table className="data pk-sum">
        <tbody>
          <tr><td>Model probability</td><td>{pct(P, 1)}</td></tr>
          <tr><td>Model fair odds</td><td>{formatAmerican(probToAmerican(P))} <span className="pk-dim">({dec(1 / Math.max(P, 0.001))})</span></td></tr>
          <tr><td>Sportsbook odds</td>
            <td>{bookD ? <>{american(bookD)} <span className="pk-dim">({dec(bookD)})</span></> : '—'}</td></tr>
          <tr><td>Model EV per $1 <span className="pk-dim">(informational)</span></td>
            <td>{bookD ? signedMoney(P * bookD - 1) : '—'}</td></tr>
        </tbody>
      </table>
      {slip.length > 1 && (
        <p className="note">
          Assumes legs are independent{sameGame ? '; same-game legs are correlated, so this is rough' : ''}.
        </p>
      )}
      {!allOdds && <p className="note">Enter sportsbook odds for every leg to see the book price and place the bet.</p>}

      <h2 className="section">Wager</h2>
      <div className="controls">
        <div className="seg" role="group" aria-label="Bet type">
          <button type="button" className={effective === 'parlay' ? 'on' : ''} disabled={slip.length < 2}
            onClick={() => setMode('parlay')}>Parlay</button>
          <button type="button" className={effective === 'straights' ? 'on' : ''}
            onClick={() => setMode('straights')}>Straights</button>
        </div>
        <label className="pk-stake">
          {effective === 'straights' && slip.length > 1 ? 'Stake per leg $' : 'Stake $'}
          <input className={`pk-input${stakeText && stake === null ? ' bad' : ''}`} inputMode="decimal" placeholder="10.00"
            aria-label="Stake in dollars" value={stakeText} onChange={(e) => setStakeText(e.target.value)} />
        </label>
        <button type="button" className="pk-btn primary" disabled={!ready} onClick={place}>Place bet</button>
      </div>
      {stakeText && stake === null && <p className="note">Stake must be above $0, with at most 2 decimals.</p>}
      {potential !== null && stake !== null && (
        <p className="note">
          {effective === 'straights' && slip.length > 1
            ? `${slip.length} straights, ${money(stake * slip.length)} total. `
            : ''}
          Potential return {money(potential)}.
        </p>
      )}
    </>
  )
}

const CHIP_LABEL = { pending: 'pending', won: 'won', lost: 'lost', void: 'void' } as const

function History() {
  const { book } = useParlay()
  const bets = useMemo(() => {
    const open = book.bets.filter((b) => b.status === 'open')
    const done = book.bets.filter((b) => b.status !== 'open')
    const byNewest = (a: Bet, b: Bet) => b.placedAt.localeCompare(a.placedAt)
    return [...open.sort(byNewest), ...done.sort(byNewest)]
  }, [book.bets])

  if (bets.length === 0) return <p className="note">No bets yet.</p>
  return (
    <div className="dm-scroll">
      <table className="data pk-hist">
        <thead>
          <tr><th>Bet</th><th>Placed</th><th>Stake</th><th>Return</th><th>Net</th><th>Status</th></tr>
        </thead>
        <tbody>
          {bets.map((b) => {
            const ret = betReturn(b)
            const net = betNet(b)
            return (
              <tr key={b.id}>
                <td>
                  <div className="pk-kind">{b.kind}</div>
                  {b.legs.map((l) => {
                    const r = b.legResults?.[l.id] ?? 'pending'
                    return (
                      <div key={l.id} className="pk-leg">
                        {legLabel(l)} <span className="pk-dim">{formatAmerican(l.book_odds)}</span>
                        <span className={`pk-chip ${r}`}>{CHIP_LABEL[r]}</span>
                      </div>
                    )
                  })}
                </td>
                <td className="pk-dim">{new Date(b.placedAt).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</td>
                <td>{money(-b.stake)}</td>
                <td>{ret === null ? '—' : signedMoney(ret)}</td>
                <td style={net !== null && net < 0 ? { color: 'var(--bad)' } : undefined}>{net === null ? '—' : signedMoney(net)}</td>
                <td><span className={`pk-chip ${b.status}`}>{b.status}</span></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function ParlaysPage() {
  const { book, setBook } = useParlay()
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // the latest book, so the check never closes over a stale list of open bets
  const bookRef = useRef(book)
  useEffect(() => { bookRef.current = book }, [book])
  const openCount = book.bets.filter((b) => b.status === 'open').length

  const check = useCallback(async () => {
    const open = bookRef.current.bets.filter((b) => b.status === 'open')
    if (open.length === 0) return
    const seen = new Set<string>()
    const query = open.flatMap((b) => b.legs).filter((l) => {
      const k = resultKey(l)
      if (seen.has(k)) return false
      seen.add(k)
      return true
    }).map((l) => ({ game_id: l.game_id, player_id: l.player_id, market: l.market }))
    setChecking(true)
    setError(null)
    try {
      const rows = await api.legResults(query)
      const at = new Date().toISOString()
      setBook((b) => applyResults(b, rows, at))
    } catch (e) {
      setError(friendlyError(e).replace('model results', 'results'))
    } finally {
      setChecking(false)
    }
  }, [setBook])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- settlement on arrival is the point
    void check()
  }, [check])

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Parlays</h1>
          <div className="sub">Paper money only. Bets live in this browser and settle once games go final.</div>
        </div>
      </div>
      <Bankroll />
      <div className="pk-cols">
        <section>
          <h2 className="section">Slip</h2>
          <SlipPanel />
        </section>
        <section>
          <h2 className="section">Bets
            <button type="button" className="pk-btn pk-inline" disabled={checking || openCount === 0} onClick={() => void check()}>
              Check results
            </button>
            {checking && <small>Checking results…</small>}
          </h2>
          {error && <div className="error-box">{error}</div>}
          <History />
        </section>
      </div>
    </>
  )
}
