"""Real scenario action executors.

Replaces the previous mock string responses with live integrations:
  - kb_lookup        -> search uploaded knowledge base
  - crm_lookup/...   -> live CRM REST/webhook calls
  - http_request/webhook -> live outbound HTTP
  - google_doc_append    -> live Google Docs API batchUpdate
  - ai_fallback      -> LLM answer grounded in the knowledge base

Each executor returns ActionResult(speech, data, ok). `speech` is what the agent
says to the caller; `data` is the structured integration result for logging/CRM.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings
from app.crm.adapters import get_crm_adapter
from app.services.knowledge_base import KnowledgeBase


@dataclass
class ActionResult:
    speech: str = ""
    ok: bool = True
    data: dict = field(default_factory=dict)


@dataclass
class ExecutionContext:
    tenant_id: int
    knowledge_base: KnowledgeBase | None = None
    crm_provider: str = ""
    crm_base_url: str = ""
    crm_token: str = ""
    crm_mapping: dict = field(default_factory=dict)
    system_prompt: str = ""
    call_meta: dict = field(default_factory=dict)  # phone, scenario, etc.


class ActionExecutor:
    def __init__(self, ctx: ExecutionContext):
        self.ctx = ctx
        self._crm = None

    @property
    def crm(self):
        if self._crm is None:
            self._crm = get_crm_adapter(
                self.ctx.crm_provider,
                self.ctx.crm_base_url,
                self.ctx.crm_token,
                self.ctx.crm_mapping,
            )
        return self._crm

    def _client_payload(self, user_text: str, extra: dict | None = None) -> dict:
        payload = {
            "tenant_id": self.ctx.tenant_id,
            "phone": self.ctx.call_meta.get("phone", ""),
            "scenario": self.ctx.call_meta.get("scenario", ""),
            "user_text": user_text,
        }
        if extra:
            payload.update(extra)
        return payload

    async def execute(self, action: dict, user_text: str) -> ActionResult:
        action_type = action.get("type", "note")
        handler = getattr(self, f"_do_{action_type}", None)
        if handler is None:
            return ActionResult(speech="", data={"type": action_type, "skipped": True})
        try:
            return await handler(action, user_text)
        except Exception as exc:  # never break the call flow on integration error
            return ActionResult(
                speech="", ok=False, data={"type": action_type, "error": str(exc)}
            )

    # --- knowledge base -------------------------------------------------
    async def _do_kb_lookup(self, action: dict, user_text: str) -> ActionResult:
        kb = self.ctx.knowledge_base
        if not kb:
            return ActionResult(speech="", ok=False, data={"error": "no knowledge base", "kb_answer_found": False})
        query = action.get("query") or user_text
        hits = kb.search(query, top_k=int(action.get("top_k", 2)))
        if not hits:
            return ActionResult(speech="", data={"hits": 0, "kb_answer_found": False})
        best = hits[0]
        return ActionResult(
            speech=best.text.replace("\n", " ").strip(),
            data={"hits": len(hits), "source": best.source, "score": round(best.score, 4), "kb_answer_found": True},
        )

    # --- AI fallback ----------------------------------------------------
    async def _do_ai_fallback(self, action: dict, user_text: str) -> ActionResult:
        answer = await generate_ai_answer(
            user_text,
            system_prompt=self.ctx.system_prompt,
            knowledge_base=self.ctx.knowledge_base,
        )
        return ActionResult(speech=answer, data={"ai": True, "questions_present": True})

    # --- CRM ------------------------------------------------------------
    async def _do_crm_lookup(self, action: dict, user_text: str) -> ActionResult:
        res = await self.crm.find_client(self._client_payload(user_text))
        found = bool(res.get("data", {}).get("found")) if isinstance(res.get("data"), dict) else False
        appointment_found = bool(res.get("data", {}).get("appointment_found")) if isinstance(res.get("data"), dict) else False
        service = res.get("data", {}).get("service") if isinstance(res.get("data"), dict) else None
        slot = res.get("data", {}).get("slot") if isinstance(res.get("data"), dict) else None
        speech = (
            "Вижу вас в базе, нашёл вашу карточку."
            if found
            else "Проверил базу — вы у нас впервые, оформлю новую карточку."
        )
        data = dict(res)
        data.update({
            "client_found": found,
            "appointment_found": appointment_found,
            "service": service,
            "slot": slot,
            "phone": self.ctx.call_meta.get("phone", ""),
        })
        return ActionResult(speech=speech if res.get("ok") else "", ok=res.get("ok", False), data=data)

    async def _do_crm_create_lead(self, action: dict, user_text: str) -> ActionResult:
        res = await self.crm.create_lead(self._client_payload(user_text, action.get("fields")))
        return ActionResult(
            speech="Создал заявку, передам администратору." if res.get("ok") else "",
            ok=res.get("ok", False),
            data={**res, "lead_created": bool(res.get("ok")), "lead_status": "created" if res.get("ok") else "failed"},
        )

    async def _do_crm_offer_slots(self, action: dict, user_text: str) -> ActionResult:
        res = await self.crm.offer_slots(self._client_payload(user_text, action.get("fields")))
        slots = res.get("data", {}).get("slots") if isinstance(res.get("data"), dict) else None
        selected = slots[0] if slots else None
        if slots:
            shown = ", ".join(str(s) for s in slots[:3])
            speech = f"Свободно: {shown}. Какое время удобно?"
        else:
            speech = "Уточняю свободные окна, подскажите желаемый день и время."
        return ActionResult(
            speech=speech,
            ok=res.get("ok", False),
            data={**res, "slot": selected, "slot_confirmed": False},
        )

    async def _do_crm_create_booking(self, action: dict, user_text: str) -> ActionResult:
        res = await self.crm.create_booking(self._client_payload(user_text, action.get("fields")))
        return ActionResult(
            speech="Записал вас, отправлю подтверждение." if res.get("ok") else "",
            ok=res.get("ok", False),
            data={**res, "slot_confirmed": bool(res.get("ok")), "appointment_status": "confirmed" if res.get("ok") else "failed"},
        )

    # --- HTTP / webhook -------------------------------------------------
    async def _do_http_request(self, action: dict, user_text: str) -> ActionResult:
        return await self._http(action, user_text)

    async def _do_webhook(self, action: dict, user_text: str) -> ActionResult:
        return await self._http(action, user_text)

    async def _http(self, action: dict, user_text: str) -> ActionResult:
        url = action.get("url")
        if not url:
            return ActionResult(speech="", ok=False, data={"error": "no url"})
        method = (action.get("method") or "POST").upper()
        headers = action.get("headers") or {}
        body = action.get("body")
        if body is None:
            body = self._client_payload(user_text)
        async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
            resp = await client.request(
                method,
                url,
                json=body if method in {"POST", "PUT", "PATCH"} else None,
                params=body if method == "GET" else None,
                headers=headers,
            )
        try:
            data: Any = resp.json()
        except ValueError:
            data = resp.text[:1000]
        return ActionResult(
            speech=action.get("speech", ""),
            ok=resp.is_success,
            data={"status": resp.status_code, "body": data},
        )

    # --- Google Docs ----------------------------------------------------
    async def _do_google_doc_append(self, action: dict, user_text: str) -> ActionResult:
        document_id = action.get("document_id") or action.get("target")
        token = action.get("access_token") or settings.google_access_token
        if not document_id:
            return ActionResult(speech="", ok=False, data={"error": "no document_id"})
        if not token:
            return ActionResult(
                speech="", ok=False, data={"error": "no google_access_token configured"}
            )
        text = action.get("text") or self._format_doc_line(user_text)
        url = f"https://docs.googleapis.com/v1/documents/{document_id}:batchUpdate"
        payload = {
            "requests": [
                {"insertText": {"endOfSegmentLocation": {}, "text": text + "\n"}}
            ]
        }
        async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )
        ok = resp.is_success
        return ActionResult(
            speech="",
            ok=ok,
            data={"status": resp.status_code, "document_id": document_id, "body": resp.text[:500]},
        )

    def _format_doc_line(self, user_text: str) -> str:
        meta = self.ctx.call_meta
        phone = meta.get("phone", "")
        return f"Звонок {phone}: {user_text}".strip()

    # --- misc -----------------------------------------------------------
    async def _do_listen_human(self, action: dict, user_text: str) -> ActionResult:
        has_question = "?" in user_text or "вопрос" in user_text.lower()
        return ActionResult(speech="", data={"listen": True, "questions_present": has_question})

    async def _do_handoff(self, action: dict, user_text: str) -> ActionResult:
        return ActionResult(
            speech="Передаю вас живому администратору, оставайтесь на линии.",
            data={"handoff": True},
        )


async def generate_ai_answer(
    user_text: str,
    system_prompt: str = "",
    knowledge_base: KnowledgeBase | None = None,
    model: str | None = None,
) -> str:
    """Grounded LLM answer. Falls back to a KB snippet if no API key is set."""
    kb_context = ""
    if knowledge_base:
        kb_context = knowledge_base.context_for(user_text, top_k=3)

    if not settings.openai_api_key:
        if kb_context:
            return kb_context.split("\n\n")[0]
        return (
            "Я вас понял. Уточню детали и помогу — могу записать, перенести, "
            "ответить на вопрос или передать оператору."
        )

    sys = system_prompt or "Ты вежливый AI-оператор колл-центра. Отвечай кратко и по делу."
    if kb_context:
        sys += "\n\nИспользуй базу знаний компании:\n" + kb_context
    payload = {
        "model": model or settings.openai_model,
        "messages": [
            {"role": "system", "content": sys},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.3,
    }
    try:
        async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
            resp = await client.post(
                f"{settings.openai_base_url.rstrip('/')}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, IndexError):
        if kb_context:
            return kb_context.split("\n\n")[0]
        return "Сейчас уточню и вернусь с ответом."
