/* eslint-disable react-refresh/only-export-components -- context, hook and types belong together */
// Shared parlay slip (legs picked on the Data modeling pages) and the paper-money book
// the Parlays page will use. One persisted object, so both survive reloads.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

export type Market = 'rec_yds' | 'receptions' | 'rush_yds' | 'rush_att'

export interface Leg {
  id: string // `${game_id}:${player_id}:${market}:${threshold}`
  market: Market
  threshold: number
  player_id: string
  name: string
  team: string
  opponent: string
  game_id: string
  week: number
  model_p: number
}

export type LegResult = 'pending' | 'won' | 'lost' | 'void'
export type BetLeg = Leg & { book_odds: number } // American odds

export interface Bet {
  id: string
  placedAt: string // ISO
  kind: 'parlay' | 'straight'
  stake: number
  legs: BetLeg[]
  status: 'open' | 'won' | 'lost' | 'void'
  legResults?: Record<string, LegResult>
  payout?: number // total returned (stake + profit) once won
}

export interface Txn {
  id: string
  betId: string
  at: string // ISO
  amount: number // negative for a stake, positive for a return
  label: string
}

export interface Book {
  startingBalance: number
  bets: Bet[]
  transactions: Txn[]
}

export const STARTING_BALANCE = 100
export const legId = (game_id: string, player_id: string, market: Market, threshold: number) =>
  `${game_id}:${player_id}:${market}:${threshold}`

interface Stored { version: 1; slip: Leg[]; book: Book }

interface ParlayState {
  slip: Leg[]
  toggleLeg: (leg: Leg) => void
  removeLeg: (id: string) => void
  clearSlip: () => void
  isSelected: (id: string) => boolean
  book: Book
  // reducer-style updater: setBook((b) => ({ ...b, bets: [...b.bets, bet] }))
  setBook: (update: (b: Book) => Book) => void
  balance: number // startingBalance + sum of transactions
}

const KEY = 'playbook-parlay-v1'
const emptyBook = (): Book => ({ startingBalance: STARTING_BALANCE, bets: [], transactions: [] })

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null

// bad or old storage must never crash the app: fall back to defaults field by field
function load(): Stored {
  const base: Stored = { version: 1, slip: [], book: emptyBook() }
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(KEY) ?? 'null')
    if (!isObj(raw) || raw.version !== 1) return base
    const slip = Array.isArray(raw.slip)
      ? (raw.slip.filter((l) => isObj(l) && typeof l.id === 'string' && typeof l.model_p === 'number') as Leg[])
      : []
    const b = raw.book
    const book: Book = isObj(b)
      ? {
          startingBalance: typeof b.startingBalance === 'number' ? b.startingBalance : STARTING_BALANCE,
          bets: Array.isArray(b.bets) ? (b.bets as Bet[]) : [],
          transactions: Array.isArray(b.transactions) ? (b.transactions as Txn[]) : [],
        }
      : emptyBook()
    return { version: 1, slip, book }
  } catch {
    return base
  }
}

const Ctx = createContext<ParlayState | null>(null)

export function ParlayProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<Stored>(load)

  useEffect(() => {
    try { localStorage.setItem(KEY, JSON.stringify(state)) } catch { /* storage full or blocked: keep working in memory */ }
  }, [state])

  const toggleLeg = useCallback((leg: Leg) => {
    setState((s) => {
      if (s.slip.some((l) => l.id === leg.id)) return { ...s, slip: s.slip.filter((l) => l.id !== leg.id) }
      // nested thresholds (20+ and 40+) can't both be in one parlay: the new pick replaces the old
      const rest = s.slip.filter((l) => !(l.game_id === leg.game_id && l.player_id === leg.player_id && l.market === leg.market))
      return { ...s, slip: [...rest, leg] }
    })
  }, [])
  const removeLeg = useCallback((id: string) => setState((s) => ({ ...s, slip: s.slip.filter((l) => l.id !== id) })), [])
  const clearSlip = useCallback(() => setState((s) => ({ ...s, slip: [] })), [])
  const setBook = useCallback((update: (b: Book) => Book) => setState((s) => ({ ...s, book: update(s.book) })), [])

  const value = useMemo<ParlayState>(() => {
    const ids = new Set(state.slip.map((l) => l.id))
    return {
      slip: state.slip, toggleLeg, removeLeg, clearSlip,
      isSelected: (id) => ids.has(id),
      book: state.book, setBook,
      balance: state.book.startingBalance + state.book.transactions.reduce((a, t) => a + t.amount, 0),
    }
  }, [state, toggleLeg, removeLeg, clearSlip, setBook])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useParlay(): ParlayState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useParlay must be used inside ParlayProvider')
  return v
}
