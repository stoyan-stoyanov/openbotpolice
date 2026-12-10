import type { ReactNode } from "react";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";

/** A Settings page: one width and padding for every section, scrolling as a whole. */
export function SettingsView({ children }: { children: ReactNode }) {
  return (
    <div className="h-full min-h-0">
      <ScrollArea className="h-full">
        <div className="mx-auto w-full max-w-3xl px-8 pt-3 pb-12">{children}</div>
      </ScrollArea>
    </div>
  );
}

/** Why a page's last save failed, above its sections. */
export function SettingsError({ error }: { error: string }) {
  return error ? (
    <p role="alert" className="mb-4 text-sm text-destructive">
      {error}
    </p>
  ) : null;
}

/** A Settings page's title, with its own controls at the right. */
export function SettingsHeading({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex items-center justify-between gap-6">
      <h2 className="sensor-large-title">{title}</h2>
      {actions ? <div className="flex shrink-0 items-center gap-1.5">{actions}</div> : null}
    </div>
  );
}

/** Grouped like an iOS settings list: a heading, then its card. No rules. */
export function SettingsSection({
  title,
  description,
  children,
}: {
  title: ReactNode;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="pb-2 pt-8 first:pt-0">
      <div className="mx-1 mb-3 flex items-start justify-between gap-6">
        <div>
          <h3 className="text-[20px] font-semibold tracking-[-0.01em]">{title}</h3>
          {description ? (
            <p className="mt-1 text-[14px] leading-5 text-muted-foreground">{description}</p>
          ) : null}
        </div>
      </div>
      {children}
    </section>
  );
}

/** A card of settings, one row after another with a line between. */
export function SettingsGroup({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("sensor-group divide-y divide-border overflow-hidden", className)}>{children}</div>
  );
}

/** One setting: what it is and what it does, with its control at the right. */
export function SettingsRow({
  title,
  description,
  control,
}: {
  title: ReactNode;
  description: string;
  control: ReactNode;
}) {
  return (
    <div className="sensor-setting-row flex items-center justify-between gap-6">
      <div className="min-w-0">
        <p className="sensor-setting-title">{title}</p>
        <p className="sensor-setting-description">{description}</p>
      </div>
      <div className="shrink-0">{control}</div>
    </div>
  );
}
