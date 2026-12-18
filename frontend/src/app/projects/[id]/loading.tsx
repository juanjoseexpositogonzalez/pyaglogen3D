/**
 * Route-level loading fallback for /projects/[id] (#461).
 *
 * Next 14 App Router commits a soft navigation (and its URL) only once the
 * destination's RSC payload is ready. Without a `loading.tsx` the frame stays
 * frozen for the whole fetch — on a slow device that reads as "the link does
 * not work". This fallback renders the moment the transition starts.
 *
 * The copy is neutral on purpose (JD-A-001): a segment's loading.tsx wraps
 * its child segments too, so nested routes under /projects/[id] share it.
 */
import { LoadingScreen } from '@/components/common/LoadingSpinner'

export default function Loading() {
  return <LoadingScreen message="Loading..." />
}
