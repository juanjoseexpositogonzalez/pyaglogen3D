"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { X } from "lucide-react";

import { Callout } from "@/components/kit/Callout";

/**
 * Banner informing users about the Rg unit-convention correction for legacy
 * simulations. Renders only when the stored parameters schema is v1 or null
 * (i.e. pre-migration data). v2 simulations never see it — callers must pass
 * `"v1" | null` only, which is enforced by the prop type.
 *
 * Dismissal is persisted in `localStorage` under a per-user key so the banner
 * stays dismissed across sessions and simulations for the same user.
 *
 * #189: the presentation is the kit Callout's `info` tone. The banner was the
 * last surface painting in literal blues (border-blue-200 bg-blue-50
 * dark:border-blue-800 dark:bg-blue-950/30 — two blues that are neither the
 * brand nor the info of the theme, with dark-mode contrast hand-tuned instead
 * of coming from the surface token). The Callout brings the tokens, the icon,
 * the title and the role; the aria semantics shift from a generic alert to a
 * note, which is what an informational banner always was.
 *
 * The dismissal state stays in THIS component: one dismissible banner has one
 * consumer, and a reusable dismissal piece with no second consumer is
 * speculative — extract it when the next dismissible notice actually appears.
 */

interface UnitConventionBannerProps {
  simulationId: string;
  schemaVersion: "v1" | null;
  userId: string;
  onDismiss?: () => void;
}

const DISMISS_KEY_PREFIX = "dismissed-banner:unit-convention:";

function dismissKey(userId: string): string {
  return DISMISS_KEY_PREFIX + userId;
}

export function UnitConventionBanner({
  schemaVersion: _schemaVersion,
  userId,
  onDismiss,
}: UnitConventionBannerProps) {
  // Start hidden to avoid a flash before the localStorage check runs on the
  // client; SSR renders nothing. The effect below flips to visible when the
  // user has not previously dismissed the banner.
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const flag = window.localStorage.getItem(dismissKey(userId));
      setVisible(flag !== "true");
    } catch {
      // localStorage access may throw (Safari private mode, etc.). Fall back
      // to rendering the banner — explicit dismissal will retry the write.
      setVisible(true);
    }
  }, [userId]);

  if (!visible) return null;

  const handleDismiss = () => {
    if (typeof window !== "undefined") {
      try {
        window.localStorage.setItem(dismissKey(userId), "true");
      } catch {
        // Ignore write failures; the banner will reappear on next render
        // which is acceptable fallback behaviour.
      }
    }
    setVisible(false);
    onDismiss?.();
  };

  return (
    <Callout
      tone="info"
      title="Unit convention updated"
      className="mb-6"
      action={
        <div className="flex items-center gap-4">
          <Link
            href="/docs/unit-convention"
            className="text-[12px] font-medium text-ink underline hover:text-ink"
          >
            Learn more
          </Link>
          <button
            type="button"
            onClick={handleDismiss}
            aria-label="Dismiss banner"
            className="rounded p-1 text-ink-muted hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      }
    >
      Rg values previously displayed were 2× the correct nm value; display is
      now corrected. Stored data unchanged.
    </Callout>
  );
}
