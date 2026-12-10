# The interface

React and TypeScript on Vite, with Tailwind and shadcn's components underneath and Sensor's own look in `src/sensor/sensor.css`. The repository's rules are in [the root AGENTS.md](../AGENTS.md); run `npm run lint`, `typecheck`, `format:check` and `test` here before a change goes in.

- `src/app.tsx`: the shell. Polling, shortcuts and the menu bar, and which page shows.
- `src/lib/`: the engine's routes (`api.ts` over `transport.ts`) and their types (`types.ts`, from `api.gen.ts`, which `npm run generate:api` writes: never edit it), the model providers, and what differs by platform.
- `src/components/`: parts with no app state. shadcn's `ui/`, the Settings layout, provider logos.
- `src/sensor/`: the app.
  - Stores: `store.ts` (the engine's state, and saves), `board.ts` (the sessions and issues the pages share), `nav.ts`, `filters.ts`, `layout.ts`, `connections.ts` (model providers).
  - Pages: `overview`, `project`, `session`, `issue`, `search`, `onboarding`, and `settings/` with a file per section.
  - Parts: `chrome`, `sidebar`, `parts`, `rows`, `finding`, `providers`, `model-menu`.
  - Helpers: `agents`, `categories`, `format`, `grouping`, `prompts`, `actions`.
- `src/test/`: test setup, and the synthetic data every test builds from (`fixture.ts`).

Words:

- A _finding_ in the API is an _issue_ in the interface.
- _Source_ means an agent's id (`Session.source`, `Finding.source`), where evidence came from (`evidence.source`), and `settings.sources`, the agents Sensor watches.

Learnings:

- The interface never names an agent: `agents.ts` reads the engine's list, so a new agent needs no change here.
- `analytics.css` loads before `sensor.css`, and `index.css` after both (`main.tsx` imports the app first). Sensor's rules win over Tailwind's utilities because they're outside its layers, whatever the order.
- A Settings card (`.sensor-group`) is the content's card inside `.sensor-content`; onboarding, outside it, keeps Tailwind's card.
