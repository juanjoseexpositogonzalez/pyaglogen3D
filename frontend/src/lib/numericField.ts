import { useState } from 'react'
import type { ChangeEvent } from 'react'

/**
 * #517 (S4): numeric fields that can be left empty while typing.
 *
 * The forms used to write `parseInt(e.target.value) || 200`, so clearing a box to
 * type a new number put the default straight back (and a typed `0` became the
 * default too). The box now keeps what the reader typed; the stored number moves
 * only when the text is a valid in-range number, and an empty or out-of-range box
 * blocks the submit with a message next to the field.
 */

export interface NumericRule {
  min?: number
  max?: number
  integer?: boolean
}

/** What is wrong with the text in a box, or `null` when it is a valid number. */
export function numericFieldError(raw: string, rule: NumericRule = {}): string | null {
  const text = raw.trim()
  if (text === '') return 'Required'
  const n = Number(text)
  if (!Number.isFinite(n)) return 'Must be a number'
  if (rule.integer && !Number.isInteger(n)) return 'Must be a whole number'
  const below = rule.min !== undefined && n < rule.min
  const above = rule.max !== undefined && n > rule.max
  if (!below && !above) return null
  if (rule.min !== undefined && rule.max !== undefined) {
    return `Must be between ${rule.min} and ${rule.max}`
  }
  return rule.min !== undefined ? `Must be at least ${rule.min}` : `Must be at most ${rule.max}`
}

/** One field as the form declares it: its key, the stored number, and its rule. */
export interface NumericFieldSpec {
  key: string
  current: number
  rule: NumericRule
}

interface Draft {
  raw: string
  /** The stored number the draft was typed against; a different one means it moved. */
  base: number
}

/**
 * Text drafts for a form's numeric boxes.
 *
 * A draft is kept only while the stored number is still the one it was typed
 * against: when the form sets the number itself (an algorithm switch, a preset, a
 * derived value) the box shows that number again instead of a stale draft.
 */
export function useNumericFields() {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [revealed, setRevealed] = useState<Record<string, boolean>>({})

  const rawOf = (key: string, current: number): string => {
    const draft = drafts[key]
    return draft !== undefined && Object.is(draft.base, current) ? draft.raw : String(current)
  }

  /** The message to show next to a field: only after it was left or submitted. */
  const error = ({ key, current, rule }: NumericFieldSpec): string | null =>
    revealed[key] ? numericFieldError(rawOf(key, current), rule) : null

  /** Props for the `<Input>`; `onValid` receives the number when the text is valid. */
  const inputProps = (spec: NumericFieldSpec, onValid: (value: number) => void) => {
    const shown = error(spec)
    return {
      value: rawOf(spec.key, spec.current),
      onChange: (e: ChangeEvent<HTMLInputElement>) => {
        const raw = e.target.value
        let base = spec.current
        if (numericFieldError(raw, spec.rule) === null) {
          base = Number(raw.trim())
          onValid(base)
        }
        setDrafts((prev) => ({ ...prev, [spec.key]: { raw, base } }))
      },
      onBlur: () => setRevealed((prev) => ({ ...prev, [spec.key]: true })),
      // Inside a `<form>`, the browser's own constraint check (`min`/`max`) can
      // stop the submit before the form's handler runs; the message still shows.
      onInvalid: () => setRevealed((prev) => ({ ...prev, [spec.key]: true })),
      'aria-invalid': shown ? (true as const) : undefined,
      'aria-describedby': shown ? `${spec.key}-error` : undefined,
    }
  }

  /**
   * Reveal every field's message and say whether all of them hold a valid number.
   * The caller passes only the fields the form currently shows.
   */
  const validate = (specs: NumericFieldSpec[]): boolean => {
    setRevealed((prev) => {
      const next = { ...prev }
      for (const spec of specs) next[spec.key] = true
      return next
    })
    return specs.every((spec) => numericFieldError(rawOf(spec.key, spec.current), spec.rule) === null)
  }

  /**
   * Drop the drafts of the fields the form just set by itself (a preset, an
   * algorithm switch). The base check cannot tell such a set from the number the
   * draft was typed against when both are equal, so the caller says it.
   */
  const discard = (...keys: string[]) => {
    setDrafts((prev) => {
      const next = { ...prev }
      for (const key of keys) delete next[key]
      return next
    })
  }

  return { inputProps, error, validate, discard }
}
