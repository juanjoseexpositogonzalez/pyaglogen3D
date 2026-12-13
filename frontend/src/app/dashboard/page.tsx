'use client'

import { useEffect } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useProjects } from '@/hooks/useProjects'
import { useAuth } from '@/contexts/AuthContext'
import { Callout } from '@/components/kit/Callout'
import { EmptyState } from '@/components/kit/EmptyState'
import { MetricCard } from '@/components/kit/MetricCard'
import { Num } from '@/components/kit/Num'
import { PageHeader } from '@/components/kit/PageHeader'
import { Panel } from '@/components/kit/Panel'
import { Button } from '@/components/ui/button'
import { LoadingScreen } from '@/components/common/LoadingSpinner'
import { FolderOpen, Plus, Atom, ImageIcon } from 'lucide-react'

export default function DashboardPage() {
  const router = useRouter()
  const { isAuthenticated, isLoading: authLoading, sessionFailed, refreshUser, isSigningOut } = useAuth()
  const { data, isLoading, error } = useProjects()

  useEffect(() => {
    // Issue 162: a failed restore (5xx, network drop) is not a sign-out — the
    // session's credentials are intact; expelling the user onto the sign-in
    // screen for a server hiccup was the defect. Only a genuinely ended
    // session redirects.
    // Issue 426, round 2 (JD-B-001): a deliberate sign-out already carries
    // its landing URL (with the revocation-failed param when the
    // server could not confirm) — this guard's clean push would
    // supersede it on the same wipe commit.
    if (!authLoading && !isAuthenticated && !sessionFailed && !isSigningOut) {
      router.push('/auth/login')
    }
  }, [authLoading, isAuthenticated, sessionFailed, isSigningOut, router])

  if (authLoading) {
    return <LoadingScreen message="Checking authentication..." />
  }

  if (sessionFailed && !isAuthenticated) {
    // The session is intact; the server could not be reached to prove it.
    // The way forward is a retry, not the sign-in screen (issue 162).
    return (
      <Callout
        tone="danger"
        title="Your session could not be confirmed"
        action={
          <Button variant="outline" onClick={() => void refreshUser()}>
            Try again
          </Button>
        }
      >
        The server could not be reached, or answered with an error. Your
        session is still here — a retry may bring it back.
      </Callout>
    )
  }

  // Don't render dashboard content if not authenticated
  if (!isAuthenticated) {
    return <LoadingScreen message="Redirecting to login..." />
  }

  const projects = data?.results ?? []
  const totalSimulations = projects.reduce((acc, p) => acc + p.simulation_count, 0)
  const totalAnalyses = projects.reduce((acc, p) => acc + p.analysis_count, 0)

  return (
    <div className="space-y-8">
      <PageHeader
        title="Dashboard"
        description="Overview of your simulation projects"
        actions={
          <Link href="/projects/new">
            <Button>
              <Plus className="mr-2 h-4 w-4" />
              New Project
            </Button>
          </Link>
        }
      />

      {isLoading && <LoadingScreen message="Loading projects..." />}

      {!isLoading && error && (
        <Callout tone="danger" title="Projects could not be loaded">
          Try again. If it keeps failing, check that the backend is running.
        </Callout>
      )}

      {!isLoading && !error && (
        <>
          <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
            {/* `digits={0}`: these are counts. MetricCard formats with three
                decimals by default, which turns 2 projects into "2.000". */}
            <MetricCard
              kind="exact"
              label="Total Projects"
              value={projects.length}
              digits={0}
              tone="teal"
            />
            <MetricCard
              kind="exact"
              label="Total Simulations"
              value={totalSimulations}
              digits={0}
              tone="violet"
            />
            <MetricCard
              kind="exact"
              label="Total Analyses"
              value={totalAnalyses}
              digits={0}
              tone="gold"
            />
          </div>

          <section className="space-y-4">
            <h2 className="text-xl font-semibold">Recent Projects</h2>

            {projects.length === 0 ? (
              <EmptyState
                headingLevel={3}
                icon={FolderOpen}
                title="No projects yet"
                description="Create your first project to start running simulations"
                action={
                  <Link href="/projects/new">
                    <Button>
                      <Plus className="mr-2 h-4 w-4" />
                      Create Project
                    </Button>
                  </Link>
                }
              />
            ) : (
              <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
                {projects.slice(0, 6).map((project) => (
                  <Link key={project.id} href={`/projects/${project.id}`} className="group">
                    <Panel
                      title={project.name}
                      className="h-full cursor-pointer transition-colors group-hover:border-brand"
                    >
                      {/* Kept in the body rather than in `hint`: descriptions
                          are unbounded text, and `hint` renders one unclamped
                          line, so a long one stretches the whole grid row. */}
                      {project.description && (
                        <p className="hint mb-3 line-clamp-2">{project.description}</p>
                      )}
                      {/* Counts sit beside their icon and their word, never
                          fused into one string: the figure has to stay
                          comparable down a column of cards. */}
                      <div className="flex flex-wrap items-start gap-x-4 gap-y-1 text-ink-muted">
                        <span className="flex items-center gap-1.5">
                          <Atom className="h-4 w-4" aria-hidden="true" />
                          <Num value={project.simulation_count} digits={0} size="sm" />
                          <span className="text-[11px]">simulations</span>
                        </span>
                        <span className="flex items-center gap-1.5">
                          <ImageIcon className="h-4 w-4" aria-hidden="true" />
                          <Num value={project.analysis_count} digits={0} size="sm" />
                          <span className="text-[11px]">analyses</span>
                        </span>
                      </div>
                    </Panel>
                  </Link>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
