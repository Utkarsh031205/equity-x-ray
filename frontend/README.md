# EquityX-Ray frontend

Next.js 16 (App Router, Cache Components) + Tailwind 4 + Recharts. All API calls go through the server-side proxy `src/app/api/[...path]/route.ts` (env: `BACKEND_URL`, optional `API_ACCESS_TOKEN`).

```bash
npm install
npm run dev   # http://localhost:3000 — needs the backend on :8000
```

See the root README for the full setup.
