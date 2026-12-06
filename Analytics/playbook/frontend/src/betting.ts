// Pure money and settlement math for the Parlays page, kept out of components so it can be
// reasoned about (and so react-refresh stays happy). Nothing here touches storage or the network.
import { americanToDecimal } from './odds'
import type { Bet, BetLeg, Book, Leg, LegResult, Market, Txn } from './parlay'
import type { LegResultRow } from './api'

export const MARKET_LABEL: Record<Market, string> = {
  rec_yds: 'rec yds', receptions: 'catches', rush_yds: 'rush yds', rush_att: 'carries',
}

export const legLabel = (l: Pick<Leg, 'name' | 'market' | 'threshold'>) =>
  `${l.name} ${l.threshold}+ ${MARKET_LABEL[l.market]}`

// $12.50 / −$10.00 (real minus sign, so columns line up)
export const money = (n: number) => `${n < 0 ? '−' : ''}$${Math.abs(n).toFixed(2)}`
export const signedMoney = (n: number) => (n > 0 ? `+${money(n)}` : money(n))
const cents = (n: number) => Math.round(n * 100) / 100

// a stake is dollars with at most 2 decimals, above zero
export function parseStake(text: string): number | null {
  if (!/^\d+(\.\d{1,2})?$/.test(text.trim())) return null
  const v = Number(text)
  return v > 0 ? v : null
}

export const bookDecimal = (legs: { book_odds: number }[]) =>
  legs.reduce((acc, l) => acc * americanToDecimal(l.book_odds), 1)

// key shared by every leg on the same (game, player, market); thresholds are compared locally
export const resultKey = (l: { game_id: string; player_id: string; market: Market }) =>
  `${l.game_id}:${l.player_id}:${l.market}`

export function legOutcome(row: Pick<LegResultRow, 'status' | 'value'> | undefined, threshold: number): LegResult {
  if (!row || row.status === 'pending') return 'pending'
  if (row.value === null) return 'void' // game final but the player has no stat row (inactive)
  return row.value >= threshold ? 'won' : 'lost'
}

// Settle one open bet from fresh leg outcomes. Returns null when it stays open.
function settle(bet: Bet, outcomes: Record<string, LegResult>, at: string): { bet: Bet; txn?: Txn } | null {
  const legResults = Object.fromEntries(bet.legs.map((l) => [l.id, outcomes[l.id] ?? 'pending']))
  const rs = bet.legs.map((l) => legResults[l.id])
  if (rs.includes('lost')) return { bet: { ...bet, status: 'lost', legResults } } // stake already paid out at placement
  if (rs.includes('pending')) return { bet: { ...bet, legResults } }
  const won = bet.legs.filter((l) => legResults[l.id] === 'won')
  if (won.length === 0) {
    const txn: Txn = { id: `${bet.id}:refund`, betId: bet.id, at, amount: bet.stake, label: 'Refund (void)' }
    return { bet: { ...bet, status: 'void', legResults, payout: bet.stake }, txn }
  }
  // void legs drop out of a parlay, as books reprice it: only won legs multiply
  const payout = cents(bet.stake * bookDecimal(won))
  const txn: Txn = { id: `${bet.id}:payout`, betId: bet.id, at, amount: payout, label: 'Payout' }
  return { bet: { ...bet, status: 'won', legResults, payout }, txn }
}

// Idempotent: only bets still 'open' are touched, so running it twice (or on a stale
// response) can never pay a bet twice.
export function applyResults(book: Book, rows: LegResultRow[], at: string): Book {
  const byKey = new Map(rows.map((r) => [resultKey(r), r]))
  const txns: Txn[] = []
  const bets = book.bets.map((bet) => {
    if (bet.status !== 'open') return bet
    const outcomes = Object.fromEntries(bet.legs.map((l) => [l.id, legOutcome(byKey.get(resultKey(l)), l.threshold)]))
    const s = settle(bet, outcomes, at)
    if (!s) return bet
    if (s.txn) txns.push(s.txn)
    return s.bet
  })
  return txns.length || bets.some((b, i) => b !== book.bets[i]) ? { ...book, bets, transactions: [...book.transactions, ...txns] } : book
}

export const betReturn = (b: Bet): number | null => (b.status === 'won' || b.status === 'void' ? b.payout ?? null : null)
export function betNet(b: Bet): number | null {
  if (b.status === 'open') return null
  return cents((betReturn(b) ?? 0) - b.stake)
}

export function bankrollTotals(book: Book) {
  const wagered = cents(book.bets.reduce((a, b) => a + b.stake, 0))
  const returned = cents(book.transactions.reduce((a, t) => a + (t.amount > 0 ? t.amount : 0), 0))
  return { wagered, returned, net: cents(returned - wagered) }
}

export function newBets(legs: BetLeg[], kind: 'parlay' | 'straights', stake: number, at: string): { bets: Bet[]; txns: Txn[] } {
  const groups = kind === 'parlay' ? [legs] : legs.map((l) => [l])
  const bets: Bet[] = groups.map((g, i) => ({
    id: `${at}-${Math.random().toString(36).slice(2, 8)}-${i}`,
    placedAt: at, kind: g.length > 1 ? 'parlay' : 'straight', stake, legs: g, status: 'open',
  }))
  const txns: Txn[] = bets.map((b) => ({ id: `${b.id}:stake`, betId: b.id, at, amount: -stake, label: 'Wager' }))
  return { bets, txns }
}
