import { Link } from 'react-router-dom'
import { useParlay } from '../parlay'
import { parlayProb } from '../odds'
import { pct } from './FloorParts'

// sticky summary of the shared slip; renders nothing until a leg is picked
export default function SlipBar() {
  const { slip, clearSlip } = useParlay()
  if (slip.length === 0) return null
  return (
    <div className="slip-bar" role="region" aria-label="Parlay slip">
      <span>Slip: {slip.length} {slip.length === 1 ? 'leg' : 'legs'} · model {pct(parlayProb(slip))}</span>
      <span className="slip-actions">
        <Link to="/parlays">Open Parlays →</Link>
        <button type="button" onClick={clearSlip}>Clear</button>
      </span>
    </div>
  )
}
