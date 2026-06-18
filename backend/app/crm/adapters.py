"""CRM adapters: real HTTP integrations for scenario actions.

Each adapter speaks to a provider over HTTP. Endpoints/field mapping come from the
CrmConnection.mapping_json so a single generic REST adapter covers YCLIENTS / amoCRM /
Bitrix24 / custom webhooks without bespoke SDKs. mapping_json keys (all optional):

    {
      "endpoints": {
        "find_client": "/clients/search",
        "create_lead": "/leads",
        "offer_slots": "/booking/slots",
        "create_booking": "/booking",
        "push_result": "/calls"
      },
      "headers": {"X-Partner-Id": "..."},
      "auth": "bearer" | "header:<Name>" | "query:<param>"
    }
"""
from __future__ import annotations

from typing import Any, Protocol

import httpx

from app.core.config import settings


class CRMAdapter(Protocol):
    async def push_call_result(self, payload: dict) -> dict: ...
    async def find_client(self, payload: dict) -> dict: ...
    async def create_lead(self, payload: dict) -> dict: ...
    async def offer_slots(self, payload: dict) -> dict: ...
    async def create_booking(self, payload: dict) -> dict: ...


class RestCRMAdapter:
    """Generic authenticated REST adapter driven by mapping_json."""

    DEFAULT_ENDPOINTS = {
        "find_client": "/clients/search",
        "create_lead": "/leads",
        "offer_slots": "/booking/slots",
        "create_booking": "/booking",
        "push_result": "/calls",
    }

    def __init__(self, base_url: str, token: str = "", mapping: dict | None = None):
        self.base_url = (base_url or "").rstrip("/")
        self.token = token or ""
        mapping = mapping or {}
        self.endpoints = {**self.DEFAULT_ENDPOINTS, **(mapping.get("endpoints") or {})}
        self.extra_headers = mapping.get("headers") or {}
        self.auth_mode = mapping.get("auth", "bearer")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.token:
            if self.auth_mode == "bearer":
                headers["Authorization"] = f"Bearer {self.token}"
            elif self.auth_mode.startswith("header:"):
                headers[self.auth_mode.split(":", 1)[1]] = self.token
        return headers

    def _params(self) -> dict[str, str]:
        if self.token and self.auth_mode.startswith("query:"):
            return {self.auth_mode.split(":", 1)[1]: self.token}
        return {}

    async def _call(self, key: str, payload: dict, method: str = "POST") -> dict:
        if not self.base_url:
            return {"ok": False, "error": "CRM base_url is empty"}
        endpoint = self.endpoints.get(key)
        if not endpoint:
            return {"ok": False, "error": f"No endpoint mapped for '{key}'"}
        url = endpoint if endpoint.startswith("http") else self.base_url + endpoint
        try:
            async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
                resp = await client.request(
                    method, url, json=payload, headers=self._headers(), params=self._params()
                )
            body: Any
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:1000]
            return {"ok": resp.is_success, "status": resp.status_code, "data": body}
        except httpx.HTTPError as exc:
            return {"ok": False, "error": str(exc)}

    async def push_call_result(self, payload: dict) -> dict:
        return await self._call("push_result", payload)

    async def find_client(self, payload: dict) -> dict:
        return await self._call("find_client", payload)

    async def create_lead(self, payload: dict) -> dict:
        return await self._call("create_lead", payload)

    async def offer_slots(self, payload: dict) -> dict:
        return await self._call("offer_slots", payload, method="GET")

    async def create_booking(self, payload: dict) -> dict:
        return await self._call("create_booking", payload)


class WebhookCRMAdapter(RestCRMAdapter):
    """Single-endpoint webhook: every action POSTs to base_url with an `action` field."""

    async def _call(self, key: str, payload: dict, method: str = "POST") -> dict:
        if not self.base_url:
            return {"ok": False, "error": "CRM webhook URL is empty"}
        try:
            async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
                resp = await client.post(
                    self.base_url, json={"action": key, **payload}, headers=self._headers()
                )
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:1000]
            return {"ok": resp.is_success, "status": resp.status_code, "data": body}
        except httpx.HTTPError as exc:
            return {"ok": False, "error": str(exc)}


class MockCRMAdapter:
    """Fallback when no CRM is connected — keeps the product runnable locally."""

    async def push_call_result(self, payload: dict) -> dict:
        return {"ok": True, "mock": True, "payload": payload}

    async def find_client(self, payload: dict) -> dict:
        return {"ok": True, "mock": True, "found": False, "payload": payload}

    async def create_lead(self, payload: dict) -> dict:
        return {"ok": True, "mock": True, "lead_id": None, "payload": payload}

    async def offer_slots(self, payload: dict) -> dict:
        return {"ok": True, "mock": True, "slots": [], "payload": payload}

    async def create_booking(self, payload: dict) -> dict:
        return {"ok": True, "mock": True, "booking_id": None, "payload": payload}


def get_crm_adapter(
    provider: str, base_url: str = "", token: str = "", mapping: dict | None = None
) -> CRMAdapter:
    if provider == "custom_webhook":
        return WebhookCRMAdapter(base_url, token, mapping)
    if provider in {"yclients", "amo", "bitrix", "rest"} and base_url:
        return RestCRMAdapter(base_url, token, mapping)
    return MockCRMAdapter()
