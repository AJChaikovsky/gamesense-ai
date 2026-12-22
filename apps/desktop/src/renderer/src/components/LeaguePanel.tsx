import { ChevronDown, ChevronRight, RefreshCw, Sparkles, Swords } from 'lucide-react'
import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from 'react'
import {
  type LeagueReview,
  type LeagueStatus,
  type LeagueTrends,
  type PrepCard,
  ROLES,
  type ReviewSummary,
  prepPath,
  record,
  statLine
} from '../lib/league'
import { cn } from '../lib/utils'

async function call<T>(method: 'GET' | 'POST', path: string): Promise<T> {
  const res = await window.gamesense.engineRequest<T>(method, path)
  if (!res.ok || res.data === null) throw new Error(res.error ?? `HTTP ${res.status}`)
  return res.data
}

function ReviewCard({ review }: { review: LeagueReview }): ReactNode {
  const [open, setOpen] = useState(false)
  const [ai, setAi] = useState<ReviewSummary>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [all, setAll] = useState(false)
  const improve = review.findings.filter((f) => f.kind === 'improve')
  const strengths = review.findings.filter((f) => f.kind === 'strength')

  const summarise = async (): Promise<void> => {
    setBusy(true)
    setError(undefined)
    try {
      setAi(await call<ReviewSummary>('POST', `/league/reviews/${review.match_id}/summary?writer=openai`))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="py-3 text-sm">
      <button type="button" onClick={() => setOpen(!open)} className="flex w-full items-start gap-2 text-left">
        {open ? <ChevronDown className="mt-0.5 size-4 shrink-0" /> : <ChevronRight className="mt-0.5 size-4 shrink-0" />}
        <span className="flex-1">
          <span className={cn('font-semibold', review.win ? 'text-ok' : 'text-danger')}>
            {review.win ? 'Win' : 'Loss'}
          </span>{' '}
          <span className="font-medium">
            {review.champion} {review.role_name}
            {review.opponent ? ` vs ${review.opponent}` : ''}
          </span>
          <span className="text-muted">
            {' '}
            · {review.kda} · {Math.round(review.duration_min)} min · patch {review.patch}
          </span>
          <span className="mt-0.5 block text-xs text-muted">{statLine(review.stats)}</span>
          {improve[0] && <span className="mt-1 block">Focus: {improve[0].headline}</span>}
        </span>
      </button>
      {open && (
        <div className="mt-2 space-y-3 pl-6">
          <p className="text-muted">{ai ? ai.text : review.summary}</p>
          <div className="flex items-center gap-3 text-xs text-muted">
            <button
              type="button"
              onClick={() => void summarise()}
              disabled={busy}
              className="flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 hover:bg-border disabled:opacity-40"
            >
              <Sparkles className="size-3.5" />
              {busy ? 'Writing…' : 'AI summary'}
            </button>
            {ai && (
              <span>
                {ai.model} · ${ai.cost_usd.toFixed(4)}
              </span>
            )}
            {error && <span className="text-danger">{error}</span>}
          </div>
          {improve.slice(0, all ? undefined : 3).map((f) => (
            <div key={f.id}>
              <p className="font-medium">{f.headline}</p>
              {f.evidence.length > 0 && <p className="text-xs text-muted">{f.evidence.join(' · ')}</p>}
              <ul className="mt-1 list-disc pl-5 text-muted">
                {f.options.map((o) => (
                  <li key={o}>{o}</li>
                ))}
              </ul>
            </div>
          ))}
          {improve.length > 3 && (
            <button type="button" onClick={() => setAll(!all)} className="text-xs text-muted underline">
              {all ? 'Show the top 3' : `Show ${improve.length - 3} more`}
            </button>
          )}
          {strengths.length > 0 && (
            <p className="text-ok">Strengths: {strengths.map((f) => f.headline).join(' · ')}</p>
          )}
        </div>
      )}
    </li>
  )
}

function PrepForm(): ReactNode {
  const [champion, setChampion] = useState('')
  const [enemy, setEnemy] = useState('')
  const [role, setRole] = useState('')
  const [card, setCard] = useState<PrepCard>()
  const [error, setError] = useState<string>()

  const submit = async (e: FormEvent): Promise<void> => {
    e.preventDefault()
    if (!champion.trim() || !enemy.trim()) return
    setError(undefined)
    try {
      setCard(await call<PrepCard>('GET', prepPath(champion, enemy, role)))
    } catch (err) {
      setError(String(err))
    }
  }

  const input = 'rounded-lg border border-border bg-transparent px-2.5 py-1.5 text-sm'
  return (
    <div>
      <form onSubmit={(e) => void submit(e)} className="flex flex-wrap items-center gap-2">
        <input className={input} placeholder="Your champion" value={champion} onChange={(e) => setChampion(e.target.value)} />
        <span className="text-muted">vs</span>
        <input className={input} placeholder="Lane opponent" value={enemy} onChange={(e) => setEnemy(e.target.value)} />
        <select className={input} value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">Role</option>
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
        <button type="submit" className="flex items-center gap-1.5 rounded-full border border-border px-3 py-1.5 text-sm hover:bg-border">
          <Swords className="size-4" /> Prep
        </button>
      </form>
      {error && <p className="mt-2 text-sm text-danger">{error}</p>}
      {card && (
        <div className="mt-3 space-y-2 text-sm">
          <p className="font-medium">{card.headline}</p>
          {card.notes.map((n) => (
            <p key={n} className="text-muted">
              {n}
            </p>
          ))}
          {card.options.length > 0 && (
            <ul className="list-disc pl-5">
              {card.options.map((o) => (
                <li key={o}>{o}</li>
              ))}
            </ul>
          )}
          {card.focus && <p>Your focus this game: {card.focus}</p>}
          {card.on_champion && (
            <p className="text-xs text-muted">
              On {card.champion}: {record(card.on_champion)} in your reviewed games
            </p>
          )}
          {card.in_matchup && (
            <p className="text-xs text-muted">
              Against {card.enemy}: {record(card.in_matchup)}
              {card.in_matchup.common_issue ? ` · most common issue: ${card.in_matchup.common_issue}` : ''}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

/** League of Legends: post-game reviews and pre-game prep. No live tips (Riot policy). */
export function LeaguePanel({ engineReady }: { engineReady: boolean }): ReactNode {
  const [status, setStatus] = useState<LeagueStatus>()
  const [reviews, setReviews] = useState<LeagueReview[]>([])
  const [trends, setTrends] = useState<LeagueTrends>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()

  const load = useCallback(async (): Promise<void> => {
    const s = await call<LeagueStatus>('GET', '/league/status')
    setStatus(s)
    if (s.riot_id) {
      const data = await call<{ reviews: LeagueReview[]; trends: LeagueTrends }>('GET', '/league/reviews?limit=10')
      setReviews(data.reviews)
      setTrends(data.trends)
    }
  }, [])

  useEffect(() => {
    if (engineReady) load().catch((err: unknown) => setError(String(err)))
  }, [engineReady, load])

  const refresh = async (): Promise<void> => {
    setBusy(true)
    setError(undefined)
    try {
      await call('POST', '/league/refresh?count=10')
      await load()
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const canRefresh = Boolean(status?.riot_id && status.api_key_set)
  return (
    <section className="rounded-xl border border-border bg-surface p-4">
      <div className="flex items-center justify-between gap-4">
        <h2 className="text-sm font-medium text-muted">League of Legends</h2>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={!canRefresh || busy}
          title={canRefresh ? 'Download your latest ranked games' : 'Set GAMESENSE_RIOT_ID and RIOT_API_KEY in .env'}
          className="flex items-center gap-1.5 rounded-full border border-border px-3 py-1.5 text-sm hover:bg-border disabled:opacity-40"
        >
          <RefreshCw className={cn('size-4', busy && 'animate-spin')} />
          Refresh matches
        </button>
      </div>
      <p className="mt-1 text-xs text-muted">
        {status ? `${status.policy} ` : ''}
        {status?.riot_id
          ? `${status.riot_id} (${status.platform}) · ${status.cached_matches} cached games`
          : 'Set GAMESENSE_RIOT_ID and RIOT_API_KEY in .env to review your games.'}
      </p>
      {error && <p className="mt-2 text-sm text-danger">{error}</p>}

      {trends && trends.games > 0 && (
        <div className="mt-3 rounded-lg border border-border p-3 text-sm">
          <p className="font-medium">
            Last {trends.games} games: {record(trends)}
          </p>
          {trends.habits.slice(0, 3).map((h) => (
            <p key={h.behavior} className="text-warn">
              {h.behavior} ({h.evidence_count} of {trends.games})
            </p>
          ))}
          {trends.habits.length > 3 && (
            <p className="text-xs text-muted">and {trends.habits.length - 3} smaller habits</p>
          )}
          {trends.strengths.map((s) => (
            <p key={s} className="text-ok">
              {s}
            </p>
          ))}
        </div>
      )}

      {reviews.length > 0 && (
        <ul className="mt-2 divide-y divide-border">
          {reviews.map((r) => (
            <ReviewCard key={r.match_id} review={r} />
          ))}
        </ul>
      )}

      <h3 className="mt-4 text-sm font-medium text-muted">Matchup prep</h3>
      <div className="mt-2">
        <PrepForm />
      </div>
    </section>
  )
}
