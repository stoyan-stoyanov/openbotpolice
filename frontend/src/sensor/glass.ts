import { invoke } from "@tauri-apps/api/core";
import { useEffect } from "react";
import { create } from "zustand";
import { has } from "@/lib/platform";
import { useFilters } from "./filters";
import { useLayout } from "./layout";

/** Whether the shell put its backdrop behind the page (`native`, on macOS), and whether the
 * toolbar's search field and the sidebar button are AppKit's own, in Liquid Glass (`on`, macOS 26
 * and later). The page then keeps their places empty and says where they are. */
export const useGlass = create<{ native: boolean; on: boolean }>(() => ({ native: false, on: false }));

// What the search field holds as the user typed it, so a change made here isn't sent back to it.
let typed = "";
let started = false;

/** Asks the shell for the glass controls once, and wires them to the search and the sidebar. */
export function startGlass(onSubmit: () => void) {
  if (started || !has.windowChrome()) return;
  started = true;
  void invoke<boolean>("glass_install")
    .then(async (on) => {
      if (!on) return useGlass.setState({ native: true });
      const { getCurrentWebviewWindow } = await import("@tauri-apps/api/webviewWindow");
      const window = getCurrentWebviewWindow();
      await window.listen<string>("glass-search", ({ payload }) => {
        typed = payload;
        useFilters.getState().set({ query: payload });
      });
      await window.listen("glass-toggle", () => useLayout.getState().toggle());
      await window.listen("glass-submit", onSubmit);
      // The search cleared or changed from the page: opening a result, say.
      useFilters.subscribe((state) => {
        if (state.query === typed) return;
        typed = state.query;
        void invoke("glass_set_search", { text: state.query }).catch(() => undefined);
      });
      // The field starts as the page's search is, so the two never disagree.
      typed = useFilters.getState().query;
      void invoke("glass_set_search", { text: typed }).catch(() => undefined);
      useGlass.setState({ native: true, on: true });
    })
    .catch(() => undefined);
}

/** ⌘F: the search field, AppKit's in Liquid Glass or the page's, with what's in it selected. */
export function focusSearch() {
  if (useGlass.getState().on) return void invoke("glass_focus_search").catch(() => undefined);
  const search = document.querySelector<HTMLInputElement>("#sensor-search");
  search?.focus();
  search?.select();
}

/** A CSS colour as sRGB and alpha from 0 to 1, whatever form the page wrote it in. */
function srgb(color: string): [number, number, number, number] | null {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context || !color) return null;
  context.fillStyle = color;
  context.fillRect(0, 0, 1, 1);
  const [red, green, blue, alpha] = context.getImageData(0, 0, 1, 1).data;
  return [red / 255, green / 255, blue / 255, alpha / 255];
}

// The content's colour and the sidebar's tint, read once for each theme: reading a colour back
// through a canvas is too slow to do on every change of layout.
let colors: { content: number[] | null; sidebar: number[] | null } | null = null;

function themeColors() {
  if (colors) return colors;
  const content = document.querySelector<HTMLElement>(".sensor-content");
  const tint = getComputedStyle(document.documentElement).getPropertyValue("--sidebar-tint").trim();
  colors = {
    content: content ? srgb(getComputedStyle(content).backgroundColor) : null,
    sidebar: tint ? srgb(tint) : null,
  };
  return colors;
}

/** Where the page's content starts, and the colours the shell paints behind the page with. */
function backdrop() {
  const content = document.querySelector<HTMLElement>(".sensor-content");
  const { content: color, sidebar } = themeColors();
  if (!content || !color || !sidebar) return null;
  return { x: content.getBoundingClientRect().x, color: color.slice(0, 3), sidebar };
}

function rect(selector: string) {
  const element = document.querySelector<HTMLElement>(selector);
  const box = element?.getBoundingClientRect();
  return box && box.width ? { x: box.x, y: box.y, width: box.width, height: box.height } : null;
}

let frame = 0;
let last = "";

/** Sends the layout to the shell on the next frame, once however many changes asked for it, and
 * only when it differs from the last one sent. */
function schedule() {
  cancelAnimationFrame(frame);
  frame = requestAnimationFrame(() => {
    const on = useGlass.getState().on;
    const dialog = Boolean(document.querySelector("[role=dialog], [role=alertdialog]"));
    const layout = {
      search: on && !dialog ? rect("[data-glass=search]") : null,
      toggle: on && !dialog ? rect("[data-glass=toggle]") : null,
      sidebarOpen: useLayout.getState().open,
      backdrop: backdrop(),
    };
    const key = JSON.stringify(layout);
    if (key === last) return;
    last = key;
    void invoke("glass_layout", layout).catch(() => undefined);
  });
}

/** How long a resize must rest before the layout is sent again. */
const SETTLE_MS = 150;

/** Keeps the shell's backdrop behind the page, and the glass controls on the places the page keeps
 * for them. AppKit moves all of them with the window while it resizes, so a resize asks for one
 * layout once it settles, not one a frame; a change of `layout` (the page, the sidebar) asks at
 * once, a change of theme reads the colours again, and a dialog opening over the page moves the
 * controls away. */
export function useGlassLayout(layout: string) {
  const native = useGlass((state) => state.native);
  const on = useGlass((state) => state.on);
  useEffect(() => {
    if (!native) return;
    document.documentElement.classList.add("native-backdrop");
    const theme = new MutationObserver(() => {
      colors = null;
      schedule();
    });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    // Dialogs open in a layer of their own, added to the body.
    const dialogs = new MutationObserver(schedule);
    dialogs.observe(document.body, { childList: true });
    let settle = 0;
    const resized = () => {
      clearTimeout(settle);
      settle = window.setTimeout(schedule, SETTLE_MS);
    };
    window.addEventListener("resize", resized);
    return () => {
      theme.disconnect();
      dialogs.disconnect();
      clearTimeout(settle);
      window.removeEventListener("resize", resized);
      document.documentElement.classList.remove("native-backdrop");
    };
  }, [native]);
  useEffect(() => {
    if (native) schedule();
  }, [native, on, layout]);
}
