/**
 * Model picker section for AI provider config cards.
 *
 * Shows either:
 * - Empty state CTA when no models are available
 * - A <select> dropdown populated from available_models
 *   with recommended badge, stale warning, and refresh time
 */
'use client'

import { useState } from 'react'
import type { ModelInfo } from '@/lib/ai-api'
import { buildModelOptions, isModelStale } from '@/lib/model-picker-utils'
import { formatDistanceToNow } from '@/lib/utils'
import { Loader2, RefreshCw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'

export interface ModelPickerSectionProps {
  availableModels: ModelInfo[]
  currentModelName: string
  modelsRefreshedAt: string | null
  onModelChange: (modelId: string) => void
  onRefreshModels: () => Promise<void>
  /** Accessible name for the model combobox, supplied by the host screen.
   *
   * Naming is the host's decision (JD2-B-001): this component renders once
   * per provider, so a constant label here would give every picker on the
   * page the same accessible name. The host passes a per-provider name; when
   * it does not, the control stays unnamed — silence over duplication.
   */
  selectAriaLabel?: string
}

export function ModelPickerSection({
  availableModels,
  currentModelName,
  modelsRefreshedAt,
  onModelChange,
  onRefreshModels,
  selectAriaLabel,
}: ModelPickerSectionProps) {
  const [isRefreshing, setIsRefreshing] = useState(false)
  const options = buildModelOptions(availableModels, currentModelName)
  const stale = isModelStale(availableModels, currentModelName)

  async function handleRefresh() {
    setIsRefreshing(true)
    try {
      await onRefreshModels()
    } finally {
      setIsRefreshing(false)
    }
  }

  // Empty state — no models available
  if (options.length === 0) {
    return (
      <div className="mt-2">
        <p className="text-sm text-warning">
          Test connection to load available models
        </p>
      </div>
    )
  }

  return (
    <div className="mt-2 space-y-2">
      {/* Model select dropdown. The kit Select's wrapper carries no
          width of its own, so a flex row must size it: flex-1 fills the
          row the way the old select's w-full did, and the control keeps
          the kit's default h-10 — the chevron's offset is tuned for it. */}
      <div className="flex items-center gap-2">
        <div className="flex-1 min-w-0">
          <Select
            value={currentModelName}
            onChange={(e) => onModelChange(e.target.value)}
            aria-label={selectAriaLabel}
            options={options.map((opt) => ({
              value: opt.value,
              label: `${opt.isRecommended ? `⭐ ${opt.label}` : opt.label}${
                opt.isStale ? ' (stale)' : ''
              }`,
            }))}
          />
        </div>
        <Button
          type="button"
          variant="outline"
          size="icon"
          onClick={handleRefresh}
          disabled={isRefreshing}
          aria-label="Refresh models"
        >
          {isRefreshing ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
        </Button>
      </div>

      {/* Stale model warning */}
      {stale && (
        <p className="text-xs text-warning">
          Not in latest catalog — consider refreshing
        </p>
      )}

      {/* Refresh timestamp */}
      {modelsRefreshedAt && (
        <p className="text-xs text-ink-faint">
          Refreshed {formatDistanceToNow(modelsRefreshedAt)}
        </p>
      )}
    </div>
  )
}
