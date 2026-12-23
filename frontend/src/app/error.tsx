'use client'

/**
 * The route-level error boundary (App Router).
 *
 * Until this file existed the app had no error boundary anywhere: no
 * `error.tsx`, no `global-error.tsx`, no `componentDidCatch`. A render crash
 * unmounted the tree and left a frozen or blank screen carrying no message,
 * no reason and no way out — a failure that says nothing to the user and
 * nothing to whoever has to diagnose it. That silence already cost a wrong
 * diagnosis: a blank batch page was blamed on a stale cache and came back
 * after a clean deploy, because the real error was never shown to anyone.
 *
 * What it does NOT do: fix the crash, or pretend the screen still works. It
 * states what failed, keeps the reason beside it, and offers the two ways out
 * that do not depend on the broken route — retry the segment, or leave it.
 *
 * `digest` is Next's identifier for an error thrown on the server: the real
 * message stays in the server log, and this hash is the only thing the user
 * can quote in a report. It is shown for exactly that reason.
 */
import Link from 'next/link'
import { useEffect } from 'react'

import { Button, buttonVariants } from '@/components/ui/button'
import { Callout } from '@/components/kit/Callout'

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    // The browser console is where a reader looks first, and a boundary that
    // swallows the stack is the silence this file exists to end.
    console.error('Unhandled error rendering this page:', error)
  }, [error])

  const reason = error.message?.trim()

  return (
    <div className="mx-auto w-full max-w-3xl py-10">
      <Callout
        tone="danger"
        title="Something went wrong on this page."
        action={
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => reset()}>
              Try again
            </Button>
            <Link href="/dashboard" className={buttonVariants({ variant: 'ghost' })}>
              Back to dashboard
            </Link>
          </div>
        }
      >
        <p className="m-0">
          The page could not finish rendering. Nothing you did caused this, and
          nothing was lost: retrying re-runs just this part of the screen.
        </p>
        <p className="mt-2 m-0 font-mono text-[11px] break-words">
          {reason || 'No further detail was reported by the browser.'}
        </p>
        {error.digest && (
          <p className="mt-1 m-0 text-[11px] text-ink-muted">
            Reference for a bug report: <span className="font-mono">{error.digest}</span>
          </p>
        )}
      </Callout>
    </div>
  )
}
