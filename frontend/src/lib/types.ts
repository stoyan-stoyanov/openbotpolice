import type { components, operations } from "./api.gen";

export type Schemas = components["schemas"];
export type ModelSpec = Schemas["ModelChoice"];
export type Connections = Schemas["Connections"];
export type CatalogueModel = { id: string; name: string; description?: string; release_date?: string | null };
export type Settings = Schemas["Settings"];
export type Finding = Schemas["Finding"];
export type Session = Schemas["Session"];
export type SensorState = Schemas["State"];
export type Project = Schemas["Project"];
export type Category = Finding["category"];
export type Source = Finding["source"];
export type FindingFilters = NonNullable<operations["findings_api_findings_get"]["parameters"]["query"]>;
