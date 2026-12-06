# Валидация specs (ЦИКЛ 1)

<!--
Артефакт specs-validation. Единственный файл из generates схемы.
Пишется ТОЛЬКО после успешного ЦИКЛА 1 (или пропуска по решению пользователя / при недоступных скиллах, или принятого риска, или короткого пути без дельты specs).
Дельта — артефакт specs (specs/**/*.md); этот файл её не заменяет.
Пока файла нет — specs-validation не done, design заблокирован.
-->

## Итог

- **Вердикт:** <!-- PASS | PASS-WITH-GAPS | SKIPPED | ACCEPTED-RISK -->
- **Пропуск QA:** <!-- только при коротком пути без дельты specs: no-specs; иначе строку удали -->
- **Хэш дельты (specs/):** `<!-- вывод: python3 <planningHome.root>/openspec/schemas/de-workflow-with-qa/scripts/check_gate.py <name> --changes-dir <planningHome.changesDir> --print-specs-hash -->`
- **Стратегия de-qa-quality-gate:** <!-- standard | minimal | … | n/a -->
- **Сверка proposal → specs:** <!-- OK | замечания закрыты | не выполнялась (пропуск по решению пользователя) -->
- **Design:** разблокирован (gate записан)

## Дельта

<!-- Пути файлов дельты относительно change (не копировать содержимое) -->

- `specs/…`

## Артефакты валидации

| Файл | Назначение |
|------|------------|
| `testability-review.md` | отчёт de-qa-quality-gate / de-qa-validation-loop (если был) |
| `validation-loop.log` | лог цикла (если был) |

## Замечания

<!-- PASS-WITH-GAPS: список gaps. SKIPPED: причина — «ЦИКЛ 1 пропущен по решению пользователя», недоступность скиллов валидации или «QA пропущен: дельты specs нет (skip_specs)». ACCEPTED-RISK: что принял пользователь. -->
