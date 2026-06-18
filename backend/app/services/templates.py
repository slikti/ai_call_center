"""Scenario templates marketplace.

Ready-to-use scenario blueprints per industry. Clients instantiate a template
into their tenant as a real editable Scenario. Each template carries a hybrid
script (trigger nodes + actions) plus a seed knowledge base.
"""
from __future__ import annotations


def _node(node_id: str, triggers: list[str], answer: str, actions: list[dict] | None = None) -> dict:
    node = {"id": node_id, "triggers": triggers, "answer": answer}
    if actions:
        node["actions"] = actions
    return node


TEMPLATES: dict[str, dict] = {
    "salon": {
        "key": "salon",
        "title": "Салон красоты",
        "industry": "beauty",
        "description": "Запись на услуги, цены, перенос/отмена, проверка клиента в CRM.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-администратор салона красоты. Вежливо уточняй услугу, мастера и время, предлагай запись.",
        "knowledge_base": "Салон работает 10:00–21:00 без выходных. Услуги: стрижка, окрашивание, маникюр, педикюр. Перенос за 2 часа до визита.",
        "script_json": {"nodes": [
            _node("price", ["цена", "стоимость", "сколько"], "Стоимость зависит от услуги. Какая услуга вас интересует?", [{"type": "kb_lookup"}]),
            _node("book", ["записаться", "запись", "хочу"], "Конечно, запишу вас. Назовите услугу, день и удобное время.", [{"type": "crm_lookup"}, {"type": "crm_offer_slots"}, {"type": "crm_create_booking"}]),
            _node("agent", ["оператор", "человек", "администратор"], "Передам администратору. Как к вам обращаться?", [{"type": "handoff"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
    "dental": {
        "key": "dental",
        "title": "Стоматология",
        "industry": "dental",
        "description": "Запись к врачу, услуги и цены, напоминания, неотложные обращения.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-администратор стоматологии. Уточняй жалобу, врача и время. При острой боли предлагай ближайшее окно.",
        "knowledge_base": "Клиника 09:00–20:00. Услуги: лечение кариеса, имплантация, гигиена, ортодонтия. Первичная консультация бесплатно.",
        "script_json": {"nodes": [
            _node("pain", ["боль", "болит", "срочно", "остро"], "Понимаю, это неприятно. Подберу ближайшее свободное время к врачу.", [{"type": "crm_offer_slots"}, {"type": "crm_create_booking"}]),
            _node("price", ["цена", "стоимость", "имплант"], "Назову цены по услуге. Что именно интересует?", [{"type": "kb_lookup"}]),
            _node("book", ["записаться", "запись", "приём"], "Запишу вас. К какому специалисту и на какой день?", [{"type": "crm_lookup"}, {"type": "crm_create_booking"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
    "clinic": {
        "key": "clinic",
        "title": "Медицинская клиника",
        "industry": "healthcare",
        "description": "Запись к специалистам, анализы, результаты, маршрутизация по отделениям.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-регистратор медцентра. Уточняй специальность, врача, время. Маршрутизируй к нужному отделению.",
        "knowledge_base": "Центр 08:00–21:00. Специалисты: терапевт, кардиолог, невролог, лаборатория. Результаты анализов — в личном кабинете.",
        "script_json": {"nodes": [
            _node("doctor", ["врач", "специалист", "записаться", "приём"], "Запишу к специалисту. Какая специальность и удобный день?", [{"type": "crm_lookup"}, {"type": "crm_offer_slots"}, {"type": "crm_create_booking"}]),
            _node("labs", ["анализ", "результат", "кровь"], "По анализам помогу. Уточните, сдавали ли вы их у нас.", [{"type": "kb_lookup"}]),
            _node("agent", ["оператор", "человек"], "Соединю с регистратурой.", [{"type": "handoff"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
    "auto": {
        "key": "auto",
        "title": "Автосервис",
        "industry": "automotive",
        "description": "Запись на ТО/ремонт, расчёт стоимости, статус заказа, эвакуатор.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-приёмщик автосервиса. Уточняй марку, модель, проблему и время. Предлагай запись и оценку работ.",
        "knowledge_base": "Сервис 09:00–20:00. Услуги: ТО, диагностика, ремонт ходовой, шиномонтаж. Диагностика от 1500 руб.",
        "script_json": {"nodes": [
            _node("service", ["то", "ремонт", "записаться", "диагностика"], "Запишу на сервис. Какая марка, модель и что беспокоит?", [{"type": "crm_lookup"}, {"type": "crm_offer_slots"}, {"type": "crm_create_booking"}]),
            _node("price", ["цена", "стоимость", "сколько"], "Оценю стоимость работ. Опишите проблему подробнее.", [{"type": "kb_lookup"}]),
            _node("status", ["статус", "готово", "заказ"], "Проверю статус вашего заказа по номеру или авто.", [{"type": "crm_lookup"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
    "realestate": {
        "key": "realestate",
        "title": "Недвижимость",
        "industry": "realestate",
        "description": "Подбор объектов, запись на показ, квалификация лида, обратный звонок.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-консультант агентства недвижимости. Квалифицируй запрос: покупка/аренда, бюджет, район. Предлагай показ.",
        "knowledge_base": "Работаем с жильём и коммерцией. Услуги: подбор, показ, сопровождение сделки, ипотека. Показы по записи.",
        "script_json": {"nodes": [
            _node("buy", ["купить", "покупка", "квартира", "дом"], "Подберу варианты. Какой бюджет и район интересуют?", [{"type": "kb_lookup"}, {"type": "crm_create_lead"}]),
            _node("rent", ["аренда", "снять", "арендовать"], "Помогу с арендой. На какой срок и бюджет?", [{"type": "crm_create_lead"}]),
            _node("view", ["показ", "посмотреть", "встреча"], "Запишу на показ. Какой день и время удобны?", [{"type": "crm_offer_slots"}, {"type": "crm_create_booking"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
    "support_desk": {
        "key": "support_desk",
        "title": "Служба поддержки",
        "industry": "support",
        "description": "Приём обращений, FAQ из базы знаний, создание тикета, эскалация.",
        "mode": "hybrid",
        "system_prompt": "Ты AI-агент поддержки. Сначала ищи ответ в базе знаний, при необходимости создавай тикет и эскалируй оператору.",
        "knowledge_base": "Поддержка 24/7. Частые темы: вход в аккаунт, оплата, возвраты, технические сбои. SLA первичного ответа — 15 минут.",
        "script_json": {"nodes": [
            _node("faq", ["как", "вопрос", "не работает", "ошибка", "проблема"], "Помогу разобраться. Сейчас проверю по базе знаний.", [{"type": "kb_lookup"}, {"type": "ai_fallback"}]),
            _node("ticket", ["тикет", "заявка", "жалоба", "обращение"], "Создам обращение и передам в нужный отдел.", [{"type": "crm_create_lead"}, {"type": "http_request", "method": "POST"}]),
            _node("agent", ["оператор", "человек", "поддержка"], "Соединяю с живым специалистом.", [{"type": "handoff"}]),
        ]},
        "tools_json": {"crm": True, "kb": True},
    },
}


def list_templates() -> list[dict]:
    return [
        {"key": t["key"], "title": t["title"], "industry": t["industry"],
         "description": t["description"], "mode": t["mode"],
         "node_count": len(t["script_json"].get("nodes", []))}
        for t in TEMPLATES.values()
    ]


def get_template(key: str) -> dict | None:
    return TEMPLATES.get(key)
