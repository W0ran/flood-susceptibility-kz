# TG-28 — фактическая проверка

Работа начата 16 декабря; финальный повторный прогон 17 декабря 2026, Asia/Qyzylorda, Windows Local / PowerShell.
Worktree `C:/Users/zhand/.codex/worktrees/tg28-web-gis/flood-susceptibility-kz`,
ветка `TG-28-web-gis`, база актуальной origin/TG-26-tile-server:
`8def766448117ff9c0d3e5aaa62d6c05f22ad444`. Remote heads обновлены перед
созданием; PR #8 fetched отдельным ref. HEAD остаётся базовым commit. Remote SHA TG-26 повторно проверен
17 декабря через read-only git ls-remote и совпадает с базой.
Commit/push/PR/merge и изменения Taiga не выполнялись.

## Источники и приёмка

Taiga API проекта вернул HTTP 401 NotAuthenticated. Полный текущий US-28
независимо недоступен. Основание — задание пользователя, requirements FR1/FR7,
TG-25/26 handoff, TG-13 branch/PR #8 и предоставленный пользователем Figma.
Figma просмотрена без входа: RU `4:59557`, KK `4:71769`, EN `4:83213`,
loading `4:71312`; 17 декабря — дополнительные сценарии акимата `4:61465`,
исследователя `4:61692` и сравнение `4:69110`. Их функции вне TG-28;
общая оболочка учтена. Новая Figma имеет приоритет над старыми PNG.
Подробная traceability: [tg28-web-gis.md](tg28-web-gis.md).

| Требование | Фактическое свидетельство |
|---|---|
| React/TypeScript/Leaflet/Vite | Production build, lazy map chunk, exact lockfile |
| Четыре города | Canonical catalogue, кнопки 2×2, browser city-change tests |
| Настоящий Tile Server | Browser PNG requests через настоящий FastAPI/PostGIS/rio-tiler |
| Пять классов и динамическая легенда | Stored classification/colours, guards и сравнение API/UI |
| Выбор района | List/select/GeoJSON polygon, keyboard Enter, точные Summary shares |
| Ranking | Один run/boundary version, High + Very high, null coverage без ранга |
| Zoom/pan/fit | Browser mouse drag, zoom buttons и fit controls |
| Загрузки/ошибки/пустота | Real absence, tile/API failures, retry, version mismatch, races |
| EN/RU/KK | Все message keys, screenshots трёх языков, persistence/reload |
| Дизайн Figma | Белая шапка 64 px, panel 320 px, Inter, hierarchy, controls; manual screenshot review + layout assertions |
| Responsive/accessibility | 760/375 overflow checks, axe WCAG A/AA/2.1 AA без нарушений на проверенном экране |
| ≤3 секунды | Все 20 измеренных city loads, maximum ≤3000 ms |
| Научная корректность | Default real, explicit test gates, immutable identities, source-cell Explain |
| API compatibility | Additive bounded GeoJSON; прежние 582 tests проходят |
| Docker/security | Production Nginx/API/PostGIS HTTP smoke, CSP/nosniff, UIDs/read-only mounts |

## Итог тестов

| Проверка | Результат |
|---|---|
| Полный pytest TG-20–28 | 596 passed, 5 deselected, 1646 warnings in 394.92s (0:06:34) |
| Прежние тесты | Все 582 TG-20–26, включая настоящие PostGIS tests |
| Новые Python tests | 14, включая launcher browser suite |
| Финальный TG-28 после усиления таймера | 14 passed, 803 warnings in 178.07s (0:02:58) |
| Покрытие API | 92.26%, обязательный порог 70% выполнен |
| Новый boundary_map.py | 100% statement coverage в полном прогоне |
| Vitest unit/integration/style | 43 passed, 3 files |
| Playwright | 20 passed: Chromium 14, Firefox 3, WebKit 3; retries=0, skipped=0, unexpected=0 |
| TypeScript / ESLint | Успешно, warnings=0 |
| Production build | Успешно; main около 352 kB / 107 kB gzip, map около 152 kB / 45 kB gzip |
| Prettier | format check успешен |
| Ruff check / format | Успешно, format check успешен |
| npm audit | 0 vulnerabilities |
| pip check | No broken requirements found |
| git diff --check | Exit 0 |

