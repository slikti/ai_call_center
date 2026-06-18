from pydantic import BaseModel, ConfigDict, EmailStr, Field

class LoginIn(BaseModel):
    username: EmailStr
    password: str

class TenantCreate(BaseModel):
    name: str

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    role: str = "client_user"
    tenant_id: int | None = None

class TenantUpdate(BaseModel):
    name: str | None = None
    status: str | None = None   # active, trial, suspended
    plan: str | None = None     # trial, starter, pro, enterprise
    is_active: bool | None = None

class UserUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    tenant_id: int | None = None

class ResetPasswordIn(BaseModel):
    password: str | None = None  # if omitted, a strong password is generated

class InviteIn(BaseModel):
    email: EmailStr
    role: str = "client_user"
    tenant_id: int | None = None

class AcceptInviteIn(BaseModel):
    token: str
    password: str

class ImpersonateIn(BaseModel):
    user_id: int | None = None
    tenant_id: int | None = None  # impersonate a client_admin of this tenant

class ScenarioIn(BaseModel):
    name: str
    mode: str = "hybrid"
    system_prompt: str = "Ты вежливый AI-оператор. Отвечай кратко и полезно."
    script_json: dict = Field(default_factory=dict)
    knowledge_base: str = ""
    tools_json: dict = Field(default_factory=dict)

class DevScenarioIn(ScenarioIn):
    tenant_id: int

class ScenarioVersionPublishIn(BaseModel):
    changelog: str = ""

class ScenarioVersionRollbackIn(BaseModel):
    changelog: str = ""

class SipIn(BaseModel):
    name: str
    host: str
    username: str
    password_secret: str
    from_number: str
    provider: str = "mock"          # asterisk_ari, twilio, mock
    port: int = 5060
    transport: str = "udp"
    # `register` shadows a BaseModel attribute -> alias keeps the wire/db name "register".
    register_trunk: bool = Field(True, alias="register")
    settings_json: dict = Field(default_factory=dict)

    model_config = ConfigDict(populate_by_name=True)

class PhoneNumberIn(BaseModel):
    number: str
    label: str = ""
    capability: str = "both"        # inbound, outbound, both
    trunk_id: int | None = None
    inbound_scenario_id: int | None = None

class CallRouteIn(BaseModel):
    direction: str = "inbound"
    pattern: str = "*"
    scenario_id: int
    number_id: int | None = None
    trunk_id: int | None = None
    priority: int = 100

class InboundCallIn(BaseModel):
    """Carrier inbound webhook: a call arrived on one of our DIDs."""
    to_number: str                  # the DID that was called
    from_number: str = ""           # caller
    provider_call_id: str = ""
    trunk_token: str = ""           # shared secret to authenticate the carrier

class CallEventIn(BaseModel):
    """Carrier status/recording callback."""
    provider_call_id: str
    event: str                      # provider-native event/status name
    duration_seconds: int | None = None
    recording_url: str | None = None
    payload: dict = Field(default_factory=dict)
    trunk_token: str = ""

class CrmIn(BaseModel):
    provider: str = "custom_webhook"
    base_url: str = ""
    token_secret: str = ""
    mapping_json: dict = Field(default_factory=dict)

class CallCreate(BaseModel):
    phone: str
    scenario_id: int
    sip_trunk_id: int | None = None

class KnowledgeDocIn(BaseModel):
    title: str = ""
    filename: str = "document.md"
    content: str
    scenario_id: int | None = None

class KnowledgeSearchIn(BaseModel):
    query: str
    scenario_id: int | None = None
    top_k: int = 3

class SupportThreadIn(BaseModel):
    subject: str
    message: str
    priority: str = "normal"        # low, normal, high, urgent

class SupportMessageIn(BaseModel):
    body: str

class SupportThreadUpdate(BaseModel):
    status: str | None = None       # open, pending, resolved, closed
    priority: str | None = None
    assignee_id: int | None = None

class QuickReplyIn(BaseModel):
    title: str
    body: str
    tenant_id: int | None = None    # NULL = global (platform admin only)

class TemplateInstantiateIn(BaseModel):
    name: str | None = None         # override scenario name; defaults to template title

class SubscribeIn(BaseModel):
    plan: str                       # trial, starter, pro, enterprise
    tenant_id: int | None = None    # platform admin may target another tenant

class TopupIn(BaseModel):
    package: str                    # pack_500, pack_2000, pack_10000
    tenant_id: int | None = None

class DslCompileIn(BaseModel):
    dsl: str

class ScriptIn(BaseModel):
    script_json: dict

class DryRunIn(BaseModel):
    mode: str = "hybrid"
    messages: list[str]
    system_prompt: str = ""
    dsl: str | None = None          # provide either dsl ...
    script_json: dict | None = None # ... or a raw script

class ScenarioFromDslIn(BaseModel):
    name: str
    dsl: str
    mode: str = "hybrid"
    system_prompt: str = "Ты вежливый AI-оператор. Отвечай кратко и полезно."
    knowledge_base: str = ""
    tenant_id: int | None = None    # platform admin target
