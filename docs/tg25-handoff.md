# TG-25: пакет передачи TG-26…TG-31

Пакет: `/openapi.json` (API v1), [`tg25-api.md`](tg25-api.md),
[`tg25-verification.md`](tg25-verification.md), реальные HTTP synthetic примеры
и benchmark JSON. Программные интерфейсы реализованы; соседние задачи не
выполнены этим изменением. Распределение TG-26…31 ниже соответствует ранее
проверенной доске Taiga, подтверждённой пользователем в итоговом ревью.
Ограничение HTTP 401 при текущем чтении Taiga относится к независимой проверке
актуальных полных описаний US, а не к распределению задач.

## Неподвижные условия для всех потребителей

Хранить `data_kind/city/run_id/model_id/split_id/grid_id/grid_sha256/classification_id`
в состоянии, ссылках, отчётах и проверках воспроизводимости. Не сочетать latest
от разных запросов в один снимок: после Cities фиксировать выбранные run IDs.
Для boundaries фиксировать ID, kind и version. API v1 возвращает domain bbox,
не официальный городской полигон; version.boundaries содержит доступные
административные descriptors. Raw COG URI не являются публичным контрактом.

Default real, synthetic требует серверного opt-in и query parameter. Показывать
notice SYNTHETIC SOFTWARE TEST для всех synthetic views/reports. При 404/409/503
показывать состояние отсутствия/конфликта/недоступности; не подставлять mockups
или результаты другого data_kind. RF score подписывать некалиброванным score,
не вероятностью паводка. Signed SHAP, abs importance и проценты различаются.

## TG-26 — XYZ Tile Server: TiTiler/rio-tiler, COG

Tile server получает выбранные immutable city/run/model/grid/classification
identities и соответствующие COG из доверенного server-side storage registry.
Cities/Summary дают bbox расчётной сетки и legend. URI COG не передаются
клиентом как произвольный URL; сохраняются allowlist, read-only доступ,
разделение data_kind и ограничения z/x/y, кеша и ресурсов.

Draft route `/tiles/{city}/{z}/{x}/{y}.png` должен получить отдельный согласованный
контракт выбора run/layer/version, NoData/прозрачности, resampling и cache keys.
Палитра пяти классов должна соответствовать выбранной classification; визуальные
overview/resampling не изменяют аналитический pixel lookup Explain.
TG-25 не реализует XYZ, TiTiler или rio-tiler. TG-26 отвечает за tile rendering,
корректную геопривязку и проверку latency тайлов на целевом COG.

## TG-27 — экспорт PDF и GeoTIFF

GeoTIFF download уже работает: GET export с layer и run_id, response image/tiff,
ETag, Content-Length и version headers. При download проверять статус до
сохранения файла; JSON error не является TIFF. X-Run-ID percent-decode.
Проверить открытие в QGIS и сохранность CRS/NoData/class legend.

PDF extension point — тот же `format=pdf`, сейчас 501. Будущий генератор должен
потреблять фиксированные Summary/Compare/Explain snapshots, включать версии,
scope, границы, scientific caveats, provenance approval и synthetic notice.
Решение sync download vs async job с 202/Location, лимиты, retention и отдельные
job/error schemas должны оформляться как новое согласованное расширение.
Нынешний endpoint не обещает существования background job или PDF URL.

## TG-28 — Web GIS: React/Leaflet/Vite, интерактивная карта

Cities → версии результатов/bbox/границ; Summary → legend, пять class shares,
площади и scope; TG-26 → XYZ layers; Explain → выбранная точка; Compare →
сопоставимые города/районы. Web GIS фиксирует run IDs между запросами и слоями,
передаёт WGS84 lon/lat, показывает имена en/ru/kk и состояния отсутствия данных.
OpenAPI и synthetic HTTP JSON служат контрактами интеграции; UI, React/Leaflet/Vite
и browser tests не реализуются в TG-25.

Проверка: click → Explain той же клетки/run, legend соответствует слою;
NoData/ambiguous/missing_boundaries не превращаются в нулевой score;
без real outputs видны четыре города и отсутствие модели. CORS origins
настраиваются явно; UI не получает credentials или raw storage URI.

## TG-29 — поиск по адресу и координатам

Поиск координат валидирует конечные WGS84 lon/lat и передаёт их карте/Explain.
Поиск адреса получает кандидатов от отдельно выбранного geocoder, сохраняет
confidence/ambiguity и даёт пользователю выбрать место до запроса Explain.
Выбранные city/run/data_kind передаются явно; отсутствие coverage/границ
не означает отсутствие подверженности территории за областью исследования.

TG-25 предоставляет coordinate lookup Explain и безопасные ошибки, но не
геокодирует адреса, не вызывает внешних провайдеров и не принимает произвольные
URL. Контракт provider credentials, rate limits, языка и неоднозначных адресов
относится к TG-29.

## TG-30 — объяснение подверженности территории через SHAP

Explain отдаёт **конкретную ячейку**: некалиброванный RF score, класс, base value,
signed phi по всем факторам, abs importance/share_percent и additivity checks.
Не заменять точку районным средним. Для территориальных агрегатов Compare
отдаёт сохранённые TG-24 `shap_statistics`: coverage, mean_base/mean_score,
signed_mean и отдельный mean_absolute по факторам с явным scope/boundary_id.
`mean(abs(phi))` не равно `abs(mean(phi))`; signed mean и importance различаются.

`shap_status=unavailable` и `shap_statistics=null` означают отсутствие сохранённого
агрегата, а не нулевое влияние. Объяснения сохраняют версии модели, сетки,
границ и data_kind. Новая модель/сетка/классификация → новые immutable IDs/run.
TG-30 отвечает за панель и корректную интерпретацию вкладов; TG-25 не реализует
её UI, научную валидацию или новое обучение.

## TG-31 — сравнение городов и районов

Использовать `/api/v1/compare` с 2–4 aligned city/run/boundary selections.
Ответ сохраняет envelope `{comparable,protocol,items}`; каждый item содержит
version/scope, площади и пять классов, `city`, `class_share` с ключами
very_low/low/moderate/high/very_high и сохранённые агрегированные SHAP statistics.
Top factors определяются по mean_absolute, signed_mean отдельно показывает
среднее направление влияния. Агрегат относится ровно к выбранному run и scope.

Для разных результатов требуется принятый domain/valid-mask протокол по bundle
hashes и одинаковые model/split/classification/SHAP assumptions/background.
409 означает несопоставимость, 404 — отсутствие результата. При отсутствии
агрегатов показывать их недоступность, сохраняя доступное сравнение классов;
не подставлять synthetic, другой район или нули. Пример software approval
в тестах не является научным разрешением сравнивать реальные города.

TG-31 отвечает за сравнение/графики и их browser acceptance, включая совпадение
долей с растрами, версии и пустые состояния. Для целевой среды повторить HTTP
benchmark с median/p95/max/N/concurrency/warmup/error rate. Synthetic loopback
измерения TG-25 не являются production-performance evidence.
