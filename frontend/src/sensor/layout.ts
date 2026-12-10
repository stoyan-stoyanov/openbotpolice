import { create } from "zustand";
import { persist } from "zustand/middleware";

export const SIDEBAR = { min: 200, max: 420, width: 264 };

/** The sidebar's width and whether it's shown, kept between launches. */
export const useLayout = create<{
  width: number;
  open: boolean;
  setWidth: (width: number) => void;
  toggle: () => void;
}>()(
  persist(
    (set) => ({
      width: SIDEBAR.width,
      open: true,
      setWidth: (width) => set({ width: Math.round(Math.min(SIDEBAR.max, Math.max(SIDEBAR.min, width))) }),
      toggle: () => set((state) => ({ open: !state.open })),
    }),
    { name: "sensor.layout", partialize: ({ width, open }) => ({ width, open }) },
  ),
);
