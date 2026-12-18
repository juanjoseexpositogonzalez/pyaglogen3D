/**
 * Route-level loading fallback for /projects (#461, JD-B-001).
 *
 * The "Back to Projects" breadcrumbs land here; without a fallback the soft
 * navigation shows nothing until the RSC payload arrives (the #461 symptom).
 */
import { LoadingScreen } from '@/components/common/LoadingSpinner'

export default function Loading() {
  return <LoadingScreen message="Loading..." />
}
