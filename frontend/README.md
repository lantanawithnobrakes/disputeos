# DisputeOS web interface

A static React and TypeScript application that replays recorded runs. No server, no model calls, no credentials.
Overview and limitations are in the [main README](../README.md).

Needs Node.js 22.12 or newer.

| Command | Does |
|---|---|
| `npm ci` | Installs the locked dependencies |
| `npm run dev` | Development server on port 5173 |
| `npm run typecheck` | TypeScript in strict mode |
| `npm test` | Data checks, domain rules, the calculator and the walkthrough texts |
| `npm run build` | Type check and production build in `dist/` |
| `npm run preview` | Serves the build on port 4173 |
| `npm run e2e` | Browser checks against `dist/` under a sub-path. Needs Google Chrome; set `CHROME` if needed |

The files in `public/data/` are reduced copies of the backend's exports: no raw model answers or model-written text,
no expected answers, no per-run verdicts. Each file's SHA-256 is checked before it is shown. See
[privacy and reproducibility](../docs/PRIVACY_AND_REPRODUCIBILITY.md).
