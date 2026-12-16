import type { SensorState, Source } from "@/lib/types";
import { useSensor } from "./store";

/** A coding agent Sensor watches, as the engine describes it. The interface never names one. */
export type AgentInfo = SensorState["agents"][number];
const NO_AGENTS: AgentInfo[] = [];

/** The agents Sensor watches, as the engine lists them, in the order it lists them. */
export function agents(): AgentInfo[] {
  return useSensor.getState().state?.agents ?? NO_AGENTS;
}

export function useAgents(): AgentInfo[] {
  return useSensor((store) => store.state?.agents ?? NO_AGENTS);
}

const agent = (source: Source) => agents().find((item) => item.id === source);

export function agentName(source: Source): string {
  return agent(source)?.name ?? source;
}

export function agentTag(source: Source): string {
  return agent(source)?.tag ?? source;
}

/** Where an agent comes in the engine's list, for an order that doesn't move. */
export function agentOrder(source: Source): number {
  const index = agents().findIndex((item) => item.id === source);
  return index === -1 ? agents().length : index;
}
