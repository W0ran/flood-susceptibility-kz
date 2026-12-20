# TG-28 — Web GIS Client and City Map

База: `origin/TG-26-tile-server` = `8def766448117ff9c0d3e5aaa62d6c05f22ad444`.
Изолированная ветка `TG-28-web-gis`; frontend находится в `src/web/`.

## Источники дизайна

Основной источник — предоставленный пользователем 16 декабря 2026
[Figma prototype](https://www.figma.com/proto/ZAWMqxjQgOVDQ0QztaaMMo/Untitled?node-id=4-59557&scaling=scale-down&page-id=1%3A2).
Просмотрены русский desktop `4:59557`, казахская карта `4:71769`, английская
карта `4:83213`, loading `4:71312`. В loading flow виден отдельный пустой
светлый frame; рабочий индикатор загрузки встроен в оболочку карты.
17 декабря повторно просмотрены дополнительные сценарии: специалист акимата
`4:61465` (сравнение), исследователь `4:61692` (о модели), дополнительный
экран жителя `4:69110` (сравнение). Они подтверждают общую белую шапку,
Inter, скруглённые карточки, blue active navigation и научное предупреждение.
Сравнение, SHAP-диаграммы, поиск и отдельная страница о модели остаются
за границей TG-28; демонстрационные проценты и источники не копировались как факты.

Проверены branch `TG-13-prototype-mockups`, ref/описание PR #8 и последующая
история prototype во всех fetched refs. PR #8 merged 22 октября 2026,
merge `feec649`; PNG принадлежат `fdbaebf`. В PR Figma был ещё незавершён,
ссылки на новый прототип в GitHub не было. После TG-13 менялся README
API-контрактом TG-25, PNG остались прежними. Новая Figma имеет приоритет:
белая шапка заменяет старую тёмно-синюю.

Воспроизведены шапка 64 px, синий знак F, локальный Inter, панель 320 px,
города кнопками 2×2, классы 1…5, районные mini bars, ҚАЗ/РУС/ENG, светлый
жёлтый notice, карта справа, layer card сверху справа, zoom снизу справа.
Базовая адаптация 760/375 px сохраняет доступность, без отдельного mobile UX.

Осознанные отличия:

- Схематическая карта и проценты Figma не превращаются в научные результаты.
  Overlay — зарегистрированный COG; подложка — OpenStreetMap.
- Цвета/пороги принадлежат сохранённой classification. Synthetic TG-22 palette
  может отличаться от демонстрационной зелёно-красной Figma.
- Без real outputs нет вымышленной легенды, ranking или heatmap.
- Нет search, полной SHAP panel, compare, export, расширенных layers.
  Compare navigation явно disabled; остальные недоступные controls не имитируются.
- Добавлены version selector/identity details и реальные районные площади.

Taiga project API вернул HTTP 401 NotAuthenticated. Полное текущее описание
US-28 независимо недоступно; основание — запрос пользователя, Figma, TG-13,
requirements FR1/FR7 и TG-25/26 handoff. Taiga не изменялась.

## Архитектура

```mermaid
flowchart LR
  UI[React: city / run / district / language] --> Client[Typed client + Zod]
  Client --> Cities[Cities: immutable selection]
  Cities --> Snapshot[Summary / Layers / Legend]
  Snapshot --> Metadata[TileJSON / district Summary / GeoJSON]
  Metadata --> Map[Leaflet EPSG:3857]
  Map --> XYZ[TG-26 XYZ PNG]
  Map --> Point[Source-cell Explain]
  Client --> API[FastAPI SELECT-only pool / PostGIS]
```

`contracts.ts` проверяет runtime responses; `api.ts` — transport/identities;
`model.ts` — scientific invariants/ranking; `use-data.ts` — loading/abort;
`MapView.tsx` — Leaflet lifecycle; `components.tsx` — legend/statistics;
`i18n.ts` — EN/RU/KK. Leaflet загружается отдельным lazy chunk, fonts — локально. Zoom/fade animations
отключены: readiness относится к уже отрисованным tiles, pan/zoom остаются интерактивными.

Default real, Petropavl и последний опубликованный result из Cities. После
выбора фиксируется run_id. Явный исторический run вне bounded catalogue
разрешается через exact Summary без fallback на latest. URL содержит
city/run_id/data_kind/boundary_version/boundary_id; back/forward восстанавливает
selection. Язык сохраняется в localStorage.

Сохраняются model_id/split_id/grid_id/grid_sha256/classification_id/output_space
и bbox. Все ответы проверяются на одинаковый immutable result. Ошибочные
версии/классификации/статистика блокируют overlay. Старый snapshot не появляется
с новым городом даже на промежуточном render. AbortController отменяет старые
загрузки и point requests. District requests ограничены concurrency 4 и
каталогом TG-25 (200 boundaries); HTTP body ограничен 2 MB, timeout 10 s.

## Районы, наука и scope

Выбор района — список/select или зарегистрированный polygon, включая Enter/Space.
Контур выбранного района выделяется; новый агрегированный «класс района» не
придумывается. Statistics: пять площадей/долей, valid area и явный scope.
AOI/bbox не называются административной границей.

Ranking: high_very_high_share убывает внутри одного run и одной district boundary
version. Ties: admin_code ascending в стабильной en collation, затем boundary_id.
Mini bar использует фактические доли классов 4/5, без новых risk thresholds.
Доли относятся к valid mapped area, а не к вероятности паводка.
Coverage=0 остаётся null/«—» без числового ранга. Ошибки отдельных районов и
truncated catalogue показываются как неполнота, не заменяются нулём.
Перекрывающиеся районы нельзя складывать как непересекающиеся площади.

Точечный readout использует Explain той же source cell/run: class, RF sampling
score, координаты и оговорка. Это не district mean. NoData/outside/missing SHAP
показываются как недоступность. Полная factor panel относится к TG-30.
Low-zoom overview не заменяет Explain; площади не вычисляются из PNG.

## Минимальное API-расширение

TG-25 возвращал descriptors/statistics без геометрии. Для выбора района на карте
добавлен только read-only `GET /api/v1/boundaries` в `src/api/boundary_map.py`,
с прежним pool/errors/OpenAPI/CORS. Storage schema и научные алгоритмы не менялись.

```http
GET /api/v1/boundaries?city=petropavl&run_id=<accepted-run>&boundary_version=<accepted-version>
```

Canonical city, optional exact run_id, required boundary_version, real default;
synthetic требует server opt-in. Ответ: GeoJSON FeatureCollection,
contract_version=tg28-v1, полный version, boundary_version, truncated,
features[{type:Feature,id,geometry:{type:MultiPolygon,coordinates},properties}].
Properties: public Boundary descriptor + geometry_sha256. Только districts,
связанные с выбранным run через boundary_coverage; WGS84 lon/lat.
ST_AsGeoJSON precision 9 служит display representation; hash идентифицирует
исходную geometry, не округлённый JSON. Statistics используют original geometry.

Максимум 200 features; LIMIT 201 сигнализирует truncated. Aggregate 30000
vertices проверяется до ST_AsGeoJSON; serialized geometries ≤1 MB. Сложные
геометрии самовольно не упрощаются: 503 boundary_geometry_limit. Клиент
сохраняет tiles/statistics и сообщает о недоступности outlines.

| HTTP | Значение |
|---|---|
| 200 | Registered GeoJSON, no-store |
| 403 | Synthetic server opt-in disabled |
| 404 | Result или geometry выбранной версии отсутствуют |
| 422 | Invalid/extra query parameters |
| 503 | DB/role недоступны либо geometry display budget превышен |

SQL параметризован. Credentials/URI/provenance/run PK не выдаются. Новое
расширение аддитивно; прежние TG-25/26 routes и envelopes сохранены.

## Запуск и настройки

Node ≥22.12, проверено 24.12.0. Exact dependencies — package.json/package-lock.

```powershell
cd src/web
npm ci
npm run dev
```

Dev server 127.0.0.1:5173. FastAPI запускается отдельно из корня repo после приватной настройки
DSN и artifact roots. Нужен уже созданный TG-25 read-only LOGIN, член
`flood_reader`, а не owner БД. Пароль передаётся приватно через pgpass/PGPASSWORD;
подробнее [TG-25 configuration](tg25-api.md). Для локального Python DSN
указывает `host=127.0.0.1 port=55424`; `host=db` используется внутри Compose.
При отсутствии real результатов roots можно оставить `[]`. Сервер
не требует наличия научных outputs для отображения честного empty state.

```powershell
$env:FLOOD_API_DATABASE_URL = "host=127.0.0.1 port=55424 dbname=flood user=<readonly-login>"
$env:FLOOD_API_ALLOW_SYNTHETIC = "false"
$env:FLOOD_API_RASTER_ROOTS = "[]"
uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

| Environment | Default | Назначение |
|---|---|---|
| WEB_API_PROXY_TARGET | http://127.0.0.1:8000 | Dev/preview proxy /api и /tiles |
| VITE_API_BASE_URL | пусто | Same-origin API; для другого trusted origin нужны CORS/tile policy |
| VITE_ENABLE_SYNTHETIC_TESTS | false | Build-time разрешение test URL; само не включает test mode |
| VITE_BASEMAP_ENABLED | true | OSM geography context; false для изолированного benchmark |
| WEB_PORT | 8080 | Compose localhost port |

VITE_* публичны в bundle: DSN/passwords сюда не помещаются. API base/proxy
не допускают credentials/query/fragment/non-HTTP protocols. TileJSON template
проверяется на trusted API origin, точный route/run/data_kind/classes/256.
Для prefix согласовать XYZ_PUBLIC_BASE_URL; произвольный CDN не становится
доверенным. Production Docker использует same-origin proxy.

```powershell
npm run verify
npm run format:check
npm run preview
```

Compose запускается **из корня репозитория**, после настройки приватного `.env`
и существующего `API_ARTIFACTS_DIR` согласно TG-25/26. Для dev-режима frontend server и API запускаются в двух терминалах
и должны оставаться запущенными; Compose заменяет этот способ. Dev URL:
[http://127.0.0.1:5173](http://127.0.0.1:5173); preview после build —
[http://127.0.0.1:4173](http://127.0.0.1:4173).

```powershell
docker compose --profile web up --build -d web
```

Compose URL: [http://127.0.0.1:8080](http://127.0.0.1:8080).
Не менять volume/project name и не выполнять `down -v`.

Compose сохраняет API/DB/postgis_data. Web без data volumes, 127.0.0.1:8080,
UID 101, root read-only, /tmp tmpfs, cap_drop ALL, no-new-privileges.
Nginx проксирует только /api/v1 и /tiles к фиксированному api:8000.
Base images pinned digest. Frontend healthcheck и API /ready независимы.
CSP: self JS/fonts/connect, OSM images, no objects/frames/forms; style
unsafe-inline нужен Leaflet positioning и validated colours. nosniff,
frame denial, camera/microphone/geolocation disabled. Hashed assets cached,
index revalidated. TLS/public ingress — deployment; приложение не опубликовано.

OSM: [tile usage policy](https://operations.osmfoundation.org/policies/tiles/),
HTTPS, visible attribution, browser cache/Referer, без bulk/offline prefetch.
Сервис best-effort; отказ подложки показан отдельно от susceptibility.
Inter обслуживается локально, OFL сохранён в public/licenses.

Проверки/скриншоты: [tg28-verification.md](tg28-verification.md).
Передача: [tg28-handoff.md](tg28-handoff.md).