5 network tests штатно deselected прежней pytest configuration. Destructive
PostGIS tests не пропущены. Предупреждения полного прогона — deprecation и
fixture warnings, они не скрывались и не переводились в успешные assertions.
Coverage parent process не измеряет все native/child render operations;
они проверены HTTP assertions и browser E2E.

Версии: Node 24.12.0, Python 3.11.9, React/React DOM 19.3.1, TypeScript 5.9.3,
Leaflet 1.9.4, Vite 8.4.4, Zod 4.6.7, Vitest 5.1.2, ESLint 10.17.0,
Playwright 1.66.0, Inter 5.3.2. Chromium 160.0.8195.19, Firefox build 1586
(162.0), WebKit build 2405 (27.2). WebKit engine test не является проверкой
полного приложения Safari на macOS/iOS.

## Данные и реальный HTTP стек

Контейнер `flood-tg28-test`, PostGIS pinned image TG-24, localhost:55430,
tmpfs. Четыре разные disposable DB: flood_storage_test/flood_api_test/
flood_tiles_test/flood_web_test. Schema reset требует `_test`, явного
synthetic_test_only и отличия TG-28 DB от TG-24/25/26. Production TG-24
на 55424 и её volume не использовались. API role SELECT-only; owner только
для setup/fixtures. Секреты хранились вне worktree и не передавались Node.

Четыре synthetic COG сцены 1024×1024, 30 m, tiled 256, overviews [2,4,8],
DEFLATE, UTM 42N (Petropavl) и 39N (Oral/Atyrau), 40N (Kulsary), размещены около
географических центров из config/cities.yaml исключительно для software tests.
Это seeded random display inputs, **не RF predictions городов**. District
polygons тоже synthetic, явно названы; две версии north/south/empty на город.
Class counts/zonal shares вычислены существующим TG-24 по этим растрам,
не вписаны в UI. Synthetic TG-22 bundle нужен для positive source-cell Explain.
Полный pytest обучает только предусмотренные маленькие synthetic RF fixtures.
Научное обучение и изменение исходных геоданных не выполнялись.

Браузеры получают настоящий catalogue/metadata/statistics/GeoJSON и PNG.
Fault tests намеренно перехватывают отдельные responses для 503, mismatch и
delay; они отдельно проверяют fail-closed behavior, не заменяют happy-path API.

Docker smoke: web Nginx UID 101 + FastAPI UID 10001, оба healthy. Через proxy:
index/Cities/GeoJSON/TileJSON/PNG 200, ETag 304, absent real Summary 404;
CSP/nosniff проверены. Temporary URI rewrite выполнялся только в TG-28 synthetic
DB для Linux mounts и восстановлен в finally. Smoke containers удалены. Первый запуск встретил занятый 55431;
итоговый smoke использует автоматически выбранные свободные loopback ports,
не останавливая чужой процесс. Образы пересобраны 17 декабря.

## Загрузка города ≤3 s

Фактический [JSON report](tg28-browser-benchmark-synthetic.json), включая 20 raw
samples и tile counts. Timestamp UTC: 2026-12-17T07:22:59.084Z.
Loopback HTTP/1.1, один browser client, Chromium 160.0.8195.19,
viewport 1440×900, DPR 1, 4 города ×5 последовательных загрузок, warm-up 0.
Каждый load в новом browser context, поэтому browser asset cache свежий.
API/server/OS caches уже прогреты предшествующими tests; physical cold-storage
performance не заявляется. Внешняя OSM подложка отключена, network throttling нет.
Один Uvicorn API process, 4 render workers; API и load generator
на одной Windows машине с 12 logical CPUs. Финальный dataset получен при
`pytest tests/web` без дополнительного `--cov`; полный coverage-прогон отдельный.

Timer: navigation start до in-page MutationObserver mark после catalogue,
pinned metadata, district summaries, GeoJSON, loaded fonts и complete/naturalWidth>0
у всех initial Leaflet PNG images. Включает JS/CSS/fonts. Playwright продолжает
независимо проверять ready state; `observed_ms` отдельно сохраняет время
внешнего наблюдения с polling overhead. Оба времени обязаны быть ≤3000 ms;
прежний внешний критерий сохранён вместе с более точной внутристранничной меткой. Критерий проверен по каждому
maximum, а не подменён p95. Nearest-rank p95 при N=5 совпадает с maximum.

