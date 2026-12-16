# The interface

React and TypeScript on Vite, with Tailwind and shadcn's components underneath and Sensor's own look in `src/sensor/sensor.css`. The repository's rules are in [the root AGENTS.md](../AGENTS.md); run `npm run lint`, `typecheck`, `format:check` and `test` here before a change goes in.

- `src/app.tsx`: the shell. Polling, shortcuts and the menu bar, and which page shows.
- `src/lib/`: the engine's routes (`api.ts` over `transport.ts`) and their types (`types.ts`, from `api.gen.ts`, which `npm run generate:api` writes: never edit it), the model providers, and what differs by platform.
- `src/components/`: parts with no app state. shadcn's `ui/`, the Settings layout, provider logos.
- `src/sensor/`: the app.
  - Stores: `store.ts` (the engine's state, and saves), `board.ts` (the sessions and issues the pages share), `nav.ts`, `filters.ts`, `layout.ts`, `connections.ts` (model providers).
  - Pages: `overview`, `project`, `issue`, `search`, `onboarding`, and `settings/` with a file per section. A session has no page: it's a card of its issues (`rows.SessionIssues`) on the overview and its project's page.
  - Parts: `chrome`, `sidebar`, `parts`, `rows`, `finding`, `providers`, `model-menu`.
  - Helpers: `agents`, `categories`, `format`, `grouping`, `prompts`, `actions`.
- `src/test/`: test setup, and the synthetic data every test builds from (`fixture.ts`).

Words:

- A _finding_ in the API is an _issue_ in the interface.
- _Source_ means an agent's id (`Session.source`, `Finding.source`), where evidence came from (`evidence.source`), and `settings.sources`, the agents Sensor watches.

Learnings:

- The interface never names an agent: `agents.ts` reads the engine's list, so a new agent needs no change here.
- Send, Re-send and Fix all send at the click, with nothing shown first to confirm (the user asked for one click, 2026-12-16). Fix all loads the session's full issues when clicked, since a list's are brief and the prompt quotes their evidence.
- An issue is one click from a list. Back from it goes to the list it was opened from (`nav.from`: the overview or its project's page), also after stepping to the next issue.
- A fix prompt is only ever sent, never copied. Where an open issue stands with its agent (`board.sentState`: not sent, sent, or not fixed) comes from the engine: the issue's `sent` and its session's `rested`. No count changes when an issue is sent, so the lists of issues also load again when `state.sends` does.
- `analytics.css` loads before `sensor.css`, and `index.css` after both (`main.tsx` imports the app first). Sensor's rules win over Tailwind's utilities because they're outside its layers, whatever the order.
- A Settings card (`.sensor-group`) is the content's card inside `.sensor-content`; onboarding, outside it, keeps Tailwind's card.
