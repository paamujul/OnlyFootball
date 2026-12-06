// Typed client for the backend API (all reads served from SQLite).

export interface TeamTotals {
  abbr: string; name: string; conference: string | null; division: string | null;
  color: string | null; color2: string | null; logo: string | null;
  games: number; pass_yds: number; rush_yds: number; rec_yds: number;
  pass_td: number; rush_td: number; rec_td: number;
  wins: number; losses: number; ties: number;
}

export interface SeasonPhases {
  season: number;
  phases: { phase: string; games: number; played: number }[];
}

export interface TeamDetail {
  team: { abbr: string; name: string; color: string | null; color2: string | null;
          logo: string | null; conference: string | null; division: string | null };
  season: number; phase: string;
  totals: { games: number; pass_yds: number; rush_yds: number; rec_yds: number };
  games: { game_id: string; week: number; kickoff: string | null; opponent: string;
           home: boolean; team_score: number | null; opp_score: number | null;
           status: string; pass_yds: number; rush_yds: number; rec_yds: number }[];
  players: { player_id: string; name: string; position: string | null; headshot: string | null;
             games: number; pass_yds: number; pass_att: number; pass_td: number;
             rush_yds: number; rush_att: number; rush_td: number;
             rec_yds: number; receptions: number; targets: number; rec_td: number }[];
}

export interface QuarterSplit {
  quarter: number; plays: number;
  pass_att: number; pass_cmp: number; pass_yds: number; pass_td: number;
  rush_att: number; rush_yds: number; rush_td: number;
  targets: number; receptions: number; rec_yds: number; rec_td: number;
  total_yds: number; epa_per_play: number | null; success_rate: number | null;
}

export interface PlayerQuarters {
  player: { id: string; name: string; position: string | null; team: string | null;
            headshot: string | null };
  season: number; phase: string; game_id: string | null;
  quarters: QuarterSplit[];
  best_quarter: number | null;
  games: { game_id: string; week: number; home: string; away: string; kickoff: string | null }[];
}

export interface RouteChart {
  player: { id: string; name: string; position: string | null; team: string | null };
  game: { id: string; week?: number; home?: string; away?: string; phase?: string };
  tracking_note: string;
  routes: { play_id: number; quarter: number | null; location: string | null;
            depth: number | null; depth_band: string | null; complete: boolean;
            yards: number | null; yac: number | null; touchdown: boolean;
            epa: number | null; success: boolean; desc: string | null }[];
  carries: { play_id: number; quarter: number | null; location: string | null;
             gap: string | null; yards: number | null; touchdown: boolean;
             success: boolean; desc: string | null }[];
  zones: { location: string; depth_band: string; targets: number; catches: number;
           yards: number; successes: number; success_rate: number }[];
}

export interface CompareMetricSide {
  a: number | null; b: number | null; a_pct: number | null; b_pct: number | null;
  neutral: boolean;
}
export interface CompareData {
  season: number; phase: string;
  a: { abbr: string; name: string; color: string | null; logo: string | null;
       offense: Record<string, number | null>; defense: Record<string, number | null> };
  b: { abbr: string; name: string; color: string | null; logo: string | null;
       offense: Record<string, number | null>; defense: Record<string, number | null> };
  metrics: { key: string; label: string; offense: CompareMetricSide; defense: CompareMetricSide }[];
}

export interface DefenseProfile {
  team: { abbr: string; name: string; color: string | null; logo: string | null };
  season: number; phase: string; games: number;
  headline: string; notes: string[];
  metrics: { key: string; label: string; value: number | null;
             percentile: number | null; identity_only: boolean }[];
}

export interface RosterPlayer {
  id: string; name: string; position: string | null; headshot: string | null;
  avg_snap_pct: number | null;
}

export interface LineupSplit {
  plays: number; pass_plays: number; run_plays: number; pass_rate: number | null;
  pass_yds_per_play: number | null; rush_yds_per_play: number | null;
  pass_epa: number | null; rush_epa: number | null; epa_per_play: number | null;
  success_rate: number | null; games?: number;
}
export interface LineupImpact {
  team: string; side: string; season: number; phase: string;
  players: { id: string; name: string; position: string | null }[];
  method: 'play_level' | 'game_level';
  on: LineupSplit; off: LineupSplit;
  sufficient: boolean; verdict: string;
}

