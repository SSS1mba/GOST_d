# ER-схемы БД (Crow's Foot / IDEF1X-подписи — одна нотация на схему)

Генератор `scripts/make_er_scheme.py` (JSON → `.drawio`, пример — `assets/examples/example_er.json`):
```powershell
python -B .opencode/skills/gost-drawings/scripts/make_er_scheme.py `
  --spec .opencode/skills/gost-drawings/assets/examples/example_er.json `
  --output "gost_result/Draw.io/db_schema.drawio"
python -B .opencode/skills/gost-drawings/scripts/check_drawio.py "gost_result/Draw.io/db_schema.drawio" --kind er
```
JSON: `notation` (`crowfoot` по умолчанию или `idef1x`), `entities` (`name`, `fields`: `name`, `type`, `pk`, `fk`, `nullable`, `unique`, `references: {entity, field}`), `relations` (`from`, `to`, `from_card`, `to_card`), `layout` (`columns`, опционально `col_pitch`/`row_pitch`), `legend` (`{title, items}` или массив строк).

Правила:
- **Одна нотация на всю схему**:
  - `crowfoot` — штатные ER-окончания draw.io: `1` → `ERmandOne`, `0..1` → `ERzeroToOne`, `1..N` → `ERoneToMany`, `0..N` → `ERzeroToMany` (на обоих концах связи);
  - `idef1x` — связи без ER-стрелок с подписями кардинальности вида `"1:0..N"`, `"0..1:1"`, `"1:1..N"` (токены `1`, `0..1`, `1..N`, `0..N`, разделитель `:`).
  - Смешивать ER-стрелки, текстовые подписи и ромбы Чена в одной схеме запрещено — валидатор `--kind er` ловит. Полная нотация IDEF1X (зависимые сущности, identifying-связи) не реализована — режим idef1x только подписывает кардинальности.
- Поля и связи — только из ТЗ/модели, не выдумывать. Генератор проверяет: дубликаты имён сущностей/полей; `references` ведёт на существующее поле, которое является **PK или UNIQUE**; **PK автоматически NOT NULL** (явный `nullable: true` у PK — ошибка).
- **Семантика кардинальностей:** `to_card` со стороны потомка согласуется с FK, ссылающимся на родителя: `0..N`/`0..1` требуют nullable FK; `1..N`/`1` — NOT NULL FK; `0..1`/`1` (связь 1:1) требуют UNIQUE на FK. M:N (обе стороны `…N`) запрещено — только через связующую таблицу.
- PK/FK отмечаются в строках полей (`PK id : bigint NOT NULL`, `FK user_id : ...`).
- `legend` — расшифровка PK/FK/кардинальностей, если есть нестандартные обозначения.
- Валидатор `--kind er` проверяет: одна нотация, обе стороны привязаны к таблицам и имеют кардинальность, таблицы не пересекаются (с учётом вложенных групп/контейнеров; заголовки внутри таблиц не считаются отдельными таблицами), ромбов Чена нет, шрифты/цвета/кегли/fontStyle/зазоры по ГОСТ-графике, подписи с offset, ортогональность (кривые/диагональные точки маршрута — ошибка), общие короткие связи.
- **Рамка:** `make_er_scheme.py` поддерживает `frame`/`format`/`orientation` (как блок-схемы): можно собрать ER в рамку ЕСКД full/basic с автовалидацией как `standalone`; без `frame` — ER-рисунок отчёта. Пример: `assets/examples/example_er.json` + блок `frame` из `example_flowchart.json`.
- Авто-раскладка: по умолчанию 2 колонки; ширины таблиц считаются по метрикам текста; связи ортогональные (`orthogonalEdgeStyle`).
