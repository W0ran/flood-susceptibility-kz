# FloodMap KZ Web GIS

React / TypeScript / Leaflet / Vite, TG-28.

```powershell
npm ci
npm run dev
npm run verify
npm run format:check
```

Run configured FastAPI on localhost:8000. Vite proxies /api and /tiles.
Default data_kind is real; absent results remain empty. VITE variables are
public and must never contain credentials. See .env.example.

Browser E2E requires a separate disposable PostGIS *_test DB,
TG28_TEST_DATABASE_URL, TG28_ALLOW_SCHEMA_RESET=synthetic_test_only and
TG28_RUN_BROWSER_E2E=1. Install Python requirements and Playwright engines,
then run from repository root:

```powershell
python -m pytest tests/web -q
```

[Architecture and startup](../../docs/tg28-web-gis.md),
[verification and screenshots](../../docs/tg28-verification.md).
