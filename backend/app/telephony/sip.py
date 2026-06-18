"""Real telephony layer.

Provider-pluggable gateway for outbound originate + a normalizer for inbound/event
webhooks. Concrete providers:

  - AsteriskARIGateway: Asterisk REST Interface (ARI). originate -> POST /ari/channels,
    Stasis app drives the media bridge to the voice engine.
  - TwilioGateway: Twilio Programmable Voice REST (Calls resource) with status callbacks
    and recording.
  - MockGateway: local fallback so the product runs without a carrier.

SipTrunk.settings_json carries provider creds:
  asterisk_ari: {"ari_url": "http://pbx:8088", "ari_app": "elia", "ari_user": "...", "ari_pass": "..."}
  twilio:       {"account_sid": "AC..", "auth_token": "..", "status_callback": "https://.../api/telephony/events"}
  any:          {"recording": true}
"""
from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from app.core.config import settings


@dataclass
class SipConfig:
    host: str
    username: str
    password: str
    from_number: str
    provider: str = "mock"
    port: int = 5060
    transport: str = "udp"
    settings: dict = field(default_factory=dict)


class TelephonyError(Exception):
    pass


class BaseGateway:
    def __init__(self, sip: SipConfig):
        self.sip = sip

    async def originate(self, phone: str, scenario_id: int, call_id: int | None = None) -> dict:
        raise NotImplementedError

    async def fetch_recording(self, provider_call_id: str) -> str:
        return ""


class MockGateway(BaseGateway):
    async def originate(self, phone: str, scenario_id: int, call_id: int | None = None) -> dict:
        return {
            "ok": True,
            "provider": "mock",
            "provider_call_id": f"mock-{phone}-{scenario_id}",
            "status": "dialing",
        }


class AsteriskARIGateway(BaseGateway):
    async def originate(self, phone: str, scenario_id: int, call_id: int | None = None) -> dict:
        cfg = self.sip.settings or {}
        ari_url = (cfg.get("ari_url") or f"http://{self.sip.host}:8088").rstrip("/")
        app = cfg.get("ari_app", "elia")
        auth = (cfg.get("ari_user", self.sip.username), cfg.get("ari_pass", self.sip.password))
        endpoint = f"PJSIP/{phone}@{self.sip.name if hasattr(self.sip,'name') else 'trunk'}"
        endpoint = cfg.get("endpoint_template", "PJSIP/{phone}").format(phone=phone)
        params = {
            "endpoint": endpoint,
            "app": app,
            "callerId": self.sip.from_number,
            "appArgs": f"scenario={scenario_id},call={call_id or ''}",
            "timeout": cfg.get("timeout", 30),
        }
        try:
            async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
                resp = await client.post(f"{ari_url}/ari/channels", params=params, auth=auth)
            if not resp.is_success:
                return {"ok": False, "provider": "asterisk_ari", "status": "failed",
                        "error": f"ARI {resp.status_code}: {resp.text[:300]}"}
            data = resp.json()
            return {"ok": True, "provider": "asterisk_ari",
                    "provider_call_id": data.get("id", ""), "status": "dialing"}
        except httpx.HTTPError as exc:
            return {"ok": False, "provider": "asterisk_ari", "status": "failed", "error": str(exc)}


class TwilioGateway(BaseGateway):
    async def originate(self, phone: str, scenario_id: int, call_id: int | None = None) -> dict:
        cfg = self.sip.settings or {}
        sid = cfg.get("account_sid")
        token = cfg.get("auth_token")
        if not sid or not token:
            return {"ok": False, "provider": "twilio", "status": "failed",
                    "error": "Missing account_sid/auth_token in trunk settings"}
        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
        twiml_url = cfg.get("voice_url") or cfg.get("twiml_url")
        data = {
            "To": phone,
            "From": self.sip.from_number,
            "Url": twiml_url or "http://demo.twilio.com/docs/voice.xml",
        }
        if cfg.get("status_callback"):
            data["StatusCallback"] = cfg["status_callback"]
            data["StatusCallbackEvent"] = "initiated ringing answered completed"
        if cfg.get("recording"):
            data["Record"] = "true"
        try:
            async with httpx.AsyncClient(timeout=settings.http_action_timeout) as client:
                resp = await client.post(url, data=data, auth=(sid, token))
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if not resp.is_success:
                return {"ok": False, "provider": "twilio", "status": "failed",
                        "error": f"Twilio {resp.status_code}: {resp.text[:300]}"}
            return {"ok": True, "provider": "twilio",
                    "provider_call_id": body.get("sid", ""), "status": body.get("status", "dialing")}
        except httpx.HTTPError as exc:
            return {"ok": False, "provider": "twilio", "status": "failed", "error": str(exc)}


_PROVIDERS = {
    "asterisk_ari": AsteriskARIGateway,
    "twilio": TwilioGateway,
    "mock": MockGateway,
}


def get_gateway(sip: SipConfig) -> BaseGateway:
    return _PROVIDERS.get(sip.provider, MockGateway)(sip)


# Normalize provider event payloads into our internal CallEvent vocabulary.
_EVENT_MAP = {
    # Twilio CallStatus
    "initiated": "initiated", "queued": "initiated", "ringing": "ringing",
    "in-progress": "answered", "answered": "answered", "completed": "hangup",
    "busy": "failed", "failed": "failed", "no-answer": "failed", "canceled": "failed",
    # Asterisk ARI ChannelStateChange / events
    "Ring": "ringing", "Ringing": "ringing", "Up": "answered",
    "StasisStart": "answered", "StasisEnd": "hangup", "ChannelHangupRequest": "hangup",
    "ChannelDtmfReceived": "dtmf", "RecordingFinished": "recording",
}

_TERMINAL = {"hangup", "failed"}


def normalize_event(raw_type: str) -> str:
    return _EVENT_MAP.get(raw_type, (raw_type or "").lower() or "event")


def is_terminal(event_type: str) -> bool:
    return event_type in _TERMINAL


class TelephonyGateway:
    """Backward-compatible facade used by existing outbound flow."""

    async def originate(self, phone: str, sip: SipConfig, scenario_id: int, call_id: int | None = None) -> dict:
        return await get_gateway(sip).originate(phone, scenario_id, call_id)
