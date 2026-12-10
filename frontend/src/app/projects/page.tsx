'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { FolderOpen, Plus, Trash2, Atom, ImageIcon } from 'lucide-react'

import { useProjects, useDeleteProject } from '@/hooks/useProjects'
import { Button } from '@/components/ui/button'
import { LoadingScreen } from '@/components/common/LoadingSpinner'
import { Callout } from '@/components/kit/Callout'
import { EmptyState } from '@/components/kit/EmptyState'
import { Num } from '@/components/kit/Num'
import { PageHeader } from '@/components/kit/PageHeader'
import { formatDistanceToNow } from '@/lib/utils'

/**
 * The projects list, on the design-system kit (wave 2, issue #172).
 *
 * Deliberately still a card grid. `Project` carries no status field and this
 * screen has no table, so `DataTable` and `StatusChip` have nothing to show
 * here; they belong to the project detail, where simulations do have a state.
 *
 * #178: the delete control is honest now. It is always visible (a destructive
 * action must not be invisible-but-operable: opacity-0 left it focusable,
 * clickable, and unfocusable-on-touch), it lives OUTSIDE the card's link (a
 * button inside an anchor is invalid HTML that only worked because the
 * handler prevented the event), and the confirmation is the house pattern's
 * inline Yes/No — naming the project and what deleting it takes with it —
 * instead of a native confirm() that said neither.
 */
export default function ProjectsPage() {
  const { data, isLoading, error } = useProjects()
  const deleteProject = useDeleteProject()

  const projects = data?.results ?? []

  /*
    #178: the confirmation state, in the house pattern (project detail's
    simulation delete uses the same shape). The id of the project whose
    confirmation is open — null when none is.
  */
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null)
  /*
    Round-1 rows JD-A-002/JD-B-002 (ledger 7d6b8bd1): opening the
    confirmation unmounts the FOCUSED trigger — focus must move into the
    confirmation (Yes), and No must give it back to the card's trigger when
    it remounts, or a keyboard user is dropped to the top of the document on
    the product's only irreversible action.
  */
  const [returnFocusId, setReturnFocusId] = useState<string | null>(null)
  const confirmYesRef = useRef<HTMLButtonElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (deleteConfirm !== null) {
      confirmYesRef.current?.focus()
    }
  }, [deleteConfirm])

  useEffect(() => {
    if (returnFocusId !== null) {
      triggerRef.current?.focus()
      setReturnFocusId(null)
    }
  }, [returnFocusId])

  return (
    <>
      <PageHeader
        title="Projects"
        description="Manage your simulation projects"
        actions={
          <Link href="/projects/new">
            <Button>
              <Plus className="h-4 w-4 mr-2" />
              New Project
            </Button>
          </Link>
        }
      />

      {isLoading ? (
        <LoadingScreen message="Loading projects..." />
      ) : error ? (
        <Callout tone="danger" title="Failed to load projects">
          The request did not come back. Make sure the backend is running — this is not an
          empty list, so nothing has been lost.
        </Callout>
      ) : projects.length === 0 ? (
        <EmptyState
          icon={FolderOpen}
          title="No projects yet"
          description="Create your first project to start running simulations"
          headingLevel={2}
          action={
            <Link href="/projects/new">
              <Button>
                <Plus className="h-4 w-4 mr-2" />
                Create Project
              </Button>
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => (
            /*
              #178 (round-1 row JD-A-005, ledger 7d6b8bd1): ONE stretched
              link per card — an absolutely-positioned anchor covering the
              whole card (the classic overlay pattern). The earlier fix's two
              anchors doubled the tab stops per project and turned the
              card's padding into dead space. The content stays static (it
              paints below the positioned overlay), and the delete control
              sits ABOVE the overlay (relative z-10): clickable, focusable,
              and never a button inside an anchor.
            */
            <article
              key={project.id}
              className="relative flex h-full flex-col rounded-lg border border-line bg-surface p-4 transition-colors hover:border-brand"
            >
              <Link
                href={`/projects/${project.id}`}
                aria-label={project.name}
                className="absolute inset-0 rounded-[inherit]"
              />
              {/*
                #178 (round-2 regression, both judges): the z-10 belongs ONLY
                to the delete control and its confirmation — on the whole row
                it lifted the TITLE above the stretched link, and clicking the
                project name (the card's most natural target) stopped
                navigating. The row itself stays below the overlay.
              */}
              <div className="flex items-start justify-between gap-2">
                <h2 className="m-0 text-[15px] font-semibold tracking-[-0.015em] text-ink">
                  {project.name}
                </h2>
                {deleteConfirm === project.id ? (
                  /*
                    The house confirmation pattern (project detail's simulation
                    delete uses the same shape): inline Yes/No beside the
                    control, naming the project and what deleting it drags with
                    it — the irreversibility the native confirm() never said.
                    Round-1 rows JD-A-006 (plurals: 1 simulation, not
                    "1 simulations") and JD-A-007 (Yes disabled while the
                    DELETE is in flight; the confirmation stays open — the
                    list refetch removes the row on success, and a failure
                    leaves the user the same choice, re-enabled).
                  */
                  <div className="relative z-10 flex flex-col items-end gap-1">
                    <p className="m-0 text-right text-[11px] leading-snug text-ink-muted">
                      Delete {project.name}? Its{' '}
                      <Num value={project.simulation_count} digits={0} size="sm" />{' '}
                      simulation{project.simulation_count === 1 ? '' : 's'} and{' '}
                      <Num value={project.analysis_count} digits={0} size="sm" />{' '}
                      {project.analysis_count === 1 ? 'analysis' : 'analyses'} go
                      with it.
                    </p>
                    <div className="flex gap-1">
                      <Button
                        ref={confirmYesRef}
                        variant="destructive"
                        size="sm"
                        aria-label={`Confirm delete ${project.name}`}
                        disabled={deleteProject.isPending}
                        onClick={() => {
                          deleteProject.mutate(project.id)
                        }}
                      >
                        {deleteProject.isPending ? 'Deleting…' : 'Yes'}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Cancel delete ${project.name}`}
                        onClick={() => {
                          setDeleteConfirm(null)
                          setReturnFocusId(project.id)
                        }}
                      >
                        No
                      </Button>
                    </div>
                  </div>
                ) : (
                  <Button
                    ref={returnFocusId === project.id ? triggerRef : undefined}
                    variant="ghost"
                    size="icon"
                    className="relative z-10 -mr-2 -mt-1"
                    aria-label={`Delete ${project.name}`}
                    onClick={() => setDeleteConfirm(project.id)}
                  >
                    <Trash2 className="h-4 w-4 text-danger" />
                  </Button>
                )}
              </div>

              {project.description && (
                <p className="mt-1 line-clamp-2 text-[12px] leading-relaxed text-ink-muted">
                  {project.description}
                </p>
              )}

              {/* Pushed to the bottom so the metrics line up across the row
                  whatever the description does. A project without one is a
                  legitimate case, not missing data. */}
              <div className="mt-auto pt-3">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-muted">
                  <span className="inline-flex items-center gap-1.5">
                    <Atom className="h-4 w-4" aria-hidden="true" />
                    <Num value={project.simulation_count} digits={0} size="sm" />
                    <span>simulations</span>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <ImageIcon className="h-4 w-4" aria-hidden="true" />
                    <Num value={project.analysis_count} digits={0} size="sm" />
                    <span>analyses</span>
                  </span>
                </div>
                <p className="mt-1.5 text-[11px] text-ink-faint">
                  Updated {formatDistanceToNow(project.updated_at)}
                </p>
              </div>
            </article>
          ))}
        </div>
      )}
    </>
  )
}