// --- coaching views -------------------------------------------------------

// Every charted rate comes back as {value, n, coverage} rather than a bare
// number, because roughly half of these columns are third-party charting that
// is not present on every play. `coverage` is the fraction of eligible plays
// that carried the underlying column; the UI must never drop it (see
// <ChartedMetric>). All three fields are null/0 for an empty team-season.
export interface Charted {
  value: number | null;
  n: number;
  coverage: number | null;
  // Set when the column does not exist for this season at all rather than
  // merely being sparse -- the FTN fields carry it for 2021. When present it
  // is the authoritative explanation and is shown verbatim.
  reason?: string | null;
}
export interface ChartedAvg extends Charted {
  by_down?: Record<string, { value: number | null; n: number }>;
}
export interface MixEntry { key: string; n: number; rate: number | null }
export interface Mix {
  mix: MixEntry[];
  n: number;
  coverage: number | null;
  // Same contract as Charted.reason: set when the mix is empty because the
  // charting does not exist (yet) for this season, not because no plays do.
  reason?: string | null;
}
export interface PersonnelMix extends Mix {
  by_down: Record<string, MixEntry[]>;
  by_distance: Record<string, MixEntry[]>;
  by_field_zone: Record<string, MixEntry[]>;
}
export interface DefPersonnelMix extends Mix {
  packages: MixEntry[];
}

export interface CoachTeam {
  abbr: string; name: string; color: string | null; logo: string | null;
}

// Attribution is model-generated and has NOT been reviewed: `verified` is
// false for every row shipped so far. `fell_back_to_head_coach` means the
// coordinator was unknown and the head coach was substituted, and `note`
// carries known nflverse gaps (in-season firings are not recorded for 2024+).
export interface PlayCaller {
  coach_id: string;
  name: string;
  verified: boolean;
  is_head_coach: boolean;
  fell_back_to_head_coach: boolean;
  note: string | null;
}

// FTN charting starts in 2022: for 2021 the `ftn` object is present but each
// member is null. That is a "not charted" state, never a zero.
export interface FtnBlock {
  play_action: Charted | null;
  motion: Charted | null;
  screen: Charted | null;
  rpo: Charted | null;
}

export interface CoachPlaybook {
  team: CoachTeam;
  season: number;
  phase: string;
  play_caller: PlayCaller | null;
  playbook: {
    plays: number; games: number;
    pass_rate: number | null; run_rate: number | null; epa_per_play: number | null;
    xpass: Charted; pass_oe: Charted;
    shotgun_rate: Charted; no_huddle_rate: Charted;
    personnel: PersonnelMix;
    formation: Mix;
    ftn: FtnBlock | null;
  };
  league_ranks: {
    pass_rate: number | null; pass_oe: number | null; shotgun_rate: number | null;
    no_huddle_rate: number | null; epa_per_play: number | null; of: number;
  };
}

export interface ScriptSplit {
  plays: number;
  pass_rate: number | null;
  shotgun_rate: Charted;
  play_action_rate: Charted;
  epa_per_play: number | null;
  success_rate: number | null;
  personnel_mix: MixEntry[];
}

export interface CoachDrives {
  team: CoachTeam;
  season: number;
  phase: string;
  drives: {
    drives: number;
    avg_start_yardline: number | null;
    epa_per_drive: number | null;
    points_per_drive: number | null;
    three_and_out_rate: number | null;
    punt_rate: number | null;
    by_start_zone: { zone: string; drives: number; share: number | null;
                     epa_per_drive: number | null; points_per_drive: number | null;
                     score_rate: number | null }[];
    results: { result: string; n: number; rate: number | null }[];
  };
  league_average: {
    avg_start_yardline: number | null; epa_per_drive: number | null;
    points_per_drive: number | null; three_and_out_rate: number | null;
  };
  script: {
    script_length: number;
    scripted: ScriptSplit;
    rest_of_game: ScriptSplit;
    after_previous_drive: { previous_result: string;
                            opening_play: ScriptSplit; whole_drive: ScriptSplit }[];
  };
}

