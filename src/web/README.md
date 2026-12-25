# FloodMap KZ Web GIS

React / TypeScript / Leaflet / Vite, TG-28 and TG-29.

From the repository root with Docker Desktop running, use
`pwsh -NoProfile -File ./start-floodmap.ps1` and open
[the local map](http://127.0.0.1:8129/). This starts a separate real-only
stack with an empty results catalogue on first launch. Address search uses
bundled OpenStreetMap and Overture Maps indexes. Enter WGS84 latitude, longitude
or a street and house number and press Enter.

[Search, data licences and startup](../../docs/tg29-address-search.md) ·
[Search verification](../../docs/tg29-verification.md)

## Frontend development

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
