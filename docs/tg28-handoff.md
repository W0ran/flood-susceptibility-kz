# TG-28 — передача Web GIS

Сохранять immutable city/data_kind/run/model/split/grid/grid_sha256/classification
и boundary ID/kind/version, runtime guards, AbortController и race isolation.
NoData/no_results/409/503 не заменяются mock fallback.

| Задача | Граница и контракт |
|---|---|
| TG-29: адрес/координаты | Добавить search в область Figma над городами. Geocoder/ambiguity/coordinate entry не реализованы. Point clicks уже WGS84; outside coverage не означает низкую подверженность. |
| TG-30: SHAP | Сейчас только source-cell class/score. Полная панель использует signed phi, отдельно abs normalized shares, тот же run и additivity. Нельзя подменять точку районным средним. |
| TG-31: сравнение | Compare disabled. Требуются TG-25 comparability envelope и approved protocol. District ranking одного run не разрешает сравнивать города/модели. |
| TG-32: layers | Сейчас registered classes, layer card — индикатор. Расширять typed allowlist, units/palette/resampling/URI policy. GeoJSON districts — administrative selection, не новая научная модель. |
| TG-34: mobile | Только basic responsive 760/375 px. Bottom sheets/mobile navigation/search/sharing не реализованы. |
| TG-27: отчёты | Export buttons отсутствуют. Использовать fixed version/scope, synthetic notice; не выдавать display PNG за analytical GeoTIFF. |

Figma пользователя — основной дизайн; старые PNG сохранены как история TG-13.
Все новые UI strings — EN/RU/KK с сохранением языка. Administrative names
из source не заменяются выдуманными переводами районов. Не добавлять новые
comments/docstrings при текущем требовании пользователя.

Перед интеграцией выполнять npm verify, format check, browser tests с настоящими
API/PostGIS/tiles, Python regression и browser benchmark на target infrastructure.
Production metrics на реальных accepted assets пока не подтверждены.
