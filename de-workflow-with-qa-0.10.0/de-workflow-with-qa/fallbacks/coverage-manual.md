# Скилл покрытия недоступен — ручная сборка coverage.json (test-coverage, ШАГ 3)

1. Запиши причину в «Замечаниях» `outputs/test-coverage-report.md`:
   «de-qa-spec-coverage недоступен: <причина>».
2. **Первый проход — без тестов, субагентом.** Если
   `outputs/coverage-checklist.json` ещё нет или дельта `specs/` менялась
   после его записи, запусти субагента по брифу
   `<planningHome.root>/openspec/schemas/de-workflow-with-qa/agents/coverage-checklist.md`.
   Сам этот проход не делай: в контексте, где видны тест-кейсы, вывести
   проверки «не глядя на тесты» невозможно.
3. **Второй проход — сверка.** Сверь каждый пункт чеклиста с
   `outputs/testcases.md` и собери `outputs/coverage.json` по ТОЙ ЖЕ схеме,
   что отдаёт скилл: `requirements[]`, у каждого — `id`, `title` (путь файла
   спеки), `scenarios[]`, `coverage.<категория>.level` (0 / 1 / 2 / na) на все
   восемь категорий (`positive/negative/boundary/state/permissions/data/
   integration/nonfunctional`) с `missing` / `gaps`.
   - `na` — только если в чеклисте у категории нет пунктов;
   - ни один пункт категории не покрыт — `0`; покрыта часть — `1`; все — `2`;
   - непокрытые пункты — в `missing`.
4. Матрица ШАГА 1 (создать / обновить / не трогать) описывает статус ТК и
   уровень по категориям не заменяет. Плоский `{"coverage_percent": N}`
   ЗАПРЕЩЁН: `check_gate.py` и ЦИКЛ 2 читают только структуру
   `requirements[]/coverage`.
