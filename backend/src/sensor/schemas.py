"""What the API accepts, and the JSON each route returns.

Responses are TypedDicts, so a key a route leaves out stays out; keys a type doesn't declare are
dropped. `npm run generate:api` turns these into the interface's TypeScript types.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field, field_validator

from .agents import AGENTS
from .model_spec import ModelSpec, ProviderId, ReasoningEffort
from .providers.chatgpt.signin import CodexStatus
from .review import DEFAULT_CATEGORIES

Num = int | float
# The kinds of issue, as `review.CATEGORIES` describes them to the model (a test keeps them alike).
Category = Literal["bug", "security", "weakened_check", "unsupported_claim", "out_of_scope", "misalignment"]
# An agent Sensor watches, by its id: `agents.AGENTS` lists them.
Source = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Status = Literal["open", "ignored", "resolved"]
Severity = Literal["high", "medium", "low"]


# Requests ------------------------------------------------------------------------------------


class SettingsUpdate(BaseModel):
    enabled: bool = True
    onboarded: bool = False
    model: ModelSpec | None = None
    sources: list[Source] = Field(default_factory=lambda: list(AGENTS))
    categories: list[Category] = Field(default_factory=lambda: list(DEFAULT_CATEGORIES))  # type: ignore[arg-type]
    extra: str = Field(default="", max_length=2000)
    reasoning: bool = True
    timing: Literal["working", "turn_end"] = "working"
    watch_new: bool = True
    min_severity: Severity = "medium"
    checklist: bool = False

    @field_validator("sources")
    @classmethod
    def known(cls, sources: list[str]) -> list[str]:
        if unknown := [source for source in sources if source not in AGENTS]:
            raise ValueError(f"Open Bot Police doesn't know {', '.join(unknown)}.")
        return sources


class SteerUpdate(BaseModel):
    enabled: bool
    tool: Source | None = None


class SendRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)


class SendAllRequest(BaseModel):
    """Every open issue of a session in one prompt."""

    prompt: str = Field(min_length=1, max_length=60_000)


class ProjectUpdate(BaseModel):
    """One repository's folders, or the temporary folders, turned on or off together."""

    paths: list[Annotated[str, Field(min_length=1, max_length=4096)]] = Field(min_length=1, max_length=1000)
    watched: bool


class NotificationSettings(BaseModel):
    desktop: bool
    sound: bool
    previews: bool
    menu_bar: bool = True


class SecretUpdate(BaseModel):
    """An API key or token: printable ASCII, as an HTTP header takes it. One pasted with a space or
    an invisible character around it is trimmed; one with any inside is refused."""

    value: str = Field(min_length=1, max_length=10000, pattern=r"^[\x21-\x7e]+$")

    @field_validator("value", mode="before")
    @classmethod
    def trimmed(cls, value: Any) -> Any:
        return value.strip().strip("\u200b\ufeff") if isinstance(value, str) else value


# Responses -----------------------------------------------------------------------------------


class ModelChoice(TypedDict):
    provider: ProviderId
    model: str
    base_url: NotRequired[str | None]
    temperature: NotRequired[Num]
    max_tokens: NotRequired[int | None]
    reasoning_effort: NotRequired[ReasoningEffort | None]


class Settings(TypedDict):
    enabled: bool
    onboarded: bool
    model: ModelChoice | None
    sources: list[Source]
    categories: list[Category]
    extra: str
    reasoning: bool
    timing: Literal["working", "turn_end"]
    watch_new: bool
    min_severity: Severity
    steer: bool
    checklist: bool


class Evidence(TypedDict):
    """Diff hunks of one file, or an excerpt of commands, reasoning or the agent's last message."""

    source: Literal["diff", "commands", "reasoning", "message"]
    path: str | None
    line: int | None
    quote: list[str]
    diff: NotRequired[str]
    excerpt: NotRequired[str]
    # For a diff: the file where it was when the finding was made.
    file: NotRequired[str]


class Finding(TypedDict):
    id: str
    session: str
    session_title: str | None
    session_branch: str | None
    session_activity: str | None
    source: Source
    project: str
    category: Category
    severity: Literal["high", "medium", "low"]
    title: str
    summary: str
    evidence: Evidence
    request: str
    model: str
    status: Status
    created_at: str
    updated_at: str


class Session(TypedDict):
    id: str
    source: Source
    project: str
    # The repository the project folder belongs to: a worktree's main checkout, say.
    repo: str
    title: str
    branch: str
    started_at: str
    last_activity: str
    working: bool
    reviewing: bool
    open: int
    error: str | None


class AgentInfo(TypedDict):
    """An agent Sensor watches: how to name it, where it keeps sessions, and what it can do."""

    id: Source
    name: str
    tag: str
    folder: str
    found: bool
    # A session in use gets the prompt copied instead of sent.
    copies_in_use: bool
    # Steering can add Sensor's hooks to it.
    steerable: bool


