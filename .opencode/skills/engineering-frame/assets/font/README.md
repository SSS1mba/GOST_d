# Инженерные (чертёжные) шрифты ГОСТ 2.304-81

Все шрифты в этой папке — свободные (SIL OFL 1.1); лицензии — в файлах `LICENSE*.txt`,
история изменений — `FONTLOG.txt`. В draw.io шрифт выбирается по
**семейству** (`fontFamily`) и начертанию (`fontStyle`: 0 — Regular/прямое, 2 — Italic/наклонное).

| Файл | Семейство в draw.io | Тип ГОСТ 2.304-81 | Начертание | Как выбирать | Происхождение / лицензия |
|---|---|---|---|---|---|
| `OpenGOSTtypeB-Regular.ttf` | `OpenGOST type B` | **Б** | прямое | `fontFamily=OpenGOST type B; fontStyle=0` — **по умолчанию в скиллах** | OpenGOST, OFL 1.1 (лежит в `assets/font`, резерв в `engineering-frame`/`gost-check`) |
| `OpenGOSTtypeA-Regular.ttf` | `OpenGOST type A` | **А** | прямое | `fontFamily=OpenGOST type A; fontStyle=0` | OpenGOST (open-gost-arm v0.7), OFL 1.1 |
| `GOST2.304-81TypeA-Regular.ttf` | `GOST 2.304-81` | **А** | прямое | `fontFamily=GOST 2.304-81; fontStyle=0` | Metrolog/Font.GOST2.304-81 v0.7.6, OFL 1.1 |
| `GOST2.304-81TypeA-Slanted.ttf` | `GOST 2.304-81` | **А** | **наклонное 75°** (настоящий italic-face) | `fontFamily=GOST 2.304-81; fontStyle=2` (в системе должны стоять оба файла семейства) | Metrolog/Font.GOST2.304-81 v0.7.6, OFL 1.1 |
| `GOST2.304-81TypeB-Slanted.ttf` | `GOST 2.304-81 Type B Slanted` | **Б** | **наклонное 75°** (производное) | `fontFamily=GOST 2.304-81 Type B Slanted; fontStyle=0` | **Производный шрифт**: из `OpenGOSTtypeB-Regular.ttf` аффинным наклоном 15° (75° к строке), переименован (Reserved Font Names OpenGOST не используются), OFL 1.1 |
| `GOST2304TypeASlanted-Regular.ttf` | `GOST2304TypeASlanted` | **А** | **наклонное 75°** (алиас без пробелов, из Metrolog Slanted) | `fontFamily=GOST2304TypeASlanted; fontStyle=0` | Metrolog/Font.GOST2.304-81, OFL 1.1 |
| `GOST2304TypeBSlanted-Regular.ttf` | `GOST2304TypeBSlanted` | **Б** | **наклонное 75°** (алиас без пробелов, производный) | `fontFamily=GOST2304TypeBSlanted; fontStyle=0` | Производный из OpenGOST type B Regular, OFL 1.1 |

## Что выбрать

- **По умолчанию (прямое, тип Б)** — `OpenGOST type B` Regular: он проверен валидатором и
  используется всеми генераторами скиллов по умолчанию.
- **Прямое, тип А** — `OpenGOST type A` (или `GOST 2.304-81` Regular).
- **Наклонное, тип А (оригинальный дизайн)** — `GOST 2.304-81` с `fontStyle=2`
  (это **настоящий** наклонный TTF, а не синтетический курсив draw.io).
- **Наклонное, тип Б** — `GOST 2.304-81 Type B Slanted` (или алиас без пробелов
  `GOST2304TypeBSlanted`) с `fontStyle=0`: отдельного оригинального свободного
  наклонного типа Б с OFL не найдено; файл получен наклоном прямого OpenGOST type B
  Regular, помечен как производный. Для строгой оригинальной графики используйте
  наклонный тип А (Metrolog) или приложите собственный TTF.
- **Если draw.io не видит семейство с пробелами** — используйте алиасы без пробелов
  `GOST2304TypeASlanted` / `GOST2304TypeBSlanted` (оба уже наклонные, `fontStyle=0`);
  либо установите оба файла семейства `GOST 2.304-81` (Regular + Slanted) и задайте
  `fontStyle=2`. Имя семейства в `fontFamily` должно точно совпадать с name ID 1 TTF.

## Важно

- Шрифт должен быть **установлен в ОС**, иначе draw.io подставит другой при экспорте;
  `export_drawio.py` сам определяет использованные в `.drawio` семейства, проверяет их
  наличие в системе и имя в PDF (обход — `--allow-missing-font`, уточнение — `--font-name`).
- **Установка скриптом** (для текущего пользователя, без прав администратора):
  `python -B ../gost-drawings/scripts/install_fonts.py --check` — что установлено;
  `--font "<семейство>"` — поставить выбранный шрифт; `--all` — весь комплект;
  `--dry-run` — только план. Windows: `%LOCALAPPDATA%\Microsoft\Windows\Fonts` + реестр
  HKCU; Linux: `~/.local/share/fonts/gost` + `fc-cache`; macOS: `~/Library/Fonts`.
  Если скрипта нет — установите TTF вручную (Windows: двойной клик по TTF → «Установить»).
  После установки перезапустите draw.io.
- Валидатор `check_drawio.py` по умолчанию ожидает `OpenGOST type B` и `fontStyle=0`;
  для другого семейства передайте `--font "<семейство>"` (или `make_reference.py` сам
  берёт доминирующее семейство из файла). Для настоящего наклонного семейства
  `GOST 2.304-81` допустим `fontStyle=2` (валидатор не считает это синтетикой,
  т.к. `--font` задан явно); для `GOST 2.304-81 Type B Slanted` / алиасов —
  `fontStyle=0`. Генераторы принимают `--font-family`, `make_frame.py` — ещё
  `--font-style {0,2}`; `export_drawio.py` сам определяет ожидаемые семейства из
  `.drawio` (можно уточнить `--font-name`).
- **Если реального наклонного TTF в системе нет:** установите `GOST2.304-81TypeA-Slanted.ttf`
  (оригинальный Metrolog, OFL) или производный `GOST2.304-81TypeB-Slanted.ttf`/
  `GOST2304TypeBSlanted-Regular.ttf` (OFL, получен наклоном 75° из OpenGOST type B Regular);
  синтетический `fontStyle=2` для прямого OpenGOST — только с явного согласия как крайний вариант.
- Синтетический `fontStyle=2` для `OpenGOST type B` (прямого TTF) по-прежнему запрещён
  стилем скилла: это не наклонный шрифт, а искажение прямого. Только по явному согласию
  пользователя допустимо `--allow-synthetic-italic` (предупреждение вместо ошибки стиля;
  жирный не разрешается).
- Все файлы синхронизированы в `gost-drawings/assets/font`, `engineering-frame/assets/font`
  и `gost-check/assets/font`.
