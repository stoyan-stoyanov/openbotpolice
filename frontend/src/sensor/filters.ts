import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { Category, Finding } from "@/lib/types";

/** A session page's filters: a category, and how recent. */
export type Filters = { category: Category | "all"; days: 0 | 1 | 7 };
export const DEFAULTS: Filters = { category: "all", days: 0 };
const DAY_MS = 86_400_000;

/** The session page's filters, kept between launches; and the search, which isn't. */
export const useFilters = create<
  Filters & { query: string; set: (changes: Partial<Filters & { query: string }>) => void; clear: () => void }
>()(
  persist(
    (set) => ({
      ...DEFAULTS,
      query: "",
      set: (changes) => set(changes),
      clear: () => set({ ...DEFAULTS }),
    }),
    {
      name: "sensor.issue-filters",
      partialize: ({ category, days }) => ({ category, days }),
    },
  ),
);

/** Whether anything is filtered out, so the page can offer to clear it. */
export function filtered(filters: Filters): boolean {
  return filters.category !== DEFAULTS.category || filters.days !== DEFAULTS.days;
}

/** Whether an issue is one the session page's filters keep. */
export function kept(finding: Finding, filters: Filters, now = Date.now()): boolean {
  if (filters.category !== "all" && finding.category !== filters.category) return false;
  if (!filters.days) return true;
  // Today is since midnight; a week, the last seven days.
  const since = filters.days === 1 ? new Date(now).setHours(0, 0, 0, 0) : now - filters.days * DAY_MS;
  return new Date(finding.created_at).getTime() >= since;
}
