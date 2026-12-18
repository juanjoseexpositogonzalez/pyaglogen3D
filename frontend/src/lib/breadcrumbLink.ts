/**
 * Shared class recipe for the "Back to ..." breadcrumb links (#461).
 *
 * A 42px touch target (py-3) on a 12px text link: `-mt-3` cancels the top
 * padding and `pb-3` (12px) + `mb-2` (8px) equals the old `mb-5` (20px), so the
 * text and the vertical rhythm keep their exact position; `-mx-2` cancels the
 * horizontal padding. `hover:bg-accent` gives the enlarged box a perceivable
 * affordance (hover/active states on touch).
 */
export const BREADCRUMB_LINK_CLASS =
  '-mt-3 mb-2 -mx-2 inline-flex items-center gap-2 rounded px-2 py-3 text-[12px] text-ink-muted transition-colors hover:bg-accent hover:text-ink'
