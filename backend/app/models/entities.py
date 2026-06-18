from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, JSON, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.db import Base

class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(30), default="active")  # active, trial, suspended
    plan: Mapped[str] = mapped_column(String(30), default="trial")     # trial, starter, pro, enterprise
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[str] = mapped_column(String(30), default="client_user")  # platform_admin, client_admin, client_user
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(30), default="active")  # active, invited, disabled
    invite_token: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())
    tenant = relationship("Tenant")

class SipTrunk(Base):
    __tablename__ = "sip_trunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(40), default="mock")  # asterisk_ari, twilio, mock
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=5060)
    transport: Mapped[str] = mapped_column(String(10), default="udp")  # udp, tcp, tls
    username: Mapped[str] = mapped_column(String(120))
    password_secret: Mapped[str] = mapped_column(String(255))
    from_number: Mapped[str] = mapped_column(String(50))
    register: Mapped[bool] = mapped_column(Boolean, default=True)
    settings_json: Mapped[dict] = mapped_column(JSON, default={})  # provider creds: ari_url/app, twilio sid/token, recording
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class PhoneNumber(Base):
    __tablename__ = "phone_numbers"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    trunk_id: Mapped[int | None] = mapped_column(ForeignKey("sip_trunks.id"), nullable=True)
    number: Mapped[str] = mapped_column(String(50), index=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    capability: Mapped[str] = mapped_column(String(20), default="both")  # inbound, outbound, both
    inbound_scenario_id: Mapped[int | None] = mapped_column(ForeignKey("scenarios.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class CallRoute(Base):
    __tablename__ = "call_routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    direction: Mapped[str] = mapped_column(String(20), default="inbound")  # inbound, outbound
    pattern: Mapped[str] = mapped_column(String(80), default="*")  # DID/prefix match, * = any
    number_id: Mapped[int | None] = mapped_column(ForeignKey("phone_numbers.id"), nullable=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id"))
    trunk_id: Mapped[int | None] = mapped_column(ForeignKey("sip_trunks.id"), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class CallEvent(Base):
    __tablename__ = "call_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("calls.id"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))  # initiated, ringing, answered, dtmf, recording, hangup, failed
    payload_json: Mapped[dict] = mapped_column(JSON, default={})
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class Scenario(Base):
    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    mode: Mapped[str] = mapped_column(String(30), default="hybrid") # script, ai, hybrid
    system_prompt: Mapped[str] = mapped_column(Text)
    script_json: Mapped[dict] = mapped_column(JSON, default={})
    knowledge_base: Mapped[str] = mapped_column(Text, default="")
    tools_json: Mapped[dict] = mapped_column(JSON, default={})
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class ScenarioVersion(Base):
    __tablename__ = "scenario_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft, published, archived
    name: Mapped[str] = mapped_column(String(160))
    mode: Mapped[str] = mapped_column(String(30), default="hybrid")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    script_json: Mapped[dict] = mapped_column(JSON, default={})
    knowledge_base: Mapped[str] = mapped_column(Text, default="")
    tools_json: Mapped[dict] = mapped_column(JSON, default={})
    changelog: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class CrmConnection(Base):
    __tablename__ = "crm_connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(60)) # yclients, amo, bitrix, custom_webhook
    base_url: Mapped[str] = mapped_column(String(255), default="")
    token_secret: Mapped[str] = mapped_column(Text, default="")
    mapping_json: Mapped[dict] = mapped_column(JSON, default={})
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    scenario_id: Mapped[int | None] = mapped_column(ForeignKey("scenarios.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text, default="")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class Call(Base):
    __tablename__ = "calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    scenario_id: Mapped[int | None] = mapped_column(ForeignKey("scenarios.id"), nullable=True)
    trunk_id: Mapped[int | None] = mapped_column(ForeignKey("sip_trunks.id"), nullable=True)
    number_id: Mapped[int | None] = mapped_column(ForeignKey("phone_numbers.id"), nullable=True)
    phone: Mapped[str] = mapped_column(String(50))
    direction: Mapped[str] = mapped_column(String(20), default="outbound")
    status: Mapped[str] = mapped_column(String(30), default="created")
    provider_call_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    recording_url: Mapped[str] = mapped_column(String(500), default="")
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    transcript: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    lead_status: Mapped[str] = mapped_column(String(50), default="new")
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class SupportThread(Base):
    __tablename__ = "support_threads"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open, pending, resolved, closed
    priority: Mapped[str] = mapped_column(String(20), default="normal")  # low, normal, high, urgent
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())
    last_message_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class SupportMessage(Base):
    __tablename__ = "support_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("support_threads.id"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    sender_role: Mapped[str] = mapped_column(String(30))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class QuickReply(Base):
    __tablename__ = "quick_replies"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)  # NULL = global
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True, unique=True)
    plan: Mapped[str] = mapped_column(String(30), default="trial")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active, past_due, canceled
    included_minutes: Mapped[int] = mapped_column(Integer, default=0)   # -1 = unlimited
    used_minutes: Mapped[int] = mapped_column(Integer, default=0)
    extra_minutes: Mapped[int] = mapped_column(Integer, default=0)      # purchased top-up balance
    period_start: Mapped[str] = mapped_column(DateTime, server_default=func.now())
    period_end: Mapped[str | None] = mapped_column(DateTime, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=True)
    notified_threshold: Mapped[int] = mapped_column(Integer, default=0)  # highest % threshold already alerted
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class BillingTransaction(Base):
    __tablename__ = "billing_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))  # subscription, topup, overage
    description: Mapped[str] = mapped_column(String(200), default="")
    amount: Mapped[float] = mapped_column(Integer, default=0)   # in currency minor units / RUB
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(10), default="RUB")
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class BillingNotification(Base):
    __tablename__ = "billing_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    level: Mapped[str] = mapped_column(String(20))  # warning, critical, exhausted
    message: Mapped[str] = mapped_column(String(300))
    threshold: Mapped[int] = mapped_column(Integer, default=0)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(40), default="platform")  # platform, tenant, auth, call, billing
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), default="")
    entity_id: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="success")
    ip_address: Mapped[str] = mapped_column(String(80), default="")
    payload_json: Mapped[dict] = mapped_column(JSON, default={})
    created_at: Mapped[str] = mapped_column(DateTime, server_default=func.now())
