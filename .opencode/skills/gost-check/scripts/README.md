# Скрипты gost-check

## gost_acceptance.py

Механическая приёмка **DOCX** по ГОСТ: разбирает пакет DOCX через `zipfile` + `lxml` (нужен `pip install lxml`, python-docx не требуется).

Запуск (из папки скилла):
```powershell
python scripts/gost_acceptance.py "Документ.docx" --profile B --type vkr
python scripts/gost_acceptance.py "Документ.docx" --profile B --type vkr --brief   # только нарушения + сводка
python scripts/gost_acceptance.py "Документ.docx" --profile B --type nir --json    # машиночитаемо
python scripts/gost_acceptance.py "Документ.docx" --profile B --type nir --min-pages 40 --max-pages 80
python scripts/gost_acceptance.py "Документ.docx" --profile A --type dissertation
```
Подписи рисунков/таблиц проверяются с **коротким тире «–»** по ГОСТ 7.32-2017: «Рисунок 8 – Меню», «Таблица 1 – Название» (длинное тире «—» — нарушение). Тест: `python -B scripts/test_gost_acceptance.py`.

Что проверяет:
- обязательные структурные элементы и элементы введения (типы `dissertation`, `vkr`, `nir`, `generic`);
- оценку объёма по числу знаков, число источников/рисунков/таблиц/приложений;
- формат A4/A3 и поля (профиль A — 25/10/20/20 мм, ГОСТ Р 7.0.11-2011; профиль B — 30/15/20/20 мм, ГОСТ 7.32-2017);
- гарнитуру и кегль Normal, интервалы/отступы, нумерацию, заголовки, подписи, оглавление;
- формулы OMML, библиографию и ссылки на рисунки/таблицы, метаданные пакета.

Ограничения (важно):
- только `.docx`; профили только A/B (7.0.11 и 7.32); ЕСКД, ЕСПД, чертежи, схемы, Draw.io не проверяет;
- опирается на стили Word (`Heading1`, `Normal`): если документ оформлен прямым форматированием, возможны ложные срабатывания/пропуски;
- оценка объёма — по числу знаков, а не по фактическим страницам;
- это **помощник**, а не замена дотошной проверке скиллом: вывод нужно сверить и дополнить вручную.

Источник: скопировано из `cyclomethane/gost-skills` (лицензия MIT), файл `skills/gost/scripts/gost_acceptance.py`.
