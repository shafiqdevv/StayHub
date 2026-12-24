# StayHub Frontend

The frontend is a Vite-powered React and TypeScript application organized by feature. The initial shell uses React Router, TanStack Query, and a same-origin `/api/v1/` fetch client. It contains only a placeholder homepage and backend health status.

## Local commands

From this directory:

```powershell
npm ci
npm run dev
npm run typecheck
npm test
npm run build
```

The Vite development server proxies `/api/` to `http://127.0.0.1:8000` by default. Set `API_PROXY_TARGET` to override it.
