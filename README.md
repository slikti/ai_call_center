# Elia AI Call Center — MVP

Готовый стартовый продукт для AI call-center: два режима кабинета, мультиарендность, сценарии, база знаний, CRM/SIP настройки, API звонков и WebSocket-симулятор потокового ответа.

## Что внутри

- **Backend FastAPI**: JWT-авторизация, роли `dev` и `user`, tenants/кабинеты, пользователи, сценарии, SIP, CRM, звонки.
- **Frontend React/Vite**: пользовательский кабинет, dev-режим, статистика, звонки, сценарии, интеграции, тест диалога.
- **Voice Engine**: готовая архитектура `STT -> LLM -> TTS`, сейчас mock streaming токенами. Можно заменить на OpenAI Realtime или каскад Deepgram/OpenAI/ElevenLabs.
- **Telephony Gateway**: абстракция под SIP/Asterisk/Twilio. Сейчас mock originate, чтобы продукт запускался локально.
- **CRM Adapter**: webhook/mock адаптер, место для YCLIENTS/amoCRM/Bitrix/кастомной CRM.

## Быстрый запуск

```bash
cd ai-call-center
docker compose up --build
```

Открыть:

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000/docs

Демо-доступы:

- Dev: `dev@elia.local` / `dev12345`
- User: `user@elia.local` / `user12345`

## Локальный запуск без Docker

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Как подключать реальную телефонию

В файле `backend/app/telephony/sip.py` заменить метод `TelephonyGateway.originate()` на реальную реализацию:

1. Asterisk/FreePBX: ARI originate -> bridge -> ExternalMedia RTP/WebSocket -> voice engine.
2. SIP trunk: регистрация trunk в Asterisk/PJSIP.
3. Входящие: route DID -> Stasis app -> сценарий tenant.
4. Исходящие: API `/api/calls/outbound` -> originate через trunk.

## Как подключать реальный AI voice

В файле `backend/app/services/ai_engine.py` заменить `respond_text_stream()`:

### Вариант A: OpenAI Realtime

- поток аудио из телефонии отправлять в realtime session;
- получать transcript/tool calls/audio deltas;
- отдавать аудио обратно в RTP/WebSocket bridge;
- поддержать barge-in: если клиент перебивает, остановить TTS.

### Вариант B: каскад STT -> LLM -> TTS

- Streaming STT: Deepgram/Whisper/realtime STT;
- Streaming LLM: OpenAI Responses/Chat Completions с tool calling;
- Streaming TTS: ElevenLabs/OpenAI TTS/локальный TTS;
- токены озвучивать чанками, не ждать полный ответ.

## Сценарии

Пример `script_json`:

```json
{
  "nodes": [
    {
      "triggers": ["цена", "стоимость"],
      "answer": "Стоимость зависит от услуги. Какая услуга вас интересует?"
    },
    {
      "triggers": ["записаться", "запись"],
      "answer": "Конечно. Назовите услугу, день и удобное время."
    }
  ]
}
```

Режимы:

- `script` — строго по скриптам;
- `ai` — свободный AI-диалог по базе знаний;
- `hybrid` — сначала скрипт, потом AI.

## Платформенная супер-панель (platform_admin)

- `GET /api/dev/clients` — список клиентов: статус, тариф, usage с лимитами, интеграции (SIP/CRM), админы.
- `GET /api/dev/clients/{id}` — детали клиента + список пользователей.
- `GET /api/dev/plans` — каталог тарифов и лимитов.
- `PATCH /api/dev/tenants/{id}` — смена статуса (`active/trial/suspended`), тарифа, имени.
- `GET /api/dev/users?tenant_id=` — все пользователи.
- `PATCH /api/dev/users/{id}` — роль/tenant/активность.
- `POST /api/dev/users/{id}/disable|enable` — блокировка/разблокировка.
- `POST /api/dev/users/{id}/reset-password` — сброс пароля (без тела → генерируется надёжный пароль).
- `POST /api/dev/invite` — инвайт пользователя (возвращает `invite_token` и ссылку).
- `POST /api/dev/impersonate` — вход в кабинет клиента по `user_id` или `tenant_id` (выдаёт токен клиента).

