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
}

export function ModelPickerSection({
  availableModels,
  currentModelName,
  modelsRefreshedAt,
  onModelChange,
  onRefreshModels,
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
      {/* Model select dropdown */}
      <div className="flex items-center gap-2">
        <Select
          value={currentModelName}
          onChange={(e) => onModelChange(e.target.value)}
          className="h-9"
          aria-label="Model"
          options={options.map((opt) => ({
            value: opt.value,
            label: `${opt.isRecommended ? `⭐ ${opt.label}` : opt.label}${
              opt.isStale ? ' (stale)' : ''
            }`,
          }))}
        />
        <Button
          type="button"
          variant="outline"
          size="icon"
          onClick={handleRefresh}
          disabled={isRefreshing}
          aria-label="Refresh models"
          className="h-9 w-9"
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
