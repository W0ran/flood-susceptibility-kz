# FloodMap KZ Web GIS

React / TypeScript / Leaflet / Vite, TG-28, TG-29 and TG-30.

From the repository root with Docker Desktop running, use
`pwsh -NoProfile -File ./start-floodmap.ps1` and open
[the local map](http://127.0.0.1:8130/?lang=ru). This starts a separate real-only
stack with an empty results catalogue on first launch. Address search uses
bundled OpenStreetMap and Overture Maps indexes. Enter WGS84 latitude, longitude
or a street and house number and press Enter. Click a point or choose a search
result to open the explanation panel. To start a separate synthetic demo as
well, append `-WithDemo` and open the printed link on port 8131.

[Point explanations and demo](../../docs/tg30-shap-explanation.md)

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
