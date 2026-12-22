/** Types and helpers for the engine's /league routes (see services/engine/src/gamesense/league). */

export interface LeagueFinding {
  id: string
  skill: string
  kind: 'strength' | 'improve'
  severity: number
  headline: string
  evidence: string[]
  options: string[]
}

export interface LeagueDeath {
  clock: string
  killer: string
  ganked: boolean
  allies_near: number
  before_objective: string | null
}

export interface LeagueReview {
  match_id: string
  champion: string
  role_name: string
  opponent: string | null
  win: boolean
  kda: string
  duration_min: number
  patch: string
  started_at: number
  stats: Record<string, number | null>
  death_log: LeagueDeath[]
  findings: LeagueFinding[]
  summary: string
}

export interface LeagueHabit {
  skill: string
  behavior: string
  evidence_count: number
  confidence: number
}

export interface LeagueTrends {
  games: number
  wins: number
  habits: LeagueHabit[]
  strengths: string[]
  averages: Record<string, number | null>
}

export interface LeagueStatus {
  riot_id: string | null
  platform: string
  api_key_set: boolean
  cached_matches: number
  policy: string
}

export interface MatchupHistory {
  games: number
  wins: number
  avg_gold_diff_14: number | null
  common_issue: string | null
}

export interface PrepCard {
  champion: string
  enemy: string
  role_name: string
  headline: string
  notes: string[]
  options: string[]
  focus: string | null
  on_champion: MatchupHistory | null
  in_matchup: MatchupHistory | null
  knowledge: string[]
}

export interface ReviewSummary {
  text: string
  model: string | null
  cost_usd: number
}

export const ROLES = ['top', 'jungle', 'mid', 'bot', 'support'] as const

/** "CS/min 6.4 · CS@10 52 · gold@14 -1,120 · vision/min 0.57 · KP 36%" */
export function statLine(stats: Record<string, number | null>): string {
  const parts: string[] = []
  const n = (key: string): number | null => (typeof stats[key] === 'number' ? stats[key] : null)
  if (n('cs_per_min') !== null) parts.push(`CS/min ${n('cs_per_min')}`)
  if (n('cs_at_10') !== null) parts.push(`CS@10 ${n('cs_at_10')}`)
  const gd = n('gold_diff_14')
  if (gd !== null) parts.push(`gold@14 ${gd > 0 ? '+' : ''}${gd.toLocaleString('en-US')}`)
  if (n('vision_per_min') !== null) parts.push(`vision/min ${n('vision_per_min')}`)
  const kp = n('kill_participation')
  if (kp !== null) parts.push(`KP ${Math.round(kp * 100)}%`)
  return parts.join(' · ')
}

export function record(h: { games: number; wins: number }): string {
  return `${h.wins}W ${h.games - h.wins}L`
}

export function prepPath(champion: string, enemy: string, role: string): string {
  const q = new URLSearchParams({ champion: champion.trim(), enemy: enemy.trim() })
  if (role) q.set('role', role)
  return `/league/prep?${q.toString()}`
}
