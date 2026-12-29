import type { Language } from "./i18n";
import type { Location } from "./geocoder";
import type { PointResult } from "./contracts";
import { ApiFailure } from "./api";

const en = {
  why: "Why?",
  factors: "Factor contributions",
  up: "Raises",
  down: "Lowers",
  flat: "No change",
  base: "Model baseline",
  palette: "Red and green bars",
  sum: "Sum of signed contributions",
  exportMap: "Export classes · GeoTIFF",
  noMatch:
    "No second city with the same model, classification and available SHAP.",
  check: "Check comparability via API (JSON)",
  scope: "City-wide export",
  share: "Absolute share",
  change: "Score change",
  test: "Synthetic test",
  explain:
    "Each factor shifts the model score from its baseline. This does not establish cause and effect.",
  rule: "Shares measure the size of each contribution, regardless of direction.",
  zero: "All contributions are zero. The score equals the baseline. There are no shares to compare.",
  biggest: "Largest contribution",
  source: "Source value",
  cell: "Raster cell (row, column)",
  details: "Calculation and source cell",
  error: "Residual",
  limit: "Tolerance",
  missing: "No valid data in this cell.",
  outside: "Outside the selected result grid.",
  unavailable: "This result has no point SHAP data.",
  invalid: "The response failed consistency checks.",
  mismatch: "The response belongs to another result version.",
  offline: "The service or a required raster is unavailable.",
  timeout: "The request timed out.",
  rejected: "Check the coordinates and result selection.",
  test_signal: "Test signal",
  test_aux: "Auxiliary test input",
  test_unit: "test units",
  elevation: "Elevation",
  slope: "Slope",
  hand: "Height above nearest drainage",
  distance_to_river: "Distance to river",
  twi: "Topographic wetness index",
  drainage_density: "Drainage density",
  flow_accumulation: "Flow accumulation",
};
type Labels = typeof en;
const ru: Labels = {
  why: "Почему?",
  factors: "Вклад факторов",
  up: "Повышает",
  down: "Снижает",
  flat: "Без влияния",
  base: "Базовый балл модели",
  palette: "Красные и зелёные полосы",
  sum: "Сумма вкладов со знаком",
  exportMap: "Экспорт классов · GeoTIFF",
  noMatch:
    "Нет второго города с той же моделью, классификацией и доступными вкладами SHAP.",
  check: "Проверить сопоставимость через API (JSON)",
  scope: "Экспорт всей карты города",
  share: "Доля по модулю",
  change: "Изменение балла",
  test: "Синтетический тест",
  explain:
    "Вклады показывают, как признаки меняют балл относительно базового значения. Они не доказывают причинную связь.",
  rule: "Доли показывают величину вклада без учёта направления.",
  zero: "Все вклады нулевые. Балл совпадает с базовым значением. Сравнивать доли нельзя.",
  biggest: "Наибольший вклад",
  source: "Значение признака",
  cell: "Ячейка (строка, столбец)",
  details: "Расчёт и исходная ячейка",
  error: "Невязка",
  limit: "Допуск",
  missing: "В ячейке нет данных.",
  outside: "Точка вне покрытия выбранного результата.",
  unavailable: "Для этой версии нет точечных данных SHAP.",
  invalid: "Ответ не прошёл проверку согласованности.",
  mismatch: "Получен ответ для другой версии результата.",
  offline: "Сервис или необходимый растр недоступен.",
  timeout: "Время ожидания истекло.",
  rejected: "Проверьте координаты и выбранную версию.",
  test_signal: "Тестовый сигнал",
  test_aux: "Вспомогательный признак",
  test_unit: "тест. ед.",
  elevation: "Высота",
  slope: "Уклон",
  hand: "Высота над ближайшим водотоком",
  distance_to_river: "Расстояние до реки",
  twi: "Индекс влажности рельефа",
  drainage_density: "Густота речной сети",
  flow_accumulation: "Накопление стока",
};
const kk: Labels = {
  why: "Неліктен?",
  factors: "Факторлардың үлесі",
  up: "Арттырады",
  down: "Төмендетеді",
  flat: "Әсері жоқ",
  base: "Модельдің базалық балы",
  palette: "Қызыл және жасыл жолақтар",
  sum: "Таңбалы үлестердің қосындысы",
  exportMap: "Кластарды экспорттау · GeoTIFF",
  noMatch: "Моделі мен жіктеуі бірдей, SHAP үлестері бар екінші қала жоқ.",
  check: "API арқылы салыстыру мүмкіндігін тексеру (JSON)",
  scope: "Бүкіл қала картасын экспорттау",
  share: "Модуль бойынша үлес",
  change: "Балдың өзгерісі",
  test: "Синтетикалық сынақ",
  explain:
    "Әр фактор модельдің базалық балын қалай өзгертетіні көрсетілген. Бұл себеп-салдар байланысын дәлелдемейді.",
  rule: "Үлес бағытты ескермей, әр фактордың әсерінің шамасын көрсетеді.",
  zero: "Барлық үлес нөлге тең. Бал базалық мәнге тең. Үлестерді салыстыру мүмкін емес.",
  biggest: "Ең үлкен үлес",
  source: "Белгінің мәні",
  cell: "Ұяшық (жол, баған)",
  details: "Есептеу және бастапқы ұяшық",
  error: "Ауытқу",
  limit: "Рұқсат етілген шек",
  missing: "Ұяшықта дерек жоқ.",
  outside: "Нүкте таңдалған нәтиже аумағынан тыс.",
  unavailable: "Бұл нұсқада нүктелік SHAP деректері жоқ.",
  invalid: "Жауап сәйкестік тексерісінен өтпеді.",
  mismatch: "Жауап басқа нұсқаға тиесілі.",
  offline: "Қызмет немесе қажетті растр қолжетімсіз.",
  timeout: "Күту уақыты аяқталды.",
  rejected: "Координаттар мен таңдалған нұсқаны тексеріңіз.",
  test_signal: "Сынақ сигналы",
  test_aux: "Қосымша сынақ белгісі",
  test_unit: "сынақ бірл.",
  elevation: "Биіктік",
  slope: "Еңіс",
  hand: "Жақын су арнасынан биіктік",
  distance_to_river: "Өзенге дейінгі қашықтық",
  twi: "Жер бедерінің ылғалдылық индексі",
  drainage_density: "Өзен желісінің тығыздығы",
  flow_accumulation: "Ағынның жиналуы",
};
export const labels: Record<Language, Labels> = { en, ru, kk };
export function featureLabel(name: string, lang: Language) {
  const id = name.toLowerCase();
  switch (id) {
    case "test_signal":
    case "test_aux":
    case "elevation":
    case "slope":
    case "hand":
    case "distance_to_river":
    case "twi":
    case "drainage_density":
    case "flow_accumulation":
      return labels[lang][id];
    default:
      return name;
  }
}
export function failureReason(error: unknown): keyof Labels | null {
  if (!(error instanceof ApiFailure)) return null;
  switch (error.code) {
    case "version_mismatch":
      return "mismatch";
    case "timeout":
      return "timeout";
    case "invalid_response":
      return "invalid";
    case "nodata":
      return "missing";
    case "outside_coverage":
      return "outside";
    case "explanation_unavailable":
      return "unavailable";
  }
  switch (error.status) {
    case 409:
      return "mismatch";
    case 422:
      return "rejected";
    case 503:
      return "offline";
    default:
      return null;
  }
}
export type PointState = {
  key: string;
  target: Location;
  focus: boolean;
  status: "empty" | "loading" | "ready" | "error" | "missing";
  reason?: keyof Labels | null;
  value: PointResult | null;
};
