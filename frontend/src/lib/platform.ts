import { invoke } from "@tauri-apps/api/core";

/** What differs between the computers the app runs on (macOS and Linux), and a plain browser
 * during development. */

/** The desktop app, rather than a browser during development. */
export const isDesktop = () => "__TAURI_INTERNALS__" in window;

/** macOS, where shortcuts take ⌘ and Ctrl moves around in text. */
export const isMac = navigator.userAgent.includes("Mac");

const isLinux = () => navigator.userAgent.includes("Linux");

/** The Linux package this app runs from, written by Tauri's bundler: "appimage", "deb", or null. */
let linuxPackage: string | null = null;

/** Reads the Linux package once before the first render. macOS never asks. */
export async function readLinuxPackage() {
  if (!isDesktop() || !isLinux()) return;
  const { getBundleType } = await import("@tauri-apps/api/app");
  linuxPackage = await getBundleType().catch(() => null);
}

export const has = {
  /** A window whose page draws the title bar, under the traffic lights. Linux keeps the system's. */
  windowChrome: () => isDesktop() && !isLinux(),
  /** The window's own Liquid Glass (macOS 26 and later) or sidebar material (before) behind the
   * page, which shows through the sidebar only. Elsewhere the sidebar is opaque. */
  nativeMaterial: () => isDesktop() && !isLinux(),
  /** The app's commands in the menu bar. */
  menuBar: () => isDesktop() && !isLinux(),
  /** Installing newer releases from Settings › About. On Linux only the AppImage replaces itself. */
  updates: () => isDesktop() && (!isLinux() || linuxPackage === "appimage"),
  /** Installed from the release's .deb, so updated by installing the newer one. */
  debPackage: () => isDesktop() && isLinux() && linuxPackage === "deb",
};

/** A shortcut as this computer writes it: with the Mac's symbols, or with Ctrl elsewhere. */
export function shortcut(mac: string, other: string): string {
  return isMac ? mac : other;
}

/** Opens a page in the user's own browser, where they're already signed in; `window.open` in a
 * plain browser during development. */
export async function openExternal(url: string): Promise<void> {
  if (isDesktop()) {
    await invoke("plugin:opener|open_url", { url });
    return;
  }
  window.open(url, "_blank", "noopener");
}
