# TG-26: передача TG-28 Web GIS и TG-32 Layers

Пакет: OpenAPI `/openapi.json`, `tg26-tile-server.md`,
`tg26-verification.md`, factual synthetic TileJSON/PNG и benchmark JSON.
TG-28/TG-32 этим изменением не реализованы.

## TG-28 — React/Leaflet/Vite Web GIS

Порядок интеграции: Cities → выбранный immutable run → Layers → TileJSON →
Legend и XYZ. Закрепить data_kind/city/run/model/split/grid/grid_sha256/
classification identities. В TileJSON поле `result_version` совпадает с
`version` в Cities/Summary/Explain/Legend. TileJSON standard version — строка,
contract_version — tg26-v1. Не соединять latest tiles с другим latest Explain.

URLs по умолчанию относительны к API origin. Для отдельного frontend origin
prefix добавляется через доверенный API base, либо оператор настраивает
XYZ_PUBLIC_BASE_URL. CORS origins и If-None-Match разрешаются явно, credentials
или storage URI во frontend не передаются.

```javascript
const apiOrigin = "http://127.0.0.1:8000";
const selection = new URLSearchParams({run_id: selectedRun, layer: "classes"});
const tilejsonUrl = `${apiOrigin}/api/v1/tiles/${city}/tilejson.json?${selection}`;
const response = await fetch(tilejsonUrl);
if (!response.ok) throw new Error(`TileJSON unavailable: ${response.status}`);
const metadata = await response.json();
const tileTemplate = metadata.tiles[0].startsWith("/")
  ? apiOrigin + metadata.tiles[0]
  : metadata.tiles[0];
L.tileLayer(tileTemplate, {
  minZoom: metadata.minzoom,
  maxZoom: metadata.maxzoom,
  tileSize: metadata.tile_size,
  bounds: [[metadata.bounds[1], metadata.bounds[0]],
           [metadata.bounds[3], metadata.bounds[2]]]
}).addTo(map);
```

Пример — integration fragment, не выполненный frontend. Для Leaflet default
256 используйте default tile_size=256. При 512 согласуйте zoomOffset/retina
семантику клиента и XYZ matrix: серверный tile_size меняет число pixels того
же tile extent, а не z/x/y. Не включайте detectRetina до browser acceptance.

Слои classes и rf_score различаются: classes nearest соответствует сохранённой
категории; score bilinear/average — display interpolation, не Explain score.
На низком zoom отдельные классы/NoData islands могут исчезать; площади берутся
из Summary, точные значения и SHAP — из Explain. Прозрачность не означает Very low.
RF sampling score не подписывается «вероятностью паводка».

Проверки TG-28: слои/legend одного run; pixel click сверяется с Explain на
detail zoom; четыре города без real models дают честное отсутствие результатов;
403/404/422/503 и tile errors не заменяются synthetic/mock слоем. Bounds —
расчётный footprint, не официальный городской полигон. Synthetic UI имеет
явный notice SYNTHETIC SOFTWARE TEST.

## TG-32 — Layers

Текущие доступные layer IDs: classes/rf_score, только при наличии их TG-24
assets и valid mask. AHP/FR/SHAP/factors не публикуются и не объявляются
готовыми. В частности, `source_files` в metadata не является регистрацией
доступного слоя. Не читайте произвольные пути факторов из provenance.

Сохранить расширяемую форму Layers: contract_version, version, zoom/size limits
и array descriptors `{id,unit,resampling,overview_policy,tilejson,legend}`.
При добавлении layer расширяется серверный allowlist/typed layer ID и
проверяется его registry mapping; клиент не передаёт filename, URL или expression.
Новые metadata fields добавляются совместимо, breaking changes требуют новой
версии контракта. Unknown layer сейчас возвращает 422, отсутствующий asset
известного слоя — 404, недоступный зарегистрированный файл — 503.

Для каждого нового layer требуется принятая запись со следующими условиями:

| Поле/условие | Требование |
|---|---|
| Identity | Точные data_kind/city/run/model/grid/classification/asset SHA |
| Registration | Доверенные bundle/filename/role, immutable COG и valid mask |
| Value semantics | Явные unit/output_space, categorical либо continuous |
| Grid | CRS/affine/shape, NoData и coverage; никакой скрытой подмены сетки |
| Display protocol | Resampling, overview method, palette reference и accepted range/breaks |
| Privacy/security | Тот же resolver, no client URLs, bounded resource limits |
| Acceptance | Palette/NoData/CRS/identity/cache invalidation и HTTP benchmark |

AHP/FR используют свои score spaces и classification, а не RF score thresholds.
SHAP сохраняет знак и единицу class_1_rf_score; отрицательные значения не
обрезаются в [0,1]. Для diverging palette/range нужен утверждённый display
protocol. TG-22 SHAP GeoTIFF не всегда COG: publish отдельный зарегистрированный
immutable COG derivative с сохранением original asset hash/provenance, без
runtime конвертации или потери signed values.

Входные факторы требуют собственной регистрации COG и физических units,
numeric/categorical semantics и принятых display settings. Категории всегда
nearest; continuous resampling выбирается по смыслу данных и документируется.
Нет принятых real assets — нет real layer. Никогда не подменять real synthetic.

PNG cache key должен включать все новые display parameters и identities.
Отдельные Uvicorn workers имеют отдельные PNG caches и render process pools.
Внутри одного API worker PNG cache общий для его rendering processes;
GDAL caches/Readers принадлежат каждому rendering process. Redis/CDN cache
не реализован. Перед deployment повторить cold/warm
нагрузку на target storage/CPU и измерять maximum и долю >1s наряду с p95.