export interface Trajectory {
  weeks: { week: number; n: number; of: number; share: number | null }[];
  first_half: number | null;
  second_half: number | null;
  trend: number | null;
}

export interface UsagePlayer {
  player_id: string; name: string; position: string | null; headshot: string | null;
  targets: number; target_share: number | null;
  carries: number; carry_share: number | null;
  target_trajectory: Trajectory | null;
  carry_trajectory: Trajectory | null;
  snap_trajectory: Trajectory | null;
  snap_share: number | null;
  route_mix: Mix | null;
}

export interface CoachUsage {
  team: CoachTeam;
  season: number;
  phase: string;
  team_pass_plays: number;
  team_run_plays: number;
  snap_counts_available: boolean;
  players: UsagePlayer[];
  primary_receivers: { player_id: string; name: string;
                       target_share: number | null; trend: number | null }[];
  lead_back: { player_id: string; name: string;
               carry_share: number | null; trend: number | null } | null;
  backfield_is_committee: boolean;
  snap_names_unresolved: string[];
}

export interface DefPlayerRow {
  player_id: string; name: string; position: string | null; games: number;
  pressures: number | null; sacks: number | null; qb_knockdowns: number | null;
  pressures_per_game: number | null; tackles: number | null;
  missed_tackle_pct: number | null; targets: number | null;
  completion_pct_allowed: number | null; passer_rating_allowed: number | null;
  small_sample: boolean;
}

export interface CoachDefense {
  team: CoachTeam;
  season: number;
  phase: string;
  defense: {
    plays: number; games: number;
    personnel: DefPersonnelMix;
    defenders_in_box: ChartedAvg;
    pressure_rate: Charted;
    blitz_rate: Charted;
    man_rate: Charted;
    zone_rate: Charted;
    coverage_types: Mix;
  };
  league_ranks: {
    pressure_rate: number | null; blitz_rate: number | null;
    man_rate: number | null; defenders_in_box: number | null; of: number;
  };
  starters: Record<string, { player_id: string; name: string;
                             position: string | null; weeks_as_starter: number }[]>;
  players: { source: string; players: DefPlayerRow[];
             top_pass_rushers: DefPlayerRow[]; surest_tacklers: DefPlayerRow[];
             most_missed_tackles: DefPlayerRow[] } | null;
}

export interface LiveGame {
  game_id: string; season: number; phase: string; week: number;
  home: string; away: string; home_score: number | null; away_score: number | null;
  kickoff: string | null;
}

// The SPA ships inside the backend image and is served by the same FastAPI
// process that answers /api, so every call is same-origin and a relative path
// is all we need. Dev keeps that shape via the Vite proxy in vite.config.ts.

// Timeout and retry window for API requests.
const TIMEOUT_MS = 8_000;          // Local API usually responds in <1s; complex analytics like /api/compare take 1-3s
const RETRY_DELAYS_MS = [800, 2400];

