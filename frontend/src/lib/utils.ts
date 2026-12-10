import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** What went wrong, as a sentence to show: an error's own message, or `fallback` for anything
 * thrown that isn't an Error. */
export function errorMessage(error: unknown, fallback = String(error)): string {
  return error instanceof Error ? error.message : fallback;
}
