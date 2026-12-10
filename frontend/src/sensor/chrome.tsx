import { PanelLeft, Search } from "lucide-react";
import { useEffect, useRef, type KeyboardEvent, type PointerEvent } from "react";
import { has, shortcut } from "@/lib/platform";
import { useFilters } from "./filters";
import { useGlass } from "./glass";
import { SIDEBAR, useLayout } from "./layout";

/** Return in the search field: the search results open their first. */
export const SEARCH_SUBMIT = "sensor-search-submit";

/** Where the sidebar button sits: this far in from the sidebar's right edge while it shows; else
 * after the window's own buttons, or this far from the window's edge where it has none. */
const TOGGLE = { inSidebar: 48, afterWindowButtons: 84, fromEdge: 12 };
/** How far ← and → move the sidebar's edge. */
const RESIZE_STEP = 16;

/** Search, at the right of the toolbar as Reminders has it. ⌘F focuses it, and what it finds
 * shows in place of the page. With Liquid Glass it's AppKit's own field, over the place kept here. */
function SearchField() {
  const query = useFilters((state) => state.query);
  const set = useFilters((state) => state.set);
  const glass = useGlass((state) => state.on);
  if (glass) return <div data-glass="search" className="sensor-search sensor-glass-slot" />;
  return (
    <label className="sensor-search">
      <Search aria-hidden="true" />
      <input
        id="sensor-search"
        type="search"
        placeholder="Search"
        aria-label="Search projects, sessions and issues"
        value={query}
        onChange={(event) => set({ query: event.target.value })}
        onKeyDown={(event) => {
          if (event.key === "Enter") window.dispatchEvent(new Event(SEARCH_SUBMIT));
          if (event.key === "Escape") {
            set({ query: "" });
            event.currentTarget.blur();
          }
        }}
      />
    </label>
  );
}

/** The content's toolbar: clear, so the page shows through as it scrolls under, fading out; the
 * window is dragged by it; search at the right. */
export function Toolbar({ search }: { search: boolean }) {
  return (
    <header data-tauri-drag-region className="sensor-toolbar">
      {search ? <SearchField /> : null}
    </header>
  );
}

/** Shows or hides the sidebar: a round button at the sidebar's top right, as Reminders has it, or
 * next to the window's own buttons while the sidebar is hidden. */
export function SidebarToggle() {
  const open = useLayout((state) => state.open);
  const width = useLayout((state) => state.width);
  const toggle = useLayout((state) => state.toggle);
  // With Liquid Glass, AppKit's own button sits on this one's place.
  const glass = useGlass((state) => state.on);
  return (
    <button
      type="button"
      data-glass="toggle"
      className={`sensor-sidebar-toggle${glass ? " sensor-glass-slot" : ""}`}
      tabIndex={glass ? -1 : undefined}
      aria-hidden={glass || undefined}
      style={{
        left: open
          ? width - TOGGLE.inSidebar
          : has.windowChrome()
            ? TOGGLE.afterWindowButtons
            : TOGGLE.fromEdge,
      }}
      aria-label={open ? "Hide sidebar" : "Show sidebar"}
      aria-pressed={open}
      title={`${open ? "Hide" : "Show"} sidebar (${shortcut("⌃⌘S", "Ctrl+Shift+S")})`}
      onClick={toggle}
    >
      <PanelLeft aria-hidden="true" />
    </button>
  );
}

/** The sidebar's edge: drag it to make the sidebar wider or narrower, or use ← and →;
 * a double click puts it back. */
export function SidebarResizer() {
  const width = useLayout((state) => state.width);
  const setWidth = useLayout((state) => state.setWidth);
  // A drag under way, ended however it ends: let go, cancelled, or the sidebar hidden mid-drag.
  const ending = useRef<(() => void) | null>(null);
  useEffect(() => () => ending.current?.(), []);
  const start = (event: PointerEvent<HTMLDivElement>) => {
    const handle = event.currentTarget;
    const [x, from] = [event.clientX, width];
    handle.setPointerCapture(event.pointerId);
    document.body.classList.add("sensor-resizing");
    // One width a frame, however fast the pointer reports.
    let frame = 0;
    let latest = from;
    const move = (next: globalThis.PointerEvent) => {
      latest = from + next.clientX - x;
      if (!frame)
        frame = requestAnimationFrame(() => {
          frame = 0;
          setWidth(latest);
        });
    };
    const end = () => {
      if (frame) cancelAnimationFrame(frame);
      setWidth(latest);
      for (const kind of ["pointerup", "pointercancel", "lostpointercapture"] as const)
        handle.removeEventListener(kind, end);
      handle.removeEventListener("pointermove", move);
      document.body.classList.remove("sensor-resizing");
      ending.current = null;
    };
    ending.current = end;
    handle.addEventListener("pointermove", move);
    for (const kind of ["pointerup", "pointercancel", "lostpointercapture"] as const)
      handle.addEventListener(kind, end);
  };
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const by = { ArrowLeft: -RESIZE_STEP, ArrowRight: RESIZE_STEP }[event.key];
    if (!by) return;
    event.preventDefault();
    setWidth(width + by);
  };
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Sidebar width"
      aria-valuenow={width}
      aria-valuemin={SIDEBAR.min}
      aria-valuemax={SIDEBAR.max}
      tabIndex={0}
      className="sensor-resizer"
      onPointerDown={start}
      onKeyDown={keys}
      onDoubleClick={() => setWidth(SIDEBAR.width)}
    />
  );
}
