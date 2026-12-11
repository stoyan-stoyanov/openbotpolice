import { BarChart3, Bell, ChevronLeft, Cpu, FolderOpen, Info, Radar, Settings2 } from "lucide-react";
import type { ComponentType } from "react";
import { SettingsHeading, SettingsView } from "@/components/settings-layout";
import { useAppUpdate } from "@/lib/app-update";
import type { Settings as SensorSettings } from "@/lib/types";
import { AboutSection } from "./about";
import { GeneralSection } from "./general";
import { ModelSection } from "./model";
import { NotificationsSection } from "./notifications";
import { ReviewSection } from "./review";
import { SourcesSection } from "./sources";
import { Analytics } from "../analytics";
import { useNav, type Section } from "../nav";
import { BACK_TITLE } from "../parts";
import { useSensor } from "../store";

/** Settings' sections, one page each, listed in the sidebar as System Settings lists its own. */
const SECTIONS: { id: Section; title: string; icon: typeof Settings2 }[] = [
  { id: "general", title: "General", icon: Settings2 },
  { id: "model", title: "Model", icon: Cpu },
  { id: "sources", title: "Sources", icon: FolderOpen },
  { id: "review", title: "Review", icon: Radar },
  { id: "notifications", title: "Notifications", icon: Bell },
  { id: "analytics", title: "Analytics", icon: BarChart3 },
  { id: "about", title: "About", icon: Info },
];

/** Each section's page, under its title. Analytics heads its own, with the period beside it. */
const PAGES: Record<Exclude<Section, "analytics">, ComponentType<{ settings: SensorSettings }>> = {
  general: GeneralSection,
  model: ModelSection,
  sources: SourcesSection,
  review: ReviewSection,
  notifications: NotificationsSection,
  about: AboutSection,
};

/** Settings' sections, in the sidebar in place of the projects, with Back at the top. */
export function SettingsNav() {
  const section = useNav((state) => state.section);
  const openSection = useNav((state) => state.openSection);
  const update = useAppUpdate();
  const updateReady = update.status === "available" || update.status === "ready";
  return (
    <>
      <div className="sensor-side-title">
        <button
          type="button"
          className="sensor-back"
          aria-label="Back"
          title={BACK_TITLE}
          onClick={() => useNav.getState().back()}
        >
          <ChevronLeft aria-hidden="true" />
        </button>
        <h2>Settings</h2>
      </div>
      <nav className="sensor-side-scroll" aria-label="Settings sections">
        {SECTIONS.map((item) => (
          <button
            key={item.id}
            type="button"
            className="sensor-side-item"
            aria-current={section === item.id ? "page" : undefined}
            onClick={() => openSection(item.id)}
          >
            <span className={`sensor-nav-icon ${item.id}`}>
              <item.icon />
            </span>
            <span className="sensor-side-label">{item.title}</span>
            {item.id === "about" && updateReady ? (
              <span
                className="sensor-update-dot"
                title={`Version ${update.next} is available`}
                aria-label={`Version ${update.next} is available`}
              />
            ) : null}
          </button>
        ))}
      </nav>
    </>
  );
}

/** The section open in Settings. */
export function Settings() {
  const settings = useSensor((store) => store.state?.settings);
  const section = useNav((state) => state.section);
  const Page = section === "analytics" ? null : PAGES[section];
  return (
    <div className="sensor-settings">
      <div className="min-w-0 flex-1">
        {!Page ? (
          <Analytics />
        ) : (
          <SettingsView>
            <SettingsHeading title={SECTIONS.find((item) => item.id === section)?.title ?? "Settings"} />
            {settings ? <Page settings={settings} /> : null}
          </SettingsView>
        )}
      </div>
    </div>
  );
}
