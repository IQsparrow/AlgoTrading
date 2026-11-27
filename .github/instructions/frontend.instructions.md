---
applyTo: "frontend/**"
---
# Frontend rules
- TypeScript strict; no `any` without a reason.
- API access only via `src/api/*`; keep `types.ts` in step with the backend.
- No float math on money; format the backend's values.
- Loading, empty and error states on every data view. Times in IST.
- Show SYNTHETIC/REAL, PAPER/LIVE PAPER badges where the API gives them.
- Add a vitest test for each component or helper. Run `npm run lint`, `npm run test`, `npm run build`.