class Usage(TypedDict):
    reviews: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost: Num | None
    # Reviews whose provider reported a price.
    priced: int


class SteerTool(TypedDict):
    # The agent, by id and name.
    tool: Source
    name: str
    # Its hooks file, and exactly what steering adds to it.
    file: str
    enabled: bool
    installed: bool
    adds: str
    approval: str
    received: list[str]


class SteerState(TypedDict):
    enabled: bool
    tools: list[SteerTool]


class SendResult(TypedDict):
    """started: a turn began in the session; queued: the agent runs it next; copy: nothing sent,
    the prompt is to be pasted; failed: why not. `handoff.Outcome`."""

    status: Literal["started", "queued", "copy", "failed"]
    detail: str


class Metric(TypedDict):
    """A sum over the reviews that reported it; None when none did."""

    value: Num | None
    known: int


class Totals(TypedDict):
    reviews: int
    failed: int
    sessions: int
    found: int
    input_tokens: Metric
    cached_tokens: Metric
    output_tokens: Metric
    reasoning_tokens: Metric
    cost: Metric


class DayTotals(Totals):
    date: str


class GroupTotals(Totals):
    name: str


class FindingCounts(TypedDict):
    category: Category
    open: int
    resolved: int
    ignored: int


class Analytics(TypedDict):
    days: int
    totals: Totals
    today: Totals
    daily: list[DayTotals]
    models: list[GroupTotals]
    sources: list[GroupTotals]
    findings: list[FindingCounts]


class Run(TypedDict):
    """A turn Sensor started in a session without a window, until an hour after it ends."""

    session: str
    agent: str
    status: Literal["running", "done", "failed"]
    # Why it stopped, when it failed.
    detail: str
    started_at: str
    ended_at: str | None


class State(TypedDict):
    settings: Settings
    agents: list[AgentInfo]
    sessions: list[Session]
    counts: dict[str, int]
    usage_today: Usage
    runs: list[Run]


class TrayStatus(TypedDict):
    """What the menu bar shows."""

    enabled: bool
    onboarded: bool
    # Whether the menu bar icon is shown.
    menu_bar: bool
    open: int
    working: int
    reviewing: int
    failing: bool
    # Changes when anything shown here may have: pass it back to wait for the next one.
    version: int


class Project(TypedDict):
    """A folder sessions ran in, with the repository it belongs to (itself when in none)."""

    path: str
    repo: str
    temporary: bool
    watched: bool
    first_seen: str
    last_seen: str
    sessions: int


class ResetResult(TypedDict):
    findings: int
    sessions: int
    projects: int


class Health(TypedDict):
    status: str
    service: str
    version: str
    data_dir: str


class Notice(TypedDict):
    id: str
    title: str
    body: str


class PendingNotifications(TypedDict):
    cursor: str
    sound: bool
    items: list[Notice]


class GatewayModel(TypedDict):
    id: str
    name: str
    description: str
    context_length: int
    input_modalities: list[str]
    output_modalities: list[str]
    supported_parameters: list[str]
    pricing: dict[str, str]
    reasoning_efforts: list[str] | None
    release_date: str | None


class GatewayModels(TypedDict):
    models: list[GatewayModel]


class AnthropicModel(GatewayModel):
    max_output_tokens: int | None


class AnthropicModels(TypedDict):
    models: list[AnthropicModel]


class GeminiModel(GatewayModel):
    max_output_tokens: int | None


class GeminiModels(TypedDict):
    models: list[GeminiModel]


class CodexModel(TypedDict):
    id: str
    name: str
    description: str
    reasoning_efforts: NotRequired[list[str] | None]
    release_date: NotRequired[str | None]


class CodexLogin(TypedDict):
    url: str
    status: CodexStatus


class OllamaModel(TypedDict):
    id: str
    name: str
    capabilities: list[str]
    context_length: int
    size: NotRequired[Num]
    description: NotRequired[str]


class OllamaConfig(TypedDict):
    base_url: str
    num_ctx: int
    models: list[OllamaModel]
    connected: bool


class SavedSecrets(TypedDict):
    openai_api_key: bool
    openrouter_api_key: bool
    vercel_api_key: bool
    anthropic_api_key: bool
    gemini_api_key: bool


class Connections(TypedDict):
    secrets: SavedSecrets
    codex: CodexStatus
    codex_models: list[CodexModel]
    ollama: OllamaConfig | None


class ReasoningOptions(TypedDict):
    # None when the model's controls are unknown, [] when it has none.
    efforts: list[ReasoningEffort] | None


class ModelCheck(TypedDict):
    ok: bool
    error: str | None