## Управление пользователями

Роли: `platform_admin`, `client_admin`, `client_user`.

- `POST /api/auth/accept-invite` `{token, password}` — активация по инвайту, выдаёт токен.
- Логин блокированного пользователя → `403`.
- Клиентский админ: `GET /api/users`, `POST /api/users/invite`, `PATCH /api/users/{id}` (роль/блокировка), `POST /api/users/{id}/reset-password` — в рамках своего tenant.

## Поддержка (чат клиент ↔ разработчики)

Треды с историей, статусами и быстрыми ответами, привязка к tenant.

- `POST /api/support/threads` `{subject, message, priority}` — создать тред (клиент).
- `GET /api/support/threads?status=&tenant_id=` — список (клиент видит свой tenant, platform_admin — все).
- `GET /api/support/threads/{id}` — тред + полная история сообщений.
- `POST /api/support/threads/{id}/messages` — сообщение. Ответ разработчика: `open→pending`; ответ клиента: `pending/resolved→open`.
- `PATCH /api/support/threads/{id}` — статус (`open/pending/resolved/closed`); приоритет и assignee — только platform_admin.
- Быстрые ответы: `GET/POST/DELETE /api/support/quick-replies` (глобальные `tenant_id=null` — только platform_admin; tenant-локальные — client_admin).

## SIP / телефония (реальный слой)

Провайдеры: `asterisk_ari` (ARI originate + Stasis), `twilio` (Programmable Voice REST), `mock` (локально).
Креды провайдера — в `SipTrunk.settings_json` (`ari_url/ari_app/ari_user/ari_pass`, `account_sid/auth_token/voice_url/status_callback`, `trunk_token`, `recording`).

- Транки: `POST/GET/DELETE /api/sip-trunks` (provider, host, port, transport, register, settings_json).
- Номера: `POST/GET/DELETE /api/phone-numbers` (number, capability, trunk_id, inbound_scenario_id).
- Маршруты: `POST/GET/DELETE /api/call-routes` (direction, pattern, scenario_id, priority) — входящий DID → сценарий.
- Исходящий: `POST /api/calls/outbound` — реальный originate через провайдер, пишет `provider_call_id` + события.
- Входящий webhook оператора: `POST /api/telephony/inbound` `{to_number, from_number, provider_call_id, trunk_token}` — матчит маршрут, создаёт звонок.
- События/записи webhook: `POST /api/telephony/events` `{provider_call_id, event, duration_seconds, recording_url, trunk_token}` — нормализует статусы (ringing/answered/hangup/failed/recording).
- Таймлайн: `GET /api/calls/{id}/events`; запись: `GET /api/calls/{id}/recording`.
- Webhooks аутентифицируются по `trunk_token` из `settings_json`, не по JWT.

## Маркетплейс шаблонов сценариев

Готовые сценарии по нишам: салон, стоматология, клиника, авто, недвижимость, support desk.

- `GET /api/templates` — каталог (key, title, industry, description, node_count).
- `GET /api/templates/{key}` — полный шаблон (system_prompt, script_json, knowledge_base, tools).
- `POST /api/templates/{key}/instantiate` `{name?}` — создать редактируемый Scenario в своём tenant (client_admin).

Шаблоны в [templates.py](backend/app/services/templates.py): hybrid-скрипт с триггер-нодами и действиями (kb_lookup/crm_*/handoff) + сид базы знаний.

## Биллинг / подписки

Пакеты минут, доп. минуты, лимиты, биллинг, уведомления об исчерпании.

