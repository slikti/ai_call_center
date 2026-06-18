# Архитектура production-версии

## Поток звонка

1. Клиент звонит или система делает исходящий вызов.
2. SIP/Asterisk/Twilio поднимает call session.
3. Audio bridge отправляет аудио в Voice Engine.
4. Voice Engine делает streaming STT.
5. Dialogue Orchestrator выбирает: script node, RAG по базе знаний, CRM tool call, оператор.
6. LLM генерирует ответ потоком.
7. TTS озвучивает первые чанки до окончания полного ответа.
8. Итог звонка пишется в Call, CRM и аналитику.

## Таблицы

- tenants — клиентские кабинеты.
- users — пользователи и dev-аккаунты.
- scenarios — промпт, база знаний, JSON-скрипты.
- sip_trunks — SIP-настройки клиента.
- crm_connections — CRM/provider/mapping.
- calls — история звонков, статусы, расшифровки, итоги.

## Роли

- user: видит только свой tenant, статистику, сценарии, CRM/SIP, звонки.
- dev: управляет кабинетами, пользователями, логинами, сценариями и интеграциями.

## CRM mapping

`mapping_json` должен описывать, какие поля результата звонка куда отправлять:

```json
{
  "phone": "client.phone",
  "summary": "lead.note",
  "lead_status": "lead.status",
  "appointment_time": "booking.datetime"
}
```
