<!-- spec-format: es -->
```plaintext
openspec/
└── specs/                                       # Мастер-спецификация (AS IS — единый источник истины). Первые три уровня от specs/ — фиксированы, ниже — на усмотрение команды
    ├── index.md                                 # Навигационный индекс: разделы мастер-спеки со ссылками и кратким описанием (обязателен)
    ├── overview/                                # Общая информация о проекте
    │   ├── business-context.md                  # Бизнес-описание проекта для людей: зачем существует, какие задачи решает, ограничения (обязателен)
    │   └── glossary.md                          # Глоссарий — единая точка синхронизации терминологии (обязателен; при наличии продуктовой базы знаний — ссылка на неё)
    ├── data-models/                             # Модели данных
    │   ├── db/                                  # Модели БД (в проектах без прямого доступа к БД каталог пуст)
    │   ├── kafka/                               # Kafka-топики и сообщения (если применимо к проекту)
    │   │   └── <topic-name>.md                  # Описание топика: назначение, схема сообщения, producers/consumers
    │   └── dto/                                 # DTO
    │       └── <entity-name>.md                 # Описание модели данных (md или PlantUML Class Diagram. Несколько файлов объединять в один каталог)
    ├── integrations/                            # Интеграции с внешними системами и платформой
    │   ├── index.md                             # Индекс всех интеграций: платформенных и внешних (обязателен)
    │   ├── external/                            # Интеграции с внешними системами (один каталог = одна интеграция)
    │   │   └── <external-service-name>/         # Пример интеграции с внешним сервисом
    │   │       ├── overview.md                  # Описание интеграционного взаимодействия в т.ч. маппинг и обработка ошибок.
    │   │       ├── <external-service-name>-contract.yaml   # OpenAPI / AsyncAPI спецификация
    │   │       ├── json-schemas/
    │   │       │   ├── <external-service-name>-rq-schema.json
    │   │       │   └── <external-service-name>-rs-schema.json
    │   │       └── examples/
    │   │           ├── <external-service-name>-rq-example.json
    │   │           └── <external-service-name>-rs-example.json
    │   └── platform/                            # Интеграции с платформенными сервисами ФС (список расширяемый, полный перечень — в cookbook платформы)
    │       ├── <platform-service-name>/         # Пример интеграции с платформенным сервисом
    │       │   ├── overview.md                  # Описание интеграционного взаимодействия в т.ч. маппинг и обработка ошибок.
    │       │   ├── <platform-service-name>-contract.yaml
    │       │   ├── json-schemas/
    │       │   │   ├── <platform-service-name>-rq-schema.json
    │       │   │   └── <platform-service-name>-rs-schema.json
    │       │   └── examples/
    │       │       ├── <platform-service-name>-rq-example.json
    │       │       └── <platform-service-name>-rs-example.json
    │       ├── block-router/                    # Блочный маршрутизатор
    │       ├── audit/                           # Требования к аудиту (использование + список событий с маппингом)
    │       ├── bipo/                            # БО (комплаенс, стоп-листы)
    │       ├── fraudmon/                        # Компонента фродмониторинга
    │       ├── sds/                             # Распределённое хранение сессий
    │       ├── dictionary/                      # ФС Справочники (использование сервиса + список используемых справочников)
    │       ├── scheduler/                       # Сервис асинхронных заданий (платформенный)
    │       ├── delivery/                        # ФП Доставщик
    │       ├── httpclient/                      # HTTP-клиент для синхронных вызовов
    │       ├── healthcheck/                     # Health probes
    │       ├── logger/                          # Требования к логированию (использование сервиса + список событий + маскирование)
    │       ├── toggler/                         # Авторизация и управление фичами через тогглер
    │       ├── authentication/                  # Аутентификация и авторизация; роли бизнес-админов (admin-roles.md)
    │       ├── workflow/                        # Workflow engine
    │       ├── monitoring/                      # Требования к мониторингу (использование сервиса + список метрик + доп атрибуты метрик)
    │       ├── params/                          # Параметры системы (использование сервиса + список параметров и свойств + описание "рубильников" в СУП)
    │       ├── tech-breaks/                     # Технологические перерывы (использование сервиса + обработка availabilityException)
    │       ├── operation-history/               # История операций (документы)
    │       ├── client-profile/                  # Профиль ФЛ
    │       │   ├── get-person-info-with-query-mode-and-region-kind/   # Получение информации по регионам
    │       │   └── invalidate-balances/         # Инвалидация балансов
    │       ├── confirmation/                    # Подтверждение
    │       │   ├── confirmation-ol/           # Подтверждение в ОЛ
    │       │   └── confirmation-ol-pro/       # Подтверждение в ОЛ-про
    │       ├── employee-profile/                # Профиль сотрудника (PContext)
    │       ├── content-broker/                  # Получение контента из CMS через Content Broker
    │       ├── clob/                            # ФП CLOB
    │       ├── report/                          # ФП Печать
    │       ├── dort/                            # ФП DORT
    │       └── file-storage/                    # Сервис передачи файлов
    ├── services/                                # Сервисы (бизнес-логика) синхронного API. Каталог — флоу, сервис или бизнес-сценарий; близкие сценарии можно описать в одном каталоге
    │   ├── index.md                             # Индекс сервисов (обязателен)
    │   ├── <workflow-name>/                     # Workflow: один флоу или бизнес-сервис из нескольких близких флоу. Ниже — пример описания одного конкретного workflow
    │   │   ├── <workflow-name>.md               # Описание процесса с возможными переходами. Включает краткое общее описание бизнес-смысла процесса
    │   │   ├── <workflow-name>-contract.yaml    # OpenAPI спецификация workflow
    │   │   ├── json-schemas/                    # JSON-схемы запросов и ответов workflow
    │   │   │   ├── <workflow-name>-rq-schema.json
    │   │   │   └── <workflow-name>-rs-schema.json
    │   │   └── states/                          # Статусы / шаги процесса
    │   │       ├── 1-<first-step-name>/         # Первый шаг
    │   │       │   ├── <first-step-name>.md     # Описание шага (заменить на конкретное имя шага)
    │   │       │   ├── actions/                 # Действия на шаге (состав папки приведён для примера, требований к именованию конкретных md нет)
    │   │       │   │   ├── auth-request.md
    │   │       │   │   ├── validate-request.md
    │   │       │   │   └── get-profile.md
    │   │       │   └── examples/                # Примеры запросов и ответов для шага
    │   │       │       ├── request-example.json
    │   │       │       └── response-example.json
    │   │       ├── 2-<second-step-name>/        # Второй шаг (без примера наполнения)
    │   │       └── 3-<third-step-name>/         # Третий шаг (без примера наполнения)
    │   └── <service-name>/                      # Сервис или набор сервисов (REST и др.): один эндпоинт или бизнес-сценарий из нескольких. Ниже — пример описания одного сервиса
    │       ├── <service-name>.md                # Описание работы сервиса в виде текста или диаграммы
    │       ├── <service-name>-contract.yaml     # OpenAPI спецификация
    │       ├── actions/                         # Действия обработки запроса (состав папки приведён для примера, требований к именованию конкретных md нет)
    │       │   ├── validation.md
    │       │   ├── logic.md
    │       │   ├── integration.md
    │       │   └── response-preparation.md
    │       ├── json-schemas/
    │       │   ├── <service-name>-rq-schema.json
    │       │   └── <service-name>-rs-schema.json
    │       └── examples/
    │           ├── <service-name>-rq-example.json
    │           └── <service-name>-rs-example.json
    └── common/                                  # Общие модули: асинхронные задачи, нефункциональные требования, переиспользуемая логика
        ├── index.md                             # Индекс общих модулей (обязателен)
        ├── async/                               # Асинхронные задачи (cron, очереди)
        │   ├── confirmation-event-manager/      # Обработка заданий диспетчера событий подтверждения
        │   │   └── <task-name>/                 # Пример асинхронной задачи (заменить на конкретное имя)
        │   │       ├── <task-name>.md           # Сценарий обработки задания
        │   │       └── actions/                 # Действия обработки задания (состав папки приведён для примера, требований к именованию конкретных md нет)
        │   │           ├── validation.md
        │   │           ├── logic.md
        │   │           └── integration.md
        │   ├── task-scheduler/                  # Обработка ранее зарегистрированных асинхронных заданий
        │   └── dort/                            # Обработка событий, полученных от DORT
        └── non-functional-requirements/         # Нефункциональные требования
            ├── errors/
            │   ├── errors-list.md               # Перечень ошибок
            │   └── errors-handling.md           # Обработка ошибок в приложении
            ├── cms/                             # Вся структура документации CMS (необходимость держать все csv в одном репо с докой - под вопросом!!!)
            └── status-models/                   # Статусные модели
                └── <object-name>-model.md       # Статусная модель
```