- `GET /api/billing/plans` — тарифы (`included_minutes`, `overage_per_minute`, лимиты) + пакеты доп. минут.
- `GET /api/billing/subscription` — текущая подписка + usage (used/included/remaining/extra/percent).
- `POST /api/billing/subscribe` `{plan}` — активация тарифа, новый 30-дневный период, транзакция.
- `POST /api/billing/topup` `{package}` — покупка пакета доп. минут (pack_500/2000/10000).
- `GET /api/billing/transactions` — история (subscription/topup/overage).
- `GET /api/billing/notifications` — уведомления об исчерпании (80/95/100%); `POST .../{id}/read`.
- `GET /api/dev/billing/overview` — сводка по всем tenant (platform_admin).

Учёт минут ([billing.py](backend/app/services/billing.py)): по завершении звонка (`telephony/events` hangup) списывается `ceil(сек/60)` минут — сначала включённые, потом доп. баланс, дальше овередж (тарифицируется + транзакция). Пороги 80/95/100% поднимают persistent-уведомления один раз за период. Тариф tenant синхронизируется с super-panel.

## Простое написание сценариев (DSL)

Чтобы не писать `script_json` руками — текстовый DSL, который компилится в сценарий.
Модуль: [scenario_dsl.py](backend/app/services/scenario_dsl.py).

Пример:

```
:: * greet                 # '*' — стартовая нода
say Здравствуйте! Чем помогу?
goto price
goto book

:: price
when цена, стоимость, сколько
say Стоимость зависит от услуги.
do kb_lookup
listen after

:: book
when записаться, запись
say Запишу вас. Назовите услугу и время.
do crm_lookup
do crm_offer_slots
do crm_create_booking

:: agent
when оператор, человек
say Передаю администратору.
do handoff
```

Директивы внутри блока ноды (`::`):
- `:: [*] <id>` — нода (`*` = стартовая);
- `when a, b, c` — слова-триггеры;
- `say <текст>` — что бот говорит (можно несколько строк);
- `do <тип> k=v` — действие (напр. `do http_request url=https://x method=POST`);
- `listen before|after` — слушать клиента до/после;
- `goto <id>` / `goto <id> if <слово>` — переход (с условием по слову).

Эндпоинты (любой авторизованный):
- `GET /api/scenario-tools/actions` — каталог всех действий и их параметров + справка по DSL;
- `POST /api/scenario-tools/compile` `{dsl}` → `{script_json, errors, warnings}`;
- `POST /api/scenario-tools/validate` `{script_json}` → ошибки/предупреждения визуального редактора;
- `POST /api/scenario-tools/decompile` `{script_json}` → DSL (для редактирования старых сценариев);
- `POST /api/scenario-tools/dry-run` `{dsl|script_json, mode, messages[]}` → для каждой фразы: какая нода сработала, что бот ответит, какие действия вызвались (offline, без CRM/HTTP/LLM);
- `POST /api/scenarios/from-dsl` `{name, dsl, mode, ...}` → компилит и создаёт реальный Scenario.

Workflow разработчика: пишешь DSL → `compile` (видишь ошибки) → `dry-run` (гоняешь фразы) → `from-dsl` (создаёшь). Старый сценарий: `decompile` → правишь текст → `compile`.

## Минимальный production-чеклист

- заменить `SECRET_KEY`;
- перейти с SQLite на PostgreSQL;
- зашифровать `password_secret` и `token_secret` через KMS/Vault;
- добавить audit log действий dev-панели;
- добавить rate limit и IP allowlist для dev;
- подключить Sentry/Prometheus/Grafana;
- добавить job queue для массовых обзвонов;
- добавить хранение аудиозаписей в S3-compatible storage;
- добавить согласия/юридические уведомления для звонков по требованиям вашей юрисдикции.

## Структура

```text
backend/app/api       REST и WebSocket API
backend/app/models    SQLAlchemy модели
backend/app/services  AI voice engine
backend/app/telephony SIP/звонковый gateway
backend/app/crm       CRM адаптеры
frontend/src          React кабинет
```
