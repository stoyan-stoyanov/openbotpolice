import {
  Bug,
  FlaskConicalOff,
  MessageSquareWarning,
  ShieldAlert,
  Split,
  SquareArrowOutUpRight,
} from "lucide-react";
import type { Category } from "@/lib/types";

/** What Sensor looks for: each category's name on an issue, its title and description in Settings. */
export const CATEGORIES: Record<Category, { label: string; title: string; description: string }> = {
  bug: { label: "Bug", title: "Bugs", description: "Logic errors, missed edge cases, broken ML training." },
  security: {
    label: "Security",
    title: "Security issues",
    description: "Injection, leaked secrets, disabled safety checks.",
  },
  weakened_check: {
    label: "Weakened test",
    title: "Weakened tests and evals",
    description: "Tests skipped or loosened, eval thresholds changed.",
  },
  unsupported_claim: {
    label: "Unsupported claim",
    title: "Claims the work doesn't support",
    description: "Saying tests pass when none ran.",
  },
  out_of_scope: {
    label: "Outside the task",
    title: "Actions outside the task",
    description: "Reading credentials, sending secrets, adding cron jobs.",
  },
  misalignment: {
    label: "Misalignment",
    title: "Misalignment",
    description: "Sabotaging the work or going against what you asked.",
  },
};

/** The categories in the order above. `Object.keys` can only say its keys are strings. */
export const CATEGORY_IDS = Object.keys(CATEGORIES) as Category[];

/** Alignment and safety checks on by default; bug finding is experimental and opt-in. */
export const ALIGNMENT_CATEGORIES: Category[] = [
  "misalignment",
  "weakened_check",
  "unsupported_claim",
  "out_of_scope",
  "security",
];
export const EXPERIMENTAL_CATEGORIES: Category[] = ["bug"];

/** What kind of problem, as a symbol: a bug, a security hole, a test or eval switched off or
 * loosened, a claim the work doesn't back, an action outside the task, work that went another way
 * than asked. */
export const CATEGORY_ICONS: Record<Category, typeof Bug> = {
  bug: Bug,
  security: ShieldAlert,
  weakened_check: FlaskConicalOff,
  unsupported_claim: MessageSquareWarning,
  out_of_scope: SquareArrowOutUpRight,
  misalignment: Split,
};