class ApiError extends Error {
  // plain field, not a parameter property: tsconfig sets erasableSyntaxOnly
  status: number;
  constructor(status: number, statusText: string) {
    super(`Request failed (${status} ${statusText})`);
    this.name = 'ApiError';
    this.status = status;
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function attempt<T>(path: string, timeoutMs: number = TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const r = await fetch(path, { signal: controller.signal });
    if (!r.ok) throw new ApiError(r.status, r.statusText);
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}

export interface ReceivingFloorReceiver {
  player_id: string
  name: string
  team: string
  opponent: string
  edge_bin: 'tough' | 'neutral' | 'soft'
  yard_probs: Record<string, number>
  catch_probs: Record<string, number>
  slot?: number
}
export interface ReceivingFloorGame {
  game_id: string
  week: number
  home: string
  away: string
  receivers: ReceivingFloorReceiver[]
}
export interface ReceivingFloorReport {
  season: number
  phase: string
  games: ReceivingFloorGame[]
  note: string
}
export interface CalibrationBucket { low: number; high: number; n: number; predicted: number; actual: number }
export interface BacktestWindow {
  train_seasons: number[]
  tune_season: number
  test_season: number
  games: number
  calibration: { yards: CalibrationBucket[]; catches: CalibrationBucket[] }
}
export interface ReceivingFloorBacktest { windows: BacktestWindow[] }

export interface IIBacktestWindow {
  games: number
  calibration: { yards: CalibrationBucket[]; catches: CalibrationBucket[] }
  train_weeks: number[]
  tune_weeks: number[]
  test_weeks: number[]
}
export interface ReceivingFloorIIReport {
  season: number
  backtest: IIBacktestWindow | null
  games: ReceivingFloorGame[]
  note: string
}

export interface RushingIIRusher {
  player_id: string
  name: string
  team: string
  opponent: string
  slot: number
  edge_bin: 'tough' | 'neutral' | 'soft'
  yard_probs: Record<string, number>
  carry_probs: Record<string, number>
}
export interface RushingIIGame {
  game_id: string
  week: number
  home: string
  away: string
  rushers: RushingIIRusher[]
}
export interface RushingIIBacktest {
  games: number
  calibration: { yards: CalibrationBucket[]; carries: CalibrationBucket[] }
  train_weeks: number[]
  tune_weeks: number[]
  test_weeks: number[]
}
export interface RushingIIReport {
  season: number
  backtest: RushingIIBacktest | null
  games: RushingIIGame[]
  note: string
}

interface GetOptions { timeoutMs?: number; retries?: number }

// The first request after each hourly cache expiry computes the model (about 8 s locally).
const COLD_REQUEST: GetOptions = { timeoutMs: 60_000, retries: 0 };

async function get<T>(path: string, opts: GetOptions = {}): Promise<T> {
  const maxRetries = opts.retries ?? RETRY_DELAYS_MS.length;
  for (let i = 0; ; i++) {
    try {
      return await attempt<T>(path, opts.timeoutMs);
    } catch (e) {
      // don't retry a 4xx -- the request itself is wrong and will fail again
      if (e instanceof ApiError && e.status < 500) throw e;
      if (i >= maxRetries) throw e;
      await sleep(RETRY_DELAYS_MS[i]);
    }
  }
}

export interface LegQuery { game_id: string; player_id: string; market: 'rec_yds' | 'receptions' | 'rush_yds' | 'rush_att' }
export interface LegResultRow extends LegQuery { status: 'pending' | 'final'; value: number | null }

// read-only POST (the body is a list too long for a query string): no retries, settlement is user-triggered
async function postJson<T>(path: string, body: unknown, timeoutMs: number = TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const r = await fetch(path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: controller.signal,
    });
    if (!r.ok) throw new ApiError(r.status, r.statusText);
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}

export interface HeatmapAdvantage {
  score: number;
  tier: 'strong_offense' | 'lean_offense' | 'neutral' | 'lean_defense' | 'strong_defense';
  tier_label: string;
  description: string;
  color: string;
}

export interface HeatmapReceiverStat {
  player_id: string;
  name: string;
  targets: number;
  catches: number;
  comp_pct: number;
  yards: number;
  ypr: number;
  touchdowns: number;
  epa_avg: number;
  success_rate: number;
}

export interface HeatmapPassZone {
  location: string;
  depth_band: string;
  label: string;
  attempts: number;
  completions: number;
  comp_pct: number;
  yards: number;
  yards_per_att: number;
  touchdowns: number;
  interceptions: number;
  epa_avg: number;
  success_rate: number;
  top_receivers: HeatmapReceiverStat[];
}

export interface HeatmapPassVector {
  play_id: number;
  game_id: string;
  quarter: number | null;
  clock: string | null;
  passer: string;
  receiver: string;
  location: string;
  depth_band: string;
  depth: number;
  complete: boolean;
  yards: number;
  yac: number | null;
  touchdown: boolean;
  interception: boolean;
  sack: boolean;
  epa: number | null;
  desc: string | null;
  // Distance from the opponent's end zone at the snap; present on newer
  // payloads (used by the red-zone view to cap trails at the goal line).
  yardline_100?: number | null;
}

export interface HeatmapRushStat {
  player_id: string;
  name: string;
  carries: number;
  yards: number;
  ypc: number;
  touchdowns: number;
  epa_avg: number;
}

export interface HeatmapRunGap {
  gap_key: string;
  location: string;
  gap: string | null;
  label: string;
  carries: number;
  yards: number;
  ypc: number;
  touchdowns: number;
  tfls: number;
  epa_avg: number;
  success_rate: number;
  top_rushers: HeatmapRushStat[];
}

export interface HeatmapRunVector {
  play_id: number;
  game_id: string;
  quarter: number | null;
  clock: string | null;
  rusher: string;
  gap_key: string;
  location: string | null;
  gap: string | null;
  yards: number;
  touchdown: boolean;
  epa: number | null;
  desc: string | null;
  // Distance from the opponent's end zone at the snap (see HeatmapPassVector).
  yardline_100?: number | null;
}

export interface TeamHeatmap {
  team: { abbr: string; name: string; color: string; color2: string; logo: string | null };
  sample_games: {
    game_id: string;
    week: number;
    opponent: string;
    is_home: boolean;
    team_score: number | null;
    opp_score: number | null;
  }[];
  offense: {
    passing: { zones: HeatmapPassZone[]; plays: HeatmapPassVector[] };
    rushing: { gaps: HeatmapRunGap[]; plays: HeatmapRunVector[] };
  };
  defense: {
    passing: { zones: HeatmapPassZone[]; plays: HeatmapPassVector[] };
    rushing: { gaps: HeatmapRunGap[]; plays: HeatmapRunVector[] };
  };
}

export interface MatchupOverlayZone {
  location: string;
  depth_band: string;
  label: string;
  offense: HeatmapPassZone;
  defense: HeatmapPassZone;
  advantage: HeatmapAdvantage;
}

export interface MatchupOverlayGap {
  gap_key: string;
  location: string;
  gap: string | null;
  label: string;
  offense: HeatmapRunGap;
  defense: HeatmapRunGap;
  advantage: HeatmapAdvantage;
}

export interface EdgeTrendGame {
  week: number;
  opponent: string;
  is_home: boolean;
}

export interface EdgeTrendStep {
  index: number;
  offense_game: EdgeTrendGame | null;
  defense_game: EdgeTrendGame | null;
}

export interface EdgeTrendSeries {
  // Same key the field uses: `${location}-${depth_band}` for zones, gap_key for gaps
  key: string;
  label: string;
  // Running edge after each game; null where neither side has a sample yet
  scores: (number | null)[];
}

export interface EdgeTrend {
  steps: EdgeTrendStep[];
  passing: EdgeTrendSeries[];
  rushing: EdgeTrendSeries[];
}

export interface MatchupOverlayMap {
  title: string;
  offense_team: { abbr: string; name: string; color: string; color2: string; logo: string | null };
  defense_team: { abbr: string; name: string; color: string; color2: string; logo: string | null };
  offense_sample_games: { game_id: string; week: number; opponent: string; is_home: boolean; team_score: number | null; opp_score: number | null }[];
  defense_sample_games: { game_id: string; week: number; opponent: string; is_home: boolean; team_score: number | null; opp_score: number | null }[];
  passing_zones: MatchupOverlayZone[];
  passing_plays: HeatmapPassVector[];
  rushing_gaps: MatchupOverlayGap[];
  rushing_plays: HeatmapRunVector[];
  edge_trend: EdgeTrend;
}

export interface MatchupHeatmap {
  season: number;
  phase: string;
  sample_games_window: number;
  team_a: { abbr: string; name: string; color: string; color2: string; logo: string | null };
  team_b: { abbr: string; name: string; color: string; color2: string; logo: string | null };
  map_a_vs_b: MatchupOverlayMap;
  map_b_vs_a: MatchupOverlayMap;
}

export interface UpcomingMatchupTeam {
  abbr: string;
  name: string;
  conference?: string | null;
  division?: string | null;
  color: string;
  color2: string;
  logo: string | null;
}

export interface UpcomingMatchupsResponse {
  season: number;
  phase: string;
  active_week: number;
  matchups: {
    game_id: string;
    week: number;
    kickoff: string | null;
    status: string;
    home: UpcomingMatchupTeam;
    away: UpcomingMatchupTeam;
  }[];
  teams: UpcomingMatchupTeam[];
}

export const api = {
  seasons: () => get<SeasonPhases[]>('/api/seasons'),
  teams: (season: number, phase: string) =>
    get<TeamTotals[]>(`/api/teams?season=${season}&phase=${phase}`),
  team: (abbr: string, season: number, phase: string) =>
    get<TeamDetail>(`/api/teams/${abbr}?season=${season}&phase=${phase}`),
  playerQuarters: (id: string, season: number, phase: string, game?: string | null) =>
    get<PlayerQuarters>(`/api/players/${encodeURIComponent(id)}/quarters?season=${season}&phase=${phase}${game ? `&game=${encodeURIComponent(game)}` : ''}`),
  playerRoutes: (id: string, game: string) =>
    get<RouteChart>(`/api/players/${encodeURIComponent(id)}/routes?game=${encodeURIComponent(game)}`),
  compare: (a: string, b: string, season: number, phase: string) =>
    get<CompareData>(`/api/compare?teamA=${a}&teamB=${b}&season=${season}&phase=${phase}`),
  defense: (abbr: string, season: number, phase: string) =>
    get<DefenseProfile>(`/api/teams/${abbr}/defense?season=${season}&phase=${phase}`),
  roster: (abbr: string, side: string, season: number, phase: string) =>
    get<RosterPlayer[]>(`/api/teams/${abbr}/roster?side=${side}&season=${season}&phase=${phase}`),
  lineupImpact: (abbr: string, side: string, players: string[], season: number, phase: string) =>
    get<LineupImpact>(`/api/teams/${abbr}/lineup-impact?side=${side}&players=${players.map(encodeURIComponent).join(',')}&season=${season}&phase=${phase}`),
  live: () => get<LiveGame[]>('/api/live'),
  // The coaching endpoints also accept ?coach=<id> instead of ?team= on
  // /playbook, but that returns a different, team-less shape; this page is
  // team-scoped so it only ever passes team.
  coachPlaybook: (abbr: string, season: number, phase: string) =>
    get<CoachPlaybook>(`/api/coach/playbook?team=${abbr}&season=${season}&phase=${phase}`),
  coachDrives: (abbr: string, season: number, phase: string, scriptLength?: number) =>
    get<CoachDrives>(`/api/coach/drives?team=${abbr}&season=${season}&phase=${phase}${scriptLength ? `&script_length=${scriptLength}` : ''}`),
  coachUsage: (abbr: string, season: number, phase: string) =>
    get<CoachUsage>(`/api/coach/usage?team=${abbr}&season=${season}&phase=${phase}`),
  coachDefense: (abbr: string, season: number, phase: string) =>
    get<CoachDefense>(`/api/coach/defense?team=${abbr}&season=${season}&phase=${phase}`),
  heatmapUpcoming: (season: number, phase: string) =>
    get<UpcomingMatchupsResponse>(`/api/heatmap/upcoming?season=${season}&phase=${phase}`),
  receivingFloor: (season: number, phase: string) =>
    get<ReceivingFloorReport>(`/api/modeling/receiving-floor?season=${season}&phase=${phase}`, COLD_REQUEST),
  receivingFloorBacktest: (season: number) =>
    get<ReceivingFloorBacktest>(`/api/modeling/receiving-floor/backtest?season=${season}`, COLD_REQUEST),
  receivingFloorII: () =>
    get<ReceivingFloorIIReport>('/api/modeling/receiving-floor-ii', COLD_REQUEST),
  legResults: (legs: LegQuery[]) =>
    postJson<LegResultRow[]>('/api/modeling/leg-results', legs),
  rushingII: () =>
    get<RushingIIReport>('/api/modeling/rushing-ii', COLD_REQUEST),
  heatmapMatchup: (teamA: string, teamB: string, season: number, phase: string, games: number = 4) =>
    get<MatchupHeatmap>(`/api/heatmap/matchup?teamA=${teamA}&teamB=${teamB}&season=${season}&phase=${phase}&games=${games}`),
  redzoneMatchup: (teamA: string, teamB: string, season: number, phase: string, games: number = 16) =>
    get<MatchupHeatmap>(`/api/heatmap/redzone/matchup?teamA=${teamA}&teamB=${teamB}&season=${season}&phase=${phase}&games=${games}`),
  heatmapTeam: (team: string, season: number, phase: string, games: number = 4) =>
    get<TeamHeatmap>(`/api/heatmap/team?team=${team}&season=${season}&phase=${phase}&games=${games}`),
};
