# Integration harness

Бизнес-постановка → анализ внешнего сервиса (swagger со стенда, код, Confluence, пробные вызовы)
→ `proposal` + пакет для кодогенерации. Рассчитан на модель со слабым планированием и небольшим
контекстом: порядок шагов задаёт скрипт, исследование идёт в сабагентах, состояние хранится в файлах.

## Установка

```bash
cp harness.example.toml harness.toml      # заполнить: стенд, token_cmd, allow-list, repo_dir
git clone <bitbucket-url> repos/<service> # рекомендуется: rg экономнее чтения файлов через MCP
python tools/api_call.py token            # проверка авторизации (токен не печатается)
```

Требования: Python 3.11+, только стандартная библиотека (PyYAML — если спека в YAML), `rg`.
MCP: Confluence (поиск и чтение страниц), Bitbucket — если код не клонирован.

## Запуск

```bash
python tools/harness.py init orders-sync   # затем вставить постановку в work/orders-sync/00-brief.md
```
и попросить агента: «запусти скилл integration-analysis». Дальше он ходит по циклу
`harness.py status → один шаг → status`.

## Фазы и артефакты (`work/<slug>/`)

| Фаза | Кто | Артефакт |
|---|---|---|
| brief | человек | `00-brief.md` |
| questions | оркестратор | `01-questions.md` — вопросы Q1..Qn |
| spec | скрипты | `spec/openapi.json`, `spec/index.md` |
| docs | оркестратор (поиск) + doc-reader на страницу | `docs/_search.md`, `docs/<page_id>.md` |
| select | op-selector | `04-selected.md` — Q → operationId |
| cards | endpoint-analyst на операцию | `cards/<opId>.md`, `spec/ops/<opId>.md` |
| probes | prober на операцию | `calls/NNN-*.json`, результаты в карточках, `06-discrepancies.md` |
| proposal | synthesizer | `07-proposal.md` |
| review | critic (до 2 раундов, потом стоп и вопрос человеку) | `08-review.md` |
| bundle | скрипт | `handoff/` |

Каждый факт хранит ссылку на доказательство: `[spec:opId]`, `[code:путь:строка]`, `[doc:page_id]`,
`[call:NNN]`. `harness.py` проверяет, что ссылки существуют, в шаблонах не осталось `<заполнить…>`,
каждый Q покрыт, а у каждой операции есть карточка и проба.

## Инструменты (`tools/`)

- `harness.py`: `init | use | status | check [фаза] | new card|doc|proposal|review | bundle`
- `api_call.py`: `token | spec | op <opId> | raw METHOD PATH | show N`. Токен берётся из `token_cmd`,
  кэшируется в `.harness/` (chmod 600), обновляется при 401 и маскируется во всех файлах.
  Без явного разрешения проходят только GET/HEAD/OPTIONS. Модель видит сжатое превью ответа,
  полный ответ сохраняется в файл.
- `spec_index.py`: индекс операций, фильтры `--tags`, `--tag`, `--grep`.
- `spec_op.py`: карточка операции с развёрнутыми `$ref` (с лимитом глубины и обработкой циклов,
  allOf/oneOf) и пример тела; `--expand <Схема>`.
- `spec_filter.py`: урезанная спека — только выбранные операции и все схемы, на которые они ссылаются.

## Пакет для кодогенерации (`handoff/`)

- `07-proposal.md` и `cards/` — что делать и детали поведения;
- `openapi-subset.json` — генерировать клиент и DTO через openapi-generator, не руками и не LLM;
- `wiremock/mappings/` — реальные ответы стенда для интеграционных тестов. Повторы одного запроса
  с разными ответами (201, затем 409) связаны сценарием WireMock.

## Адаптация под ваш агент

Скилл и сабагенты лежат в формате Claude Code (`.claude/skills`, `.claude/agents`: markdown с
frontmatter `name` / `description`). Qwen Code, OpenCode и подобные читают тот же формат
или требуют только переложить файлы в свою папку. Если сабагентов нет — оркестратор выполняет
инструкцию сабагента сам, но в новой сессии на каждый элемент: состояние всё равно лежит в файлах.

Подставьте реальные имена MCP-инструментов Confluence и Bitbucket в `doc-reader.md` и
`endpoint-analyst.md`, если модель путается.

## Python или Kotlin

Python здесь практичнее: каждый вызов инструмента запускается за миллисекунды, зависимостей нет.
Kotlin (`*.main.kts` с `@file:DependsOn`) имеет смысл ради двух вещей: `swagger-parser` (полное
разрешение `$ref`, включая внешние файлы) и общий стек с openapi-generator. Цена — несколько секунд
старта JVM на каждый вызов, а агент делает сотни вызовов. Компромисс: инструменты оставить на Python,
а на Kotlin/Gradle делать только кодогенерацию из `handoff/openapi-subset.json`
(`org.openapi.generator` plugin).
