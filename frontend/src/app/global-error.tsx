'use client'

/**
 * The last-resort error boundary.
 *
 * `error.tsx` is rendered INSIDE the root layout, so it cannot catch a crash
 * of the layout itself (providers, theme bootstrap, the shell). When that
 * happens Next renders this file instead of the whole document — which is why
 * it must bring its own `<html>` and `<body>`, and why it cannot use the kit:
 * the tree that would have provided it is the tree that failed.
 *
 * Hence the inline styles. They are not a style choice; a class name here
 * would depend on the stylesheet of a document that never rendered.
 */
import { useEffect } from 'react'

export default function GlobalErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    console.error('Unhandled error in the root layout:', error)
  }, [error])

  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: '#0b1220',
          color: '#e5e7eb',
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          padding: '24px',
        }}
      >
        <div role="alert" style={{ maxWidth: '560px' }}>
          <h1 style={{ fontSize: '18px', margin: '0 0 8px' }}>
            Something went wrong.
          </h1>
          <p style={{ fontSize: '13px', lineHeight: 1.6, margin: '0 0 12px' }}>
            The application could not start this page. Your data is not
            affected; retrying reloads the application.
          </p>
          <p
            style={{
              fontFamily: 'ui-monospace, monospace',
              fontSize: '11px',
              wordBreak: 'break-word',
              margin: '0 0 16px',
              opacity: 0.85,
            }}
          >
            {error.message?.trim() || 'No further detail was reported by the browser.'}
            {error.digest ? ` (reference: ${error.digest})` : ''}
          </p>
          <button
            onClick={() => reset()}
            style={{
              fontSize: '13px',
              padding: '8px 14px',
              borderRadius: '6px',
              border: '1px solid #374151',
              background: 'transparent',
              color: 'inherit',
              cursor: 'pointer',
            }}
          >
            Try again
          </button>
        </div>
      </body>
    </html>
  )
}