| Город | Loads | Median ms | p95 ms | Maximum ms | >3s | HTTP errors |
|---|---:|---:|---:|---:|---:|---:|
| petropavl | 5 | 1132.40 | 1199.20 | 1199.20 | 0 | 0 |
| oral | 5 | 1047.40 | 1108.90 | 1108.90 | 0 | 0 |
| kulsary | 5 | 995.20 | 1069.90 | 1069.90 | 0 | 0 |
| atyrau | 5 | 1008.30 | 1070.50 | 1070.50 | 0 | 0 |

Максимум external observed_ms: 1591.80 ms.
Ошибок/превышений нет. Это **synthetic software benchmark**, не production
performance реальных городов. Отсутствующие real results проверены отдельным
empty-state flow; загрузка реальных susceptibility maps пока не измерялась.
Для production повторить нагрузку на target CPU/storage/accepted assets,
включая basemap network и realistic concurrent visitors.

Первый повторный прогон 17 декабря: 595 passed / 1 failed. Серия из 20
загрузок была оборвана общим 30-секундным timeout одного test. Trace также
показал задержку внешнего polling между готовностью карты и чтением таймера.
Неудачные лог/XML/trace сохранены в приватных checks/recovery-20261217.
Harness разделён на четыре независимых city cases по пять загрузок, без
увеличения timeout или retries. Время реальной готовности фиксируется внутри
страницы; external observed_ms сохраняется отдельно и тоже обязано быть ≤3000 ms.
Прежняя внешняя граница не ослаблена. Порог 3000 ms, все 20
загрузок, fresh contexts, полная статистика/шрифты/PNG и error=0 обязательны.
Финальный JSON относится к повторному прогону исправленного измерения.
Runtime приложения при этом не менялся.

## Безопасность и финальный аудит

SQL parameters/readonly role, URI resolver и raster safety TG-25/26 сохранены.
Новый endpoint отдаёт только registered districts одного run/version; bounded
features/vertices/JSON, no arbitrary spatial SQL или remote resources.
Frontend Zod guards проверяют finite numbers, palette, counts/areas/fractions,
versions и GeoJSON. Tile URLs требуют trusted API origin и pinned parameters;
credentials/redirects запрещены. Error body/URI/provenance не отражаются в DOM.
React text и textContent tooltip исключают HTML injection. Нет analytics,
geolocation, адресного провайдера, внешних fonts или browser DB credentials.

Исправлены обнаруженные дефекты: encoded XYZ placeholders; оставшийся map
listener после layer.off/remove; промежуточный stale snapshot; invalid config,
оставлявшая blank screen; отсутствие historical run в bounded catalogue;
absolute accessibility text, расширявший full-page screenshot за viewport;
zoom/fade animation races. Gesture test ожидает фактического сдвига перед mouseup
и начинает pan вне интерактивных polygons; Back/Forward проверяются отдельно.
Tests не ослаблялись: maximum assertion, error states, race и exact shares сохранены.

AST/tokenize проверяют новые Python source/tests; TypeScript scanner — новые
JS/TS/TSX. Новых comments/docstrings/TODO нет; исходные комментарии TG-20–26
и Inter license сохранены. Итоговый secret scan включает изменённые файлы и
production bundles. Node_modules/build outputs/private files не включены в Git.

## Скриншоты и дизайн

Фактические screenshots работающего приложения, не Figma exports:

- [Real absence, RU](screenshots/tg28/tg28-real-empty-ru.png)
- [Synthetic city, RU](screenshots/tg28/tg28-synthetic-city-ru.png)
- [Synthetic city, KK](screenshots/tg28/tg28-synthetic-city-kk.png)
- [Synthetic city, EN](screenshots/tg28/tg28-synthetic-city-en.png)
- [Responsive 760](screenshots/tg28/tg28-responsive-760.png)
- [Injected tile failure](screenshots/tg28/tg28-tile-error.png)

