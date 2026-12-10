import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { ProviderLogo } from "@/components/provider-logo";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { endpointKey } from "@/lib/models";
import type { ModelSpec } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { ModelOption } from "./model-options";
import { ReasoningControl } from "./reasoning-control";

/** The models of every connected provider, searchable, with the chosen one marked; and the chosen
 * one's reasoning effort under the list. A popover rather than a dialog: the list belongs beside
 * the button that opens it. */
export function ModelMenu({
  options,
  loading,
  selectedKey,
  selectedName,
  onChange,
  label,
  align,
  className,
  currentModel,
  onReasoningChange,
}: {
  options: ModelOption[];
  loading: boolean;
  selectedKey: string;
  selectedName: string;
  onChange: (key: string) => void;
  /** What the choice is for: read to screen readers, and the list's own name. */
  label: string;
  align: "start" | "end";
  /** Sizing for the button; the list is the same everywhere. */
  className?: string;
  currentModel?: ModelSpec;
  onReasoningChange?: (effort: ModelSpec["reasoning_effort"]) => void | Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className={cn("min-w-0 justify-between gap-1.5", className)}
          aria-label={`${label}: ${selectedName}`}
        >
          <span className="truncate">{loading ? "Loading models…" : selectedName}</span>
          <ChevronDown className="size-3.5 shrink-0" />
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label={label} align={align} className="w-(--radix-popover-trigger-width) min-w-80">
        <Command className="**:data-[slot=command-input-wrapper]:h-auto">
          <CommandInput placeholder="Search models…" className="h-auto py-3.5" />
          <CommandList className="max-h-80">
            <CommandEmpty>
              {options.length ? "No model matches your search." : "Connect a provider to see its models."}
            </CommandEmpty>
            {[...new Set(options.map((option) => option.group))].map((group) => (
              <CommandGroup key={group} heading={group}>
                {options
                  .filter((option) => option.group === group)
                  .map((option) => (
                    <CommandItem
                      key={option.key}
                      value={`${option.name} ${option.model} ${option.detail}`}
                      data-checked={option.key === selectedKey}
                      onSelect={() => {
                        onChange(option.key);
                        setOpen(false);
                      }}
                    >
                      <ProviderLogo provider={option.provider} className="size-4" />
                      <div className="min-w-0 flex-1">
                        <span className="flex-1 truncate text-left">{option.name}</span>
                        <p className="truncate text-2xs text-muted-foreground">{option.detail}</p>
                      </div>
                    </CommandItem>
                  ))}
              </CommandGroup>
            ))}
          </CommandList>
        </Command>
        {currentModel && onReasoningChange ? (
          <ReasoningControl
            key={endpointKey(currentModel)}
            model={currentModel}
            onChange={onReasoningChange}
          />
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
