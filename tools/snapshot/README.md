# Read-only app snapshot

A clickable copy of the LP portal and GP workbench that runs with no backend. Every screen, number and explanation in it was captured from the running app, so it can be shared as static files (for example a Claude artifact).

## What it covers

- **Personas:** Dana (LP001), Sam (LP002), the consultant with LP003–LP005, Maria (admin), James (investor relations), Priya (analyst) and a non-staff outsider.
- **GP workbench:** every fund, every loan reachable in the app (273), every investor (79), operations with batch and quarter-close detail, data quality and the metric library.
- **Explanations:** 2,333 numbers, with their real input rows and working.
- **Definitions:** every term and every metric in the registry.
- **Access rules:** captured as they are, so the analyst and the outsider see the real access-denied screens.

**Not available:**

- Actions (approvals, requests, drafting) are disabled, with a message saying so.
- **Search works in two tiers.**
  - Suggested and golden queries show the platform engine's real results for each persona: keywords, meaning and knowledge graph (`search_pack.py`).
  - Any other query is ranked in the browser by keywords and the domain vocabulary, over exactly the documents that persona may see. The results say so.
- Graph pages are captured one level deep from normal pages.

## Rebuild

Start the app first (`docker compose up app`, see docs/RUNBOOK.md). Then:

```bash
export NODE_PATH=src/apps/pm_platform/frontend/node_modules
node tools/snapshot/capture.cjs /tmp/snapshot.json            # ~15 min; ONLY=gp re-captures the GP side into an existing file
(cd src/apps/pm_platform/frontend && VITE_SNAPSHOT=1 npx vite build)   # -> dist-snapshot/
python tools/snapshot/pack.py /tmp/snapshot.json src/apps/pm_platform/frontend/dist-snapshot
python tools/snapshot/search_pack.py src/apps/pm_platform/frontend/dist-snapshot   # needs the search index (tools/build_search_index.py)
```

`vite build` empties `dist-snapshot/`, so always run the three steps in this order.

The result is about 120 MB of JSON:

- a small map per persona;
- response bodies stored once, split into ~3 MB shards that a screen loads only when it needs them.

Publish everything in `dist-snapshot/`.

The snapshot build differs from the normal app only behind the `VITE_SNAPSHOT` flag (`src/lib/snapshot.ts`): hash routing, answers read from the captured data, and a read-only banner.