Desktop screenshots 1440×900, responsive 760×900. OSM отключена для
воспроизводимости. Дизайн проверен по Figma hierarchy/dimensions/fonts/controls
и просмотром PNG; pixel equality с illustrative map не заявляется. Distinct
scientific palette и явные unavailable states — намеренные корректные отличия.

## Воспроизведение

```powershell
pip install -r requirements.txt
cd src/web
npm ci
npx playwright install chromium firefox webkit
npm run verify
npm run format:check
```

Из корня repo создать четыре **отдельные disposable** PostGIS DB, передать owner
password приватно через PGPASSWORD/pgpass и задать TG24/TG25/TG26/TG28_TEST_DATABASE_URL.
Каждый соответствующий TGxx_ALLOW_SCHEMA_RESET=synthetic_test_only;
TG28_RUN_BROWSER_E2E=1. Browser launcher приватно строит fixture manifest и
стартует production-default и synthetic build на 5178/5179; это test-only gates.

```powershell
python -m pytest -q --cov=src/api --cov-report=term-missing --cov-fail-under=70
python -m ruff check .
python -m ruff format --check .
python -m pip check
git diff --check
```

Optional TG28_SCREENSHOT_DIR и TG28_BROWSER_REPORT сохраняют screenshots/JSON.
Обычный pytest без явных test DSN не запускает destructive tests; CI имеет
отдельный browser job с тремя engines. Windows запуск должен разрешать atomic
hard links существующих TG-22 fixtures. Два preview builds намеренно используют
разные ports/output directories; второй обходит только dev command lock Vite.
Запуск приложения/Compose и конфигурация: [tg28-web-gis.md](tg28-web-gis.md).

## Локальный осмотр на этой машине

После финальной проверки оставлен только собственный disposable контейнер
`flood-tg28-test` на 55430; TG-24 остаётся отдельным и healthy. Приватный helper
`tg28-development/local_api.py` находится вне публикуемого worktree и читает
существующий тестовый SELECT-only LOGIN из приватного файла, не печатая секреты.
Обычный запуск helper — real-only; пустые реальные результаты ожидаемы.
Команды проверены через настоящий Vite proxy: index/Cities 200, четыре города
без real outputs, real Summary 404, synthetic Summary 403 при выключенном opt-in.
Включённый explicit synthetic запуск также проверен HTTP 200 и Chromium:
на 760/375 zoom доступен после прокрутки и действительно загружает новые tiles.
Временные dev/API процессы после smoke остановлены; для осмотра запустить команды ниже.

Терминал 1, PowerShell:

```powershell
Set-Location C:/Users/zhand/Documents/ChatGPT/flood-susceptibility-kz-tg20
& ./tg26-development/.venv/Scripts/python.exe ./tg28-development/local_api.py
```

Терминал 2:

```powershell
Set-Location C:/Users/zhand/.codex/worktrees/tg28-web-gis/flood-susceptibility-kz/src/web
npm run dev
```

