import { describe, expect, it } from 'vitest'
import { allowedEnginePath } from '../../../shared/bridge'
import { prepPath, record, statLine } from './league'

describe('league helpers', () => {
  it('formats the stat line and skips missing numbers', () => {
    expect(
      statLine({
        cs_per_min: 6.4,
        cs_at_10: 52,
        gold_diff_14: -1120,
        vision_per_min: 0.57,
        kill_participation: 0.36
      })
    ).toBe('CS/min 6.4 · CS@10 52 · gold@14 -1,120 · vision/min 0.57 · KP 36%')
    expect(statLine({ cs_per_min: 8, gold_diff_14: 900, cs_at_10: null })).toBe(
      'CS/min 8 · gold@14 +900'
    )
  })

  it('builds prep paths and records', () => {
    expect(prepPath(' Kai\'Sa ', 'Zed', 'bot')).toBe("/league/prep?champion=Kai%27Sa&enemy=Zed&role=bot")
    expect(prepPath('Ahri', 'Zed', '')).toBe('/league/prep?champion=Ahri&enemy=Zed')
    expect(record({ games: 5, wins: 3 })).toBe('3W 2L')
  })

  it('only lets the renderer reach League routes', () => {
    expect(allowedEnginePath('/league/reviews?limit=5')).toBe(true)
    expect(allowedEnginePath('/health')).toBe(false)
    expect(allowedEnginePath('/league/../health')).toBe(false)
    expect(allowedEnginePath(42)).toBe(false)
  })
})
