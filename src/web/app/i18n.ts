export type Language = "en" | "ru" | "kk";
const en = {
  search: "Search",
  placeholder: "Address or coordinates",
  hint: "Street and house number or latitude, longitude",
  addresses: "Addresses",
  areas: "Districts",
  chooseDistrict: "Select a district",
  notFound: "Address not found",
  checkAddress: "Check the city, spelling and house number.",
  invalidPoint: "Use latitude (−90…90), longitude (−180…180).",
  searching: "Searching…",
  searchFailed: "Could not load the address index. Check your connection.",
  explainFailed: "Could not retrieve the source cell. Try again.",
  polar: "This latitude is outside the map projection.",
  refine: "First 10 matches. Add the house number to refine.",
  clear: "Clear search",
  geometryUnavailable:
    "District outlines are unavailable. Use the district list to select statistics.",
  noTestResults: "Test results are not available for this city",
  noTestResultsDetail:
    "This explicitly synthetic test environment has no registered result for the selected city.",
  map: "Map",
  compare: "Compare cities",
  about: "About the model",
  comingSoon: "Not available yet",
  language: "Interface language",
  city: "City",
  result: "Result version",
  boundaryVersion: "District boundaries",
  susceptibility: "Flood susceptibility",
  districts: "Districts by high-risk share",
  rankingNote: "High + very high as a share of valid mapped area.",
  district: "District",
  allDistricts: "City analysis area",
  layers: "Layers",
  layer: "Susceptibility",
  loading: "Loading city map…",
  noResults: "Real results are not available yet",
  noResultsDetail:
    "No accepted model result has been published for this city. The basemap is geographical context only.",
  unavailable: "City data could not be loaded",
  retry: "Try again",
  requestId: "Request ID",
  noDistricts: "District statistics are not available for this result.",
  incomplete:
    "Incomplete district list. Missing statistics are not treated as zero.",
  noCoverage: "No valid coverage",
  missingStatistics: "Statistics unavailable",
  partialRanking: "Ranking of available districts only.",
  selectedDistrict: "Selected district",
  statistics: "Area by susceptibility class",
  area: "Valid mapped area",
  highShare: "High + very high",
  domain: "Analysis area",
  administrative: "Administrative district",
  scopeNote:
    "Shares refer to valid mapped area, not flood probability. Analysis extent is not a city boundary.",
  noLayer: "The susceptibility raster is not registered for this result.",
  tileError:
    "Some map tiles could not be loaded. The displayed coverage may be incomplete.",
  basemapError:
    "Basemap unavailable. Susceptibility results are independent of the basemap.",
  mapLoading: "Loading susceptibility tiles…",
  mapReady: "Map loaded",
  fit: "Show full mapped area",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  mapLabel: "Interactive city map",
  pointHint:
    "Click the map to see the class, RF score and factor contributions for a source cell.",
  point: "Selected point",
  pointLoading: "Reading the source cell…",
  pointUnavailable: "No point result is available here.",
  pointScore: "RF sampling score",
  scoreNote: "Uncalibrated score; not a probability of a future flood.",
  pointClass: "Susceptibility class",
  coordinates: "Coordinates",
  close: "Close",
  synthetic: "SYNTHETIC SOFTWARE TEST — not city predictions",
  selectionError: "This map link or application configuration is invalid.",
  versionError:
    "Result versions or data contracts do not match. The map has been withheld.",
  versions: "Result identity",
  run: "Run",
  model: "Model",
  grid: "Grid",
  gridHash: "Grid SHA-256",
  classification: "Classification",
  split: "Split",
  kind: "Data kind",
  aboutText:
    "FloodMap KZ displays accepted susceptibility results for Petropavl, Oral, Kulsary and Atyrau. The five classes and their thresholds belong to the selected model result.",
  aboutDetail:
    "Districts are ranked within one result and boundary version, by the share of High + Very high classes. Missing coverage remains unavailable. Low-zoom tiles are a display overview; use the stored statistics for areas.",
  truncatedRuns:
    "The catalogue contains only the most recent published versions.",
  km2: "km²",
  unavailableValue: "Unavailable",
  loadingCatalogue: "Loading cities…",
  home: "Open the city map",
  class1: "Very low",
  class2: "Low",
  class3: "Moderate",
  class4: "High",
  class5: "Very high",
};
type Messages = typeof en;
const ru: Messages = {
  search: "Найти",
  placeholder: "Адрес или координаты",
  hint: "Улица и дом или широта, долгота",
  addresses: "Адреса",
  areas: "Районы",
  chooseDistrict: "Выбрать район",
  notFound: "Адрес не найден",
  checkAddress: "Проверьте город, название улицы и номер дома.",
  invalidPoint: "Введите широту (−90…90), затем долготу (−180…180).",
  searching: "Поиск…",
  searchFailed: "Не удалось загрузить адреса. Проверьте соединение.",
  explainFailed: "Не удалось получить данные ячейки. Повторите запрос.",
  polar: "Эту широту нельзя показать на карте.",
  refine: "Первые 10 совпадений. Уточните номер дома.",
  clear: "Очистить поиск",
  geometryUnavailable:
    "Контуры районов недоступны. Статистику можно выбрать в списке районов.",
  noTestResults: "Тестовых результатов для этого города нет",
  noTestResultsDetail:
    "В этом явно синтетическом тестовом окружении нет зарегистрированного результата для выбранного города.",
  map: "Карта",
  compare: "Сравнение городов",
  about: "О модели",
  comingSoon: "Пока недоступно",
  language: "Язык интерфейса",
  city: "Город",
  result: "Версия результата",
  boundaryVersion: "Границы районов",
  susceptibility: "Подверженность паводкам",
  districts: "Районы по доле высоких классов",
  rankingNote: "Высокий + очень высокий: доля площади с валидными данными.",
  district: "Район",
  allDistricts: "Расчётная территория города",
  layers: "Слои",
  layer: "Подверженность",
  loading: "Загрузка карты города…",
  noResults: "Реальных результатов пока нет",
  noResultsDetail:
    "Для этого города ещё не опубликован принятый результат модели. Подложка показывает только географический контекст.",
  unavailable: "Не удалось загрузить данные города",
  retry: "Повторить",
  requestId: "ID запроса",
  noDistricts: "Для этого результата районная статистика недоступна.",
  incomplete:
    "Список районов неполный. Отсутствующая статистика не считается нулевой.",
  noCoverage: "Нет валидного покрытия",
  missingStatistics: "Статистика недоступна",
  partialRanking: "Ранжированы только доступные районы.",
  selectedDistrict: "Выбранный район",
  statistics: "Площадь по классам подверженности",
  area: "Площадь с валидными данными",
  highShare: "Высокий + очень высокий",
  domain: "Расчётная территория",
  administrative: "Административный район",
  scopeNote:
    "Доли относятся к площади с валидными данными, а не к вероятности паводка. Расчётная территория не является границей города.",
  noLayer: "Растр подверженности не зарегистрирован для этого результата.",
  tileError:
    "Часть тайлов не загрузилась. Отображаемое покрытие может быть неполным.",
  basemapError:
    "Подложка недоступна. Результаты подверженности не зависят от подложки.",
  mapLoading: "Загрузка тайлов подверженности…",
  mapReady: "Карта загружена",
  fit: "Показать всю расчётную территорию",
  zoomIn: "Приблизить",
  zoomOut: "Отдалить",
  mapLabel: "Интерактивная карта города",
  pointHint:
    "Нажмите на карту, чтобы увидеть класс, балл RF и вклад факторов в выбранной ячейке.",
  point: "Выбранная точка",
  pointLoading: "Чтение исходной ячейки…",
  pointUnavailable: "В этой точке результат недоступен.",
  pointScore: "RF sampling score",
  scoreNote:
    "Балл не откалиброван и не показывает вероятность будущего паводка.",
  pointClass: "Класс подверженности",
  coordinates: "Координаты",
  close: "Закрыть",
  synthetic: "SYNTHETIC SOFTWARE TEST — не прогнозы для городов",
  selectionError: "Ссылка на карту или настройки приложения некорректны.",
  versionError:
    "Версии результатов или контракты данных не совпадают. Карта не показана.",
  versions: "Идентификаторы результата",
  run: "Run",
  model: "Модель",
  grid: "Сетка",
  gridHash: "SHA-256 сетки",
  classification: "Классификация",
  split: "Разбиение",
  kind: "Тип данных",
  aboutText:
    "FloodMap KZ отображает принятые результаты подверженности для Петропавловска, Уральска, Кульсары и Атырау. Пять классов и их пороги принадлежат выбранному результату модели.",
  aboutDetail:
    "Районы ранжируются в пределах одного результата и версии границ по доле высокого и очень высокого классов. Отсутствие покрытия остаётся отсутствием данных. Тайлы на малом масштабе служат для обзора; площади берутся из сохранённой статистики.",
  truncatedRuns: "Каталог содержит только последние опубликованные версии.",
  km2: "км²",
  unavailableValue: "Недоступно",
  loadingCatalogue: "Загрузка городов…",
  home: "Открыть карту города",
  class1: "Очень низкая",
  class2: "Низкая",
  class3: "Умеренная",
  class4: "Высокая",
  class5: "Очень высокая",
};
const kk: Messages = {
  search: "Іздеу",
  placeholder: "Мекенжай немесе координаттар",
  hint: "Көше мен үй немесе ендік, бойлық",
  addresses: "Мекенжайлар",
  areas: "Аудандар",
  chooseDistrict: "Ауданды таңдау",
  notFound: "Мекенжай табылмады",
  checkAddress: "Қаланы, көше атауын және үй нөмірін тексеріңіз.",
  invalidPoint: "Ендікті (−90…90), содан кейін бойлықты (−180…180) енгізіңіз.",
  searching: "Іздеу жүріп жатыр…",
  searchFailed: "Мекенжайлар жүктелмеді. Байланысты тексеріңіз.",
  explainFailed: "Ұяшық деректері алынбады. Қайталап көріңіз.",
  polar: "Бұл ендікті картада көрсету мүмкін емес.",
  refine: "Алғашқы 10 нәтиже. Үй нөмірін нақтылаңыз.",
  clear: "Іздеуді тазалау",
  geometryUnavailable:
    "Аудан контурлары қолжетімсіз. Статистиканы аудан тізімінен таңдаңыз.",
  noTestResults: "Бұл қала үшін тест нәтижелері жоқ",
  noTestResultsDetail:
    "Бұл синтетикалық тест ортасында таңдалған қала үшін тіркелген нәтиже жоқ.",
  map: "Карта",
  compare: "Қалаларды салыстыру",
  about: "Модель туралы",
  comingSoon: "Әзірге қолжетімсіз",
  language: "Интерфейс тілі",
  city: "Қала",
  result: "Нәтиже нұсқасы",
  boundaryVersion: "Аудан шекаралары",
  susceptibility: "Су тасқынына бейімділік",
  districts: "Жоғары кластар үлесі бойынша аудандар",
  rankingNote: "Жоғары + өте жоғары: жарамды деректері бар аумақтың үлесі.",
  district: "Аудан",
  allDistricts: "Қаланың есептік аумағы",
  layers: "Қабаттар",
  layer: "Бейімділік",
  loading: "Қала картасы жүктелуде…",
  noResults: "Нақты нәтижелер әзірге жоқ",
  noResultsDetail:
    "Бұл қала үшін қабылданған модель нәтижесі әлі жарияланбаған. Негізгі карта тек географиялық контексті көрсетеді.",
  unavailable: "Қала деректерін жүктеу мүмкін болмады",
  retry: "Қайталау",
  requestId: "Сұрау ID",
  noDistricts: "Бұл нәтиже үшін аудан статистикасы қолжетімсіз.",
  incomplete:
    "Аудандар тізімі толық емес. Жоқ статистика нөл деп есептелмейді.",
  noCoverage: "Жарамды қамту жоқ",
  missingStatistics: "Статистика қолжетімсіз",
  partialRanking: "Тек қолжетімді аудандар реттелген.",
  selectedDistrict: "Таңдалған аудан",
  statistics: "Бейімділік кластары бойынша аудан",
  area: "Жарамды деректері бар аудан",
  highShare: "Жоғары + өте жоғары",
  domain: "Есептік аумақ",
  administrative: "Әкімшілік аудан",
  scopeNote:
    "Үлестер тасқын ықтималдығына емес, жарамды деректері бар аумаққа қатысты. Есептік аумақ қала шекарасы емес.",
  noLayer: "Бұл нәтиже үшін бейімділік растрі тіркелмеген.",
  tileError:
    "Карта тайлдарының бір бөлігі жүктелмеді. Көрсетілген қамту толық болмауы мүмкін.",
  basemapError:
    "Негізгі карта қолжетімсіз. Бейімділік нәтижелері негізгі картаға тәуелді емес.",
  mapLoading: "Бейімділік тайлдары жүктелуде…",
  mapReady: "Карта жүктелді",
  fit: "Бүкіл есептік аумақты көрсету",
  zoomIn: "Жақындату",
  zoomOut: "Алыстату",
  mapLabel: "Қаланың интерактивті картасы",
  pointHint:
    "Ұяшықтың класын, RF балын және факторлардың үлесін көру үшін картаны басыңыз.",
  point: "Таңдалған нүкте",
  pointLoading: "Бастапқы ұяшық оқылуда…",
  pointUnavailable: "Бұл нүктеде нәтиже қолжетімсіз.",
  pointScore: "RF sampling score",
  scoreNote:
    "Бал калибрленбеген және болашақ тасқынның ықтималдығын көрсетпейді.",
  pointClass: "Бейімділік класы",
  coordinates: "Координаттар",
  close: "Жабу",
  synthetic: "SYNTHETIC SOFTWARE TEST — қалаларға арналған болжамдар емес",
  selectionError: "Карта сілтемесі немесе қолданба параметрлері жарамсыз.",
  versionError:
    "Нәтиже нұсқалары немесе дерек келісімдері сәйкес емес. Карта көрсетілмейді.",
  versions: "Нәтиже идентификаторлары",
  run: "Run",
  model: "Модель",
  grid: "Тор",
  gridHash: "Тор SHA-256",
  classification: "Классификация",
  split: "Бөлініс",
  kind: "Дерек түрі",
  aboutText:
    "FloodMap KZ Петропавл, Орал, Құлсары және Атырау үшін қабылданған бейімділік нәтижелерін көрсетеді. Бес класс пен олардың шектері таңдалған модель нәтижесіне тиесілі.",
  aboutDetail:
    "Аудандар бір нәтиже және шекара нұсқасы аясында жоғары және өте жоғары кластар үлесімен реттеледі. Қамтудың болмауы деректің жоқтығын білдіреді. Ұсақ масштабтағы тайлдар шолу үшін; аудан мәндері сақталған статистикадан алынады.",
  truncatedRuns: "Каталогта тек соңғы жарияланған нұсқалар бар.",
  km2: "км²",
  unavailableValue: "Қолжетімсіз",
  loadingCatalogue: "Қалалар жүктелуде…",
  home: "Қала картасын ашу",
  class1: "Өте төмен",
  class2: "Төмен",
  class3: "Орташа",
  class4: "Жоғары",
  class5: "Өте жоғары",
};
export const messages: Record<Language, Messages> = { en, ru, kk };

export function storedLanguage(): Language {
  const requested = new URLSearchParams(window.location.search).get("lang");
  if (requested === "ru" || requested === "kk" || requested === "en")
    return requested;
  try {
    const value = localStorage.getItem("floodmap-language");
    if (value === "en" || value === "ru" || value === "kk") return value;
  } catch {
    return "en";
  }
  return "en";
}

export function className(id: number, language: Language): string {
  return (
    messages[language][`class${id}` as "class1"] ||
    messages[language].unavailableValue
  );
}

export function percent(
  value: number | null | undefined,
  language: Language,
): string {
  return value === null || value === undefined
    ? "—"
    : new Intl.NumberFormat(language, {
        style: "percent",
        maximumFractionDigits: 1,
      }).format(value);
}

export function area(value: number, language: Language): string {
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: 3 }).format(value / 1_000_000)} ${messages[language].km2}`;
}
