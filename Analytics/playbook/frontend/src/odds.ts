// Pure odds math, kept out of the component modules so react-refresh stays happy.

// American odds must be <= -100 or >= +100; anything else has no meaning
export const validAmerican = (a: number) => Number.isFinite(a) && (a >= 100 || a <= -100)

export function americanToDecimal(a: number): number {
  return a > 0 ? 1 + a / 100 : 1 + 100 / -a
}

export function decimalToAmerican(d: number): number {
  return d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1))
}

// fair (no-vig) American odds for a probability; p is clamped away from 0 and 1
export function probToAmerican(p: number): number {
  const q = Math.min(Math.max(p, 0.001), 0.999)
  return decimalToAmerican(1 / q)
}

export const formatAmerican = (a: number) => (a > 0 ? `+${a}` : `${a}`)

// product of leg probabilities: assumes independent legs (same-game legs are correlated)
export const parlayProb = (legs: { model_p: number }[]) =>
  legs.reduce((acc, l) => acc * l.model_p, 1)