Открыть [http://127.0.0.1:5173](http://127.0.0.1:5173). API — 8000.
Остановка обоих foreground процессов — Ctrl+C в их терминалах. На Windows
render workers при Ctrl+C вывели KeyboardInterrupt в локальную консоль; API
завершился и освободил порт. HTTP error envelopes не раскрывают эти traces.

Для **явно обозначенного synthetic software test** перезапустить API helper
с `--synthetic`, а в frontend терминале задать
`$env:VITE_ENABLE_SYNTHETIC_TESTS="true"` перед `npm run dev`.
URL: `http://127.0.0.1:5173/?city=petropavl&data_kind=synthetic_test`.
Это те же зарегистрированные test rasters, не научные результаты; banner обязателен.
После проверки удалить frontend env через `Remove-Item Env:VITE_ENABLE_SYNTHETIC_TESTS`.
Не останавливать/пересоздавать disposable DB до осмотра: tmpfs fixtures исчезнут;
в этом случае восстановить стенд через guarded tests. Приватный helper не нужен
для обычной установки: независимые команды API/Compose находятся в tg28-web-gis.md.

## Восстановление после остановки

17 декабря обе копии сверены по SHA-256 до синхронизации. Исходный код
совпадал полностью; различались только документация и JSON предыдущего benchmark.
Резервная копия всех изменённых файлов обеих копий и manifest сохранены вне
публикуемого worktree: `tg28-development/recovery-20261217/`. Сохранена новая
документация из staging и свежие результаты проверок из worktree.
Незакоммиченные изменения не потеряны.

## Git и ограничения

60 файлов: 8 изменённых tracked + 52 новых untracked. Все изменения unstaged;
index пустой, HEAD = база. TG-24/TG-25/TG-26 worktrees чистые.
Полный окончательный список файлов (`git status --short --untracked-files=all`):

```text
 M .dockerignore
 M .env.example
 M .github/workflows/ci.yml
 M README.md
 M compose.yaml
 M docs/README.md
 M prototype/README.md
 M src/api/main.py
?? docker/web.Dockerfile
?? docker/web.nginx.conf
?? docs/screenshots/tg28/tg28-real-empty-ru.png
?? docs/screenshots/tg28/tg28-responsive-760.png
?? docs/screenshots/tg28/tg28-synthetic-city-en.png
?? docs/screenshots/tg28/tg28-synthetic-city-kk.png
?? docs/screenshots/tg28/tg28-synthetic-city-ru.png
?? docs/screenshots/tg28/tg28-tile-error.png
?? docs/tg28-browser-benchmark-synthetic.json
?? docs/tg28-handoff.md
?? docs/tg28-verification.md
?? docs/tg28-web-gis.md
?? src/api/boundary_map.py
?? src/web/.env.example
?? src/web/.gitignore
?? src/web/.prettierignore
?? src/web/README.md
?? src/web/app/App.tsx
?? src/web/app/MapView.tsx
?? src/web/app/api.ts
?? src/web/app/components.tsx
?? src/web/app/config.ts
?? src/web/app/contracts.ts
?? src/web/app/i18n.ts
?? src/web/app/main.tsx
?? src/web/app/model.ts
?? src/web/app/styles.css
?? src/web/app/use-data.ts
?? src/web/eslint.config.js
?? src/web/index.html
?? src/web/package-lock.json
?? src/web/package.json
?? src/web/playwright.config.ts
?? src/web/public/favicon.svg
?? src/web/public/licenses/Inter-OFL.txt
?? src/web/tests/app.test.tsx
?? src/web/tests/contracts.test.ts
?? src/web/tests/e2e/basic.spec.ts
?? src/web/tests/e2e/helpers.ts
?? src/web/tests/e2e/performance.spec.ts
?? src/web/tests/e2e/point.spec.ts
?? src/web/tests/e2e/safety.spec.ts
?? src/web/tests/fixtures.ts
?? src/web/tests/setup.ts
?? src/web/tests/style.test.ts
?? src/web/tsconfig.json
?? src/web/vite.config.ts
?? src/web/vitest.config.ts
?? tests/web/conftest.py
?? tests/web/test_web_boundaries.py
?? tests/web/test_web_browser.py
?? tests/web/test_web_http.py
```

Tracked diff stat (новые untracked файлы перечислены выше):

```text
 .dockerignore            | 11 ++++++++++
 .env.example             |  1 +
 .github/workflows/ci.yml | 56 ++++++++++++++++++++++++++++++++++++++++++++++++
 README.md                |  2 ++
 compose.yaml             | 19 +++++++++++++++-
 docs/README.md           |  6 ++++++
 prototype/README.md      |  6 +++++-
 src/api/main.py          |  2 ++
 8 files changed, 101 insertions(+), 2 deletions(-)
```

Нет real RF outputs, поэтому production UI честно показывает отсутствие результатов.
Taiga criteria ограничены 401. Полноценная mobile версия, search/SHAP panel/
compare/extended layers/PDF не реализованы. Geometry budget требует будущего
принятого упрощения/vector service для очень сложных boundaries, не самовольного
изменения геоданных. Browser IDs ограничены safe JS integers; большие IDs
отклоняются без округления. Public HTTPS/auth/CDN deployment и real performance
не подтверждаются этими локальными synthetic tests.

GitHub Actions workflow подготовлен, но remote CI не запускался без push.

Код готов к review и последующей публикации после подтверждения пользователя;
commit/push/PR/merge/status changes не выполнены.
