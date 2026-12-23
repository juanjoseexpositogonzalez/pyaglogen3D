'use client'

/**
 * #333 — progressive Df by layers of a known-Df figure.
 *
 * Shows the Sierpiński-carpet box-counting curve: per layer the measured Df
 * next to the analytic Df, the difference as an explicit error, and the fit's
 * R². The curve is drawn (measured vs theoretical) so convergence is visible.
 */
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowLeft } from 'lucide-react'

import { Panel } from '@/components/kit/Panel'
import { Callout } from '@/components/kit/Callout'
import { Num } from '@/components/kit/Num'
import { LoadingScreen } from '@/components/common/LoadingSpinner'
import { Select } from '@/components/ui/select'
import { Label } from '@/components/ui/label'
import { getKnownFiguresProgressive, type KnownFigureProgressive } from '@/lib/api'

export default function KnownFiguresPage({ params }: { params: { id: string } }) {
  const { id } = params
  const [maxLevel, setMaxLevel] = useState(5)
  const [data, setData] = useState<KnownFigureProgressive | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    getKnownFiguresProgressive(id, maxLevel)
      .then((d) => {
        if (!cancelled) {
          setData(d)
          setError(null)
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [id, maxLevel])

  if (loading && !data) return <LoadingScreen message="Loading progressive curve..." />

  return (
    <div className="mx-auto w-full max-w-4xl">
      <Link
        href={`/projects/${id}`}
        className="mb-5 inline-flex items-center gap-2 text-[12px] text-ink-muted hover:text-ink"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to project
      </Link>
      <h1 className="mb-2 text-2xl font-bold text-ink">Progressive Df by layers</h1>
      <p className="mb-6 text-sm text-ink-muted">
        Box counting on a known-Df figure (Sierpiński carpet, Df = ln 8 / ln 3 ≈ 1.8928):
        the measured Df next to the theoretical one, with its error, at each layer.
      </p>

      <div className="mb-4 max-w-xs space-y-1">
        <Label htmlFor="kf-max-level" className="text-xs">
          Layers (max level)
        </Label>
        <Select
          id="kf-max-level"
          aria-label="Layers"
          value={String(maxLevel)}
          onChange={(e) => setMaxLevel(Number(e.target.value))}
          options={[1, 2, 3, 4, 5, 6, 7].map((n) => ({ value: String(n), label: `L = 1..${n}` }))}
        />
      </div>

      {error && <Callout tone="danger" title={error} />}

      {data && (
        <Panel title={`${data.figure} — progressive Df`} hint="measured vs theoretical per layer">
          <table className="mb-6 w-full text-sm" data-testid="progressive-table">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-ink-muted">
                <th className="py-1">Layer</th>
                <th className="py-1">Measured Df</th>
                <th className="py-1">Theoretical Df</th>
                <th className="py-1">Error</th>
                <th className="py-1">R²</th>
              </tr>
            </thead>
            <tbody>
              {data.points.map((p) => (
                <tr key={p.level} data-testid={`row-L${p.level}`}>
                  <td className="py-1">L = {p.level}</td>
                  <td className="py-1"><Num value={p.measured_df} digits={4} /></td>
                  <td className="py-1"><Num value={p.theoretical_df} digits={4} /></td>
                  <td className="py-1"><Num value={p.error} digits={4} /></td>
                  <td className="py-1"><Num value={p.r_squared} digits={3} /></td>
                </tr>
              ))}
            </tbody>
          </table>

          <svg viewBox="0 0 400 160" className="w-full" role="img" aria-label="Measured vs theoretical Df by layer">
            {(() => {
              const pts = data.points
              const minD = Math.min(...pts.map((p) => p.measured_df)) - 0.05
              const maxD = Math.max(...pts.map((p) => p.theoretical_df)) + 0.05
              const x = (i: number) => 30 + (i * 340) / Math.max(1, pts.length - 1)
              const y = (v: number) => 140 - ((v - minD) / (maxD - minD)) * 120
              const measured = pts.map((p, i) => `${x(i)},${y(p.measured_df)}`).join(' ')
              const theory = pts.map((p, i) => `${x(i)},${y(p.theoretical_df)}`).join(' ')
              return (
                <>
                  <polyline points={theory} fill="none" stroke="#888" strokeDasharray="4 3" strokeWidth="1.5" />
                  <polyline points={measured} fill="none" stroke="#0a7" strokeWidth="2" />
                  {pts.map((p, i) => (
                    <circle key={p.level} cx={x(i)} cy={y(p.measured_df)} r="3" fill="#0a7" />
                  ))}
                </>
              )
            })()}
          </svg>
        </Panel>
      )}
    </div>
  )
}
