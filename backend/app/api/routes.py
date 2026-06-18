from collections import Counter, defaultdict
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File, WebSocket, WebSocketDisconnect
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.models.db import get_db
from app.models.entities import (
    Tenant, User, Scenario, ScenarioVersion, SipTrunk, CrmConnection, Call, KnowledgeDocument,
    PhoneNumber, CallRoute, CallEvent, SupportThread, SupportMessage, QuickReply,
    Subscription, BillingTransaction, BillingNotification, AuditLog,
)
from app.core.security import (
    PLATFORM_ADMIN,
    CLIENT_ADMIN,
    CLIENT_USER,
    hash_password,
    verify_password,
    create_token,
    current_user,
    require_platform_admin,
    require_client_admin,
    is_platform_admin,
    generate_password,
    generate_token,
)
from app.core.plans import PLANS, plan_info, usage_with_limits
from app.api.schemas import (
    TenantCreate, UserCreate, ScenarioIn, DevScenarioIn, SipIn, CrmIn, CallCreate,
    KnowledgeDocIn, KnowledgeSearchIn,
    TenantUpdate, UserUpdate, ResetPasswordIn, InviteIn, AcceptInviteIn, ImpersonateIn,
    PhoneNumberIn, CallRouteIn, InboundCallIn, CallEventIn,
    SupportThreadIn, SupportMessageIn, SupportThreadUpdate, QuickReplyIn,
    ScenarioVersionPublishIn, ScenarioVersionRollbackIn,
    TemplateInstantiateIn, SubscribeIn, TopupIn,
    DslCompileIn, ScriptIn, DryRunIn, ScenarioFromDslIn,
)
from app.core.plans import MINUTE_PACKAGES
from app.services import templates as scenario_templates
from app.services import billing
from app.services import scenario_dsl
from app.services.ai_engine import AgentContext, VoiceAgentEngine
from app.services.executors import ActionExecutor, ExecutionContext
from app.services.knowledge_base import KnowledgeBase, save_document, delete_document
from app.services.audit import write_audit_log
from app.services.jobs import job_queue
from app.services.monitoring import ACTIVE_TENANTS, SCENARIO_PUBLISH_TOTAL, monitoring_overview
from app.services.storage import storage_service
from app.services.voice_runtime import VoiceRuntime
from app.telephony.sip import TelephonyGateway, SipConfig, normalize_event, is_terminal
from app.core.config import settings


def _sip_config(trunk: SipTrunk) -> SipConfig:
    cfg = SipConfig(
        host=trunk.host, username=trunk.username, password=trunk.password_secret,
        from_number=trunk.from_number, provider=trunk.provider or "mock",
        port=trunk.port or 5060, transport=trunk.transport or "udp",
        settings=trunk.settings_json or {},
    )
    cfg.name = trunk.name  # type: ignore[attr-defined]
    return cfg


def _log_call_event(db: Session, call: Call, event_type: str, payload: dict | None = None) -> CallEvent:
    ev = CallEvent(call_id=call.id, tenant_id=call.tenant_id, type=event_type, payload_json=payload or {})
    db.add(ev); db.commit(); db.refresh(ev)
    return ev


def build_engine(db: Session, scenario: Scenario, phone: str = "") -> VoiceAgentEngine:
    """Assemble a VoiceAgentEngine with live KB + CRM executor for a scenario."""
    kb = KnowledgeBase(db, scenario.tenant_id, scenario.id)
    crm = (
        db.query(CrmConnection)
        .filter(CrmConnection.tenant_id == scenario.tenant_id, CrmConnection.is_active == True)  # noqa: E712
        .first()
    )
    exec_ctx = ExecutionContext(
        tenant_id=scenario.tenant_id,
        knowledge_base=kb,
        crm_provider=crm.provider if crm else "",
        crm_base_url=crm.base_url if crm else "",
        crm_token=crm.token_secret if crm else "",
        crm_mapping=(crm.mapping_json or {}) if crm else {},
        system_prompt=scenario.system_prompt,
        call_meta={"scenario": scenario.name, "phone": phone},
    )
    ctx = AgentContext(
        tenant_id=scenario.tenant_id,
        scenario_name=scenario.name,
        mode=scenario.mode,
        system_prompt=scenario.system_prompt,
        knowledge_base=scenario.knowledge_base,
        script_json=scenario.script_json,
        executor=ActionExecutor(exec_ctx),
        kb=kb,
        runtime_context={"phone": phone},
    )
    return VoiceAgentEngine(ctx)


def _scenario_snapshot(scenario: Scenario) -> dict:
    return {
        "name": scenario.name,
        "mode": scenario.mode,
        "system_prompt": scenario.system_prompt,
        "script_json": scenario.script_json,
        "knowledge_base": scenario.knowledge_base,
        "tools_json": scenario.tools_json,
    }


def _latest_version_number(db: Session, scenario_id: int) -> int:
    latest = (
        db.query(ScenarioVersion)
        .filter(ScenarioVersion.scenario_id == scenario_id)
        .order_by(ScenarioVersion.version_number.desc())
        .first()
    )
    return latest.version_number if latest else 0


def _draft_version(db: Session, scenario_id: int) -> ScenarioVersion | None:
    return (
        db.query(ScenarioVersion)
        .filter(ScenarioVersion.scenario_id == scenario_id, ScenarioVersion.status == "draft")
        .order_by(ScenarioVersion.version_number.desc())
        .first()
    )


def _upsert_draft_version(db: Session, scenario: Scenario, changelog: str = "", created_by: int | None = None) -> ScenarioVersion:
    snapshot = _scenario_snapshot(scenario)
    draft = _draft_version(db, scenario.id)
    if draft:
        for field, value in snapshot.items():
            setattr(draft, field, value)
        if changelog:
            draft.changelog = changelog
    else:
        draft = ScenarioVersion(
            scenario_id=scenario.id,
            tenant_id=scenario.tenant_id,
            version_number=_latest_version_number(db, scenario.id) + 1,
            status="draft",
            changelog=changelog,
            created_by=created_by,
            **snapshot,
        )
        db.add(draft)
    db.commit(); db.refresh(draft)
    return draft

router = APIRouter(prefix="/api")


BOOKED_LEAD_STATUSES = {"booked", "confirmed", "completed"}
CANCELED_LEAD_STATUSES = {"canceled", "cancelled"}
FAILED_CALL_STATUSES = {"failed", "error", "dropped", "no_answer"}


def _extract_service_name(call: Call, scenario: Scenario | None = None) -> str:
    text = " ".join(filter(None, [call.summary, call.transcript])).lower()
    service_keywords = [
        "массаж", "маникюр", "педикюр", "стриж", "окраш", "космет", "чистк",
        "botox", "laser", "лазер", "бров", "ресниц", "стомат", "консультац",
    ]
    for keyword in service_keywords:
        if keyword in text:
            return keyword
    return scenario.name if scenario else "Не определено"


def _call_error(call: Call) -> str:
    summary = (call.summary or "").strip()
    if "crm push failed" in summary.lower():
        return summary
    if call.status in FAILED_CALL_STATUSES:
        return f"Call status: {call.status}"
    return ""


def _call_outcome(call: Call) -> str:
    if call.lead_status in BOOKED_LEAD_STATUSES:
        return "Запись создана"
    if call.lead_status in CANCELED_LEAD_STATUSES:
        return "Запись отменена"
    if call.status in FAILED_CALL_STATUSES:
        return "Неуспешный звонок"
    if call.status == "completed":
        return "Звонок завершён"
    return "В работе"


def _crm_actions(call: Call) -> list[str]:
    actions: list[str] = []
    summary = (call.summary or "").lower()
    if "crm push failed" in summary:
        actions.append("Ошибка отправки результата в CRM")
    if call.lead_status in BOOKED_LEAD_STATUSES:
        actions.append("Создана запись в CRM")
    if call.lead_status == "new":
        actions.append("Создан или обновлён лид")
    if not actions:
        actions.append("CRM action not detected")
    return actions


def _serialize_call_detail(call: Call, scenario: Scenario | None = None) -> dict:
    transcript = call.transcript or ""
    return {
        "id": call.id,
        "phone": call.phone,
        "direction": call.direction,
        "status": call.status,
        "lead_status": call.lead_status,
        "created_at": call.created_at,
        "scenario_id": call.scenario_id,
        "scenario_name": scenario.name if scenario else "",
        "transcript": transcript,
        "transcript_lines": [line for line in transcript.splitlines() if line.strip()],
        "summary": call.summary or "",
        "outcome": _call_outcome(call),
        "service_name": _extract_service_name(call, scenario),
        "appointment": {
            "status": "confirmed" if call.lead_status in BOOKED_LEAD_STATUSES else "not_confirmed",
            "slot": "",
            "recording_url": "",
        },
        "error": _call_error(call),
        "crm_actions": _crm_actions(call),
    }

@router.post("/auth/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == form.username).first()
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is disabled")
    return {
        "access_token": create_token(user), "token_type": "bearer", "role": user.role,
        "tenant_id": user.tenant_id, "must_change_password": user.must_change_password,
    }

@router.post("/auth/accept-invite")
def accept_invite(data: AcceptInviteIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.invite_token == data.token).first()
    if not user:
        raise HTTPException(404, "Invalid or expired invite")
    if len(data.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    user.password_hash = hash_password(data.password)
    user.invite_token = None
    user.is_active = True
    user.status = "active"
    user.must_change_password = False
    db.commit(); db.refresh(user)
    return {
        "access_token": create_token(user), "token_type": "bearer", "role": user.role,
        "tenant_id": user.tenant_id,
    }

@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "role": user.role, "tenant_id": user.tenant_id}

@router.post("/dev/tenants")
def create_tenant(data: TenantCreate, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_platform_admin)):
    t = Tenant(name=data.name)
    db.add(t); db.commit(); db.refresh(t)
    write_audit_log(
        db,
        "tenant.created",
        user=admin,
        scope="platform",
        entity_type="tenant",
        entity_id=str(t.id),
        payload={"name": t.name},
        ip_address=request.client.host if request.client else "",
    )
    return t

@router.post("/dev/users")
def create_user(data: UserCreate, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    u = User(email=data.email, password_hash=hash_password(data.password), role=data.role, tenant_id=data.tenant_id)
    db.add(u); db.commit(); db.refresh(u)
    return {"id": u.id, "email": u.email, "role": u.role, "tenant_id": u.tenant_id}

@router.get("/dev/tenants")
def tenants(db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    return db.query(Tenant).all()

@router.get("/dev/scenarios")
def dev_scenarios(
    tenant_id: int = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    return db.query(Scenario).filter(Scenario.tenant_id == tenant_id).order_by(Scenario.id.desc()).all()

@router.post("/dev/scenarios")
def create_dev_scenario(data: DevScenarioIn, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_platform_admin)):
    tenant = db.get(Tenant, data.tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    payload = data.model_dump()
    tenant_id = payload.pop("tenant_id")
    scenario = Scenario(tenant_id=tenant_id, **payload)
    db.add(scenario); db.commit(); db.refresh(scenario)
    _upsert_draft_version(db, scenario, changelog="Initial draft")
    write_audit_log(
        db,
        "scenario.created",
        user=admin,
        tenant_id=scenario.tenant_id,
        scope="tenant",
        entity_type="scenario",
        entity_id=str(scenario.id),
        payload={"name": scenario.name, "mode": scenario.mode},
        ip_address=request.client.host if request.client else "",
    )
    return scenario

@router.put("/dev/scenarios/{scenario_id}")
def update_dev_scenario(scenario_id: int, data: DevScenarioIn, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_platform_admin)):
    scenario = db.get(Scenario, scenario_id)
    if not scenario:
        raise HTTPException(404, "Scenario not found")
    tenant = db.get(Tenant, data.tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    payload = data.model_dump()
    scenario.tenant_id = payload.pop("tenant_id")
    for field, value in payload.items():
        setattr(scenario, field, value)
    db.commit(); db.refresh(scenario)
    _upsert_draft_version(db, scenario, changelog="Draft updated")
    write_audit_log(
        db,
        "scenario.updated",
        user=admin,
        tenant_id=scenario.tenant_id,
        scope="tenant",
        entity_type="scenario",
        entity_id=str(scenario.id),
        payload={"name": scenario.name, "mode": scenario.mode},
        ip_address=request.client.host if request.client else "",
    )
    return scenario

def tenant_id_for(user: User) -> int:
    if is_platform_admin(user):
        raise HTTPException(400, "Platform admin must use tenant-specific dev endpoints or impersonation flow")
    if user.tenant_id is None:
        raise HTTPException(400, "User has no tenant")
    return user.tenant_id

def tenant_filter(query, model, user: User):
    if is_platform_admin(user):
        return query
    return query.filter(model.tenant_id == tenant_id_for(user))

@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(current_user)):
    total_query = db.query(func.count(Call.id))
    done_query = db.query(func.count(Call.id)).filter(Call.status == "completed")
    scenarios_query = db.query(func.count(Scenario.id))
    if not is_platform_admin(user):
        tid = tenant_id_for(user)
        total_query = total_query.filter(Call.tenant_id == tid)
        done_query = done_query.filter(Call.tenant_id == tid)
        scenarios_query = scenarios_query.filter(Scenario.tenant_id == tid)
    total = total_query.scalar()
    done = done_query.scalar()
    scenarios = scenarios_query.scalar()
    ACTIVE_TENANTS.set(db.query(func.count(Tenant.id)).filter(Tenant.is_active == True).scalar() or 0)  # noqa: E712
    return {"calls_total": total, "calls_completed": done, "scenarios": scenarios}

@router.post("/scenarios")
def upsert_scenario(data: ScenarioIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    s = Scenario(tenant_id=tenant_id_for(user), **data.model_dump())
    db.add(s); db.commit(); db.refresh(s)
    _upsert_draft_version(db, s, changelog="Client draft updated", created_by=user.id)
    write_audit_log(
        db,
        "scenario.client_created",
        user=user,
        tenant_id=s.tenant_id,
        scope="tenant",
        entity_type="scenario",
        entity_id=str(s.id),
        payload={"name": s.name, "mode": s.mode},
        ip_address=request.client.host if request.client else "",
    )
    return s

@router.get("/scenarios")
def list_scenarios(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(Scenario), Scenario, user).all()


@router.get("/scenarios/{scenario_id}/versions")
def scenario_versions(scenario_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    scenario = db.get(Scenario, scenario_id)
    if not scenario or (not is_platform_admin(user) and scenario.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Scenario not found")
    versions = (
        db.query(ScenarioVersion)
        .filter(ScenarioVersion.scenario_id == scenario_id)
        .order_by(ScenarioVersion.version_number.desc())
        .all()
    )
    return [
        {
            "id": version.id,
            "version_number": version.version_number,
            "status": version.status,
            "changelog": version.changelog,
            "created_at": version.created_at,
        }
        for version in versions
    ]


@router.post("/scenarios/{scenario_id}/versions/publish")
def publish_scenario_version(
    scenario_id: int,
    data: ScenarioVersionPublishIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_client_admin),
):
    scenario = db.get(Scenario, scenario_id)
    if not scenario or (not is_platform_admin(user) and scenario.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Scenario not found")
    old_published = (
        db.query(ScenarioVersion)
        .filter(ScenarioVersion.scenario_id == scenario_id, ScenarioVersion.status == "published")
        .all()
    )
    for version in old_published:
        version.status = "archived"
    version = ScenarioVersion(
        scenario_id=scenario.id,
        tenant_id=scenario.tenant_id,
        version_number=_latest_version_number(db, scenario.id) + 1,
        status="published",
        changelog=data.changelog or "Published",
        created_by=user.id,
        **_scenario_snapshot(scenario),
    )
    db.add(version); db.commit(); db.refresh(version)
    _upsert_draft_version(db, scenario, changelog="Draft synchronized after publish", created_by=user.id)
    SCENARIO_PUBLISH_TOTAL.labels(tenant_id=str(scenario.tenant_id)).inc()
    write_audit_log(
        db,
        "scenario.version_published",
        user=user,
        tenant_id=scenario.tenant_id,
        scope="tenant",
        entity_type="scenario_version",
        entity_id=str(version.id),
        payload={"scenario_id": scenario.id, "version_number": version.version_number, "changelog": data.changelog},
    )
    return {"ok": True, "version_id": version.id, "version_number": version.version_number}


@router.post("/scenarios/versions/{version_id}/archive")
def archive_scenario_version(version_id: int, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    version = db.get(ScenarioVersion, version_id)
    if not version or (not is_platform_admin(user) and version.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Version not found")
    version.status = "archived"
    db.commit(); db.refresh(version)
    return {"ok": True}


@router.post("/scenarios/versions/{version_id}/rollback")
def rollback_scenario_version(
    version_id: int,
    data: ScenarioVersionRollbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_client_admin),
):
    version = db.get(ScenarioVersion, version_id)
    if not version or (not is_platform_admin(user) and version.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Version not found")
    scenario = db.get(Scenario, version.scenario_id)
    if not scenario:
        raise HTTPException(404, "Scenario not found")
    scenario.name = version.name
    scenario.mode = version.mode
    scenario.system_prompt = version.system_prompt
    scenario.script_json = version.script_json
    scenario.knowledge_base = version.knowledge_base
    scenario.tools_json = version.tools_json
    db.commit(); db.refresh(scenario)
    draft = _upsert_draft_version(
        db,
        scenario,
        changelog=data.changelog or f"Rollback to v{version.version_number}",
        created_by=user.id,
    )
    return {"ok": True, "draft_version_id": draft.id}

@router.post("/sip-trunks")
def add_sip(data: SipIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    sip = SipTrunk(tenant_id=tenant_id_for(user), **data.model_dump(by_alias=True))
    db.add(sip); db.commit(); db.refresh(sip)
    return sip

@router.get("/sip-trunks")
def sip_list(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(SipTrunk), SipTrunk, user).all()

@router.delete("/sip-trunks/{trunk_id}")
def delete_sip(trunk_id: int, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    trunk = db.get(SipTrunk, trunk_id)
    if not trunk or trunk.tenant_id != tenant_id_for(user):
        raise HTTPException(404, "Trunk not found")
    db.delete(trunk); db.commit()
    return {"ok": True}

# ---- Phone numbers ----
@router.post("/phone-numbers")
def add_number(data: PhoneNumberIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tid = tenant_id_for(user)
    if data.trunk_id and (not (t := db.get(SipTrunk, data.trunk_id)) or t.tenant_id != tid):
        raise HTTPException(404, "Trunk not found")
    if data.inbound_scenario_id and (not (s := db.get(Scenario, data.inbound_scenario_id)) or s.tenant_id != tid):
        raise HTTPException(404, "Scenario not found")
    num = PhoneNumber(tenant_id=tid, **data.model_dump())
    db.add(num); db.commit(); db.refresh(num)
    return num

@router.get("/phone-numbers")
def list_numbers(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(PhoneNumber), PhoneNumber, user).all()

@router.delete("/phone-numbers/{number_id}")
def delete_number(number_id: int, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    num = db.get(PhoneNumber, number_id)
    if not num or num.tenant_id != tenant_id_for(user):
        raise HTTPException(404, "Number not found")
    db.delete(num); db.commit()
    return {"ok": True}

# ---- Call routes ----
@router.post("/call-routes")
def add_route(data: CallRouteIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tid = tenant_id_for(user)
    sc = db.get(Scenario, data.scenario_id)
    if not sc or sc.tenant_id != tid:
        raise HTTPException(404, "Scenario not found")
    route = CallRoute(tenant_id=tid, **data.model_dump())
    db.add(route); db.commit(); db.refresh(route)
    return route

@router.get("/call-routes")
def list_routes(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(CallRoute), CallRoute, user).order_by(CallRoute.priority).all()

@router.delete("/call-routes/{route_id}")
def delete_route(route_id: int, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    route = db.get(CallRoute, route_id)
    if not route or route.tenant_id != tenant_id_for(user):
        raise HTTPException(404, "Route not found")
    db.delete(route); db.commit()
    return {"ok": True}

@router.post("/crm")
def add_crm(data: CrmIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    crm = CrmConnection(tenant_id=tenant_id_for(user), **data.model_dump())
    db.add(crm); db.commit(); db.refresh(crm)
    return crm

@router.get("/crm")
def crm_list(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(CrmConnection), CrmConnection, user).all()

@router.get("/ops/runtime")
def ops_runtime(db: Session = Depends(get_db), user: User = Depends(current_user)):
    tenant_scope = None if is_platform_admin(user) else tenant_id_for(user)
    audit_query = db.query(AuditLog)
    if tenant_scope is not None:
        audit_query = audit_query.filter(AuditLog.tenant_id == tenant_scope)
    latest_audit = audit_query.order_by(AuditLog.id.desc()).limit(8).all()
    sample_job = job_queue.enqueue("warmup", {"scope": "ops"})
    return {
        "environment": settings.environment,
        "database": {
            "url": settings.database_url,
            "driver": db.bind.dialect.name if db.bind else "unknown",
            "migrations": "alembic",
        },
        "jobs": {
            "backend": settings.jobs_backend,
            "redis_url": settings.redis_url,
            "sample_job": sample_job.__dict__,
        },
        "storage": {
            "backend": storage_service.backend,
            "bucket": storage_service.bucket,
            "endpoint_url": settings.storage_endpoint_url,
        },
        "monitoring": monitoring_overview(),
        "secrets": {
            "provider": settings.secrets_provider,
            "namespace": settings.secret_namespace,
        },
        "audit": [
            {
                "id": item.id,
                "action": item.action,
                "status": item.status,
                "scope": item.scope,
                "entity_type": item.entity_type,
                "entity_id": item.entity_id,
                "created_at": item.created_at,
            }
            for item in latest_audit
        ],
    }

@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    query = db.query(AuditLog).order_by(AuditLog.id.desc())
    if not is_platform_admin(user):
        query = query.filter(AuditLog.tenant_id == tenant_id_for(user))
    items = query.limit(limit).all()
    return [
        {
            "id": item.id,
            "tenant_id": item.tenant_id,
            "user_id": item.user_id,
            "scope": item.scope,
            "action": item.action,
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "status": item.status,
            "ip_address": item.ip_address,
            "payload_json": item.payload_json,
            "created_at": item.created_at,
        }
        for item in items
    ]

# ===================== Platform admin super panel =====================

ASSIGNABLE_ROLES = {PLATFORM_ADMIN, CLIENT_ADMIN, CLIENT_USER}

def _tenant_usage(db: Session, tenant_id: int) -> dict:
    return {
        "calls_per_month": db.query(func.count(Call.id)).filter(Call.tenant_id == tenant_id).scalar(),
        "scenarios": db.query(func.count(Scenario.id)).filter(Scenario.tenant_id == tenant_id).scalar(),
        "users": db.query(func.count(User.id)).filter(User.tenant_id == tenant_id).scalar(),
        "kb_docs": db.query(func.count(KnowledgeDocument.id)).filter(KnowledgeDocument.tenant_id == tenant_id).scalar(),
    }

def _tenant_integrations(db: Session, tenant_id: int) -> dict:
    sip = db.query(SipTrunk).filter(SipTrunk.tenant_id == tenant_id).all()
    crms = db.query(CrmConnection).filter(CrmConnection.tenant_id == tenant_id).all()
    return {
        "sip_trunks": [{"id": s.id, "name": s.name, "host": s.host, "is_active": s.is_active} for s in sip],
        "crm": [{"id": c.id, "provider": c.provider, "base_url": c.base_url, "is_active": c.is_active} for c in crms],
        "sip_count": len(sip),
        "crm_count": len(crms),
    }

def _client_summary(db: Session, tenant: Tenant) -> dict:
    usage = _tenant_usage(db, tenant.id)
    admins = db.query(User).filter(User.tenant_id == tenant.id, User.role == CLIENT_ADMIN).all()
    return {
        "id": tenant.id,
        "name": tenant.name,
        "status": tenant.status,
        "is_active": tenant.is_active,
        "plan": tenant.plan,
        "plan_info": plan_info(tenant.plan),
        "usage": usage_with_limits(tenant.plan, usage),
        "integrations": _tenant_integrations(db, tenant.id),
        "admins": [{"id": u.id, "email": u.email, "is_active": u.is_active} for u in admins],
        "created_at": str(tenant.created_at) if tenant.created_at else None,
    }

@router.get("/dev/plans")
def list_plans(_: User = Depends(require_platform_admin)):
    return PLANS

@router.get("/dev/clients")
def list_clients(db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    tenants = db.query(Tenant).order_by(Tenant.id.desc()).all()
    return [_client_summary(db, t) for t in tenants]

@router.get("/dev/clients/{tenant_id}")
def client_detail(tenant_id: int, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    summary = _client_summary(db, tenant)
    users = db.query(User).filter(User.tenant_id == tenant_id).order_by(User.id).all()
    summary["users_list"] = [
        {"id": u.id, "email": u.email, "role": u.role, "is_active": u.is_active, "status": u.status}
        for u in users
    ]
    return summary

@router.patch("/dev/tenants/{tenant_id}")
def update_tenant(tenant_id: int, data: TenantUpdate, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    if data.plan is not None and data.plan not in PLANS:
        raise HTTPException(400, f"Unknown plan '{data.plan}'")
    if data.status is not None and data.status not in {"active", "trial", "suspended"}:
        raise HTTPException(400, f"Unknown status '{data.status}'")
    for field in ("name", "status", "plan", "is_active"):
        value = getattr(data, field)
        if value is not None:
            setattr(tenant, field, value)
    # Keep is_active and status coherent for convenience.
    if data.status == "suspended":
        tenant.is_active = False
    elif data.status in {"active", "trial"} and data.is_active is None:
        tenant.is_active = True
    db.commit(); db.refresh(tenant)
    return _client_summary(db, tenant)

@router.get("/dev/users")
def list_users(
    tenant_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    q = db.query(User)
    if tenant_id is not None:
        q = q.filter(User.tenant_id == tenant_id)
    users = q.order_by(User.id).all()
    return [
        {"id": u.id, "email": u.email, "role": u.role, "tenant_id": u.tenant_id,
         "is_active": u.is_active, "status": u.status}
        for u in users
    ]

@router.patch("/dev/users/{user_id}")
def admin_update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if data.role is not None:
        if data.role not in ASSIGNABLE_ROLES:
            raise HTTPException(400, f"Unknown role '{data.role}'")
        user.role = data.role
    if data.tenant_id is not None:
        user.tenant_id = data.tenant_id
    if data.is_active is not None:
        user.is_active = data.is_active
        user.status = "active" if data.is_active else "disabled"
    db.commit(); db.refresh(user)
    return {"id": user.id, "email": user.email, "role": user.role, "tenant_id": user.tenant_id,
            "is_active": user.is_active, "status": user.status}

@router.post("/dev/users/{user_id}/disable")
def admin_disable_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_platform_admin)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == admin.id:
        raise HTTPException(400, "Cannot disable yourself")
    user.is_active = False; user.status = "disabled"
    db.commit()
    return {"ok": True, "id": user.id, "is_active": user.is_active}

@router.post("/dev/users/{user_id}/enable")
def admin_enable_user(user_id: int, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    user.is_active = True; user.status = "active"
    db.commit()
    return {"ok": True, "id": user.id, "is_active": user.is_active}

@router.post("/dev/users/{user_id}/reset-password")
def admin_reset_password(user_id: int, data: ResetPasswordIn, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    new_password = data.password or generate_password()
    user.password_hash = hash_password(new_password)
    user.must_change_password = data.password is None
    user.invite_token = None
    if user.status == "invited":
        user.status = "active"
    db.commit()
    return {"id": user.id, "email": user.email, "password": new_password,
            "must_change_password": user.must_change_password}

@router.post("/dev/invite")
def admin_invite(data: InviteIn, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    if data.role not in ASSIGNABLE_ROLES:
        raise HTTPException(400, f"Unknown role '{data.role}'")
    if data.role != PLATFORM_ADMIN and data.tenant_id is None:
        raise HTTPException(400, "tenant_id required for client roles")
    if data.tenant_id is not None and not db.get(Tenant, data.tenant_id):
        raise HTTPException(404, "Tenant not found")
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(409, "User with this email already exists")
    token = generate_token()
    user = User(email=data.email, password_hash="", role=data.role, tenant_id=data.tenant_id,
                is_active=False, status="invited", invite_token=token, must_change_password=True)
    db.add(user); db.commit(); db.refresh(user)
    return {"id": user.id, "email": user.email, "role": user.role, "tenant_id": user.tenant_id,
            "invite_token": token, "invite_link": f"/accept-invite?token={token}"}

@router.post("/dev/impersonate")
def impersonate(data: ImpersonateIn, db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    target: User | None = None
    if data.user_id is not None:
        target = db.get(User, data.user_id)
    elif data.tenant_id is not None:
        target = (
            db.query(User)
            .filter(User.tenant_id == data.tenant_id, User.role == CLIENT_ADMIN, User.is_active == True)  # noqa: E712
            .first()
        )
    if not target:
        raise HTTPException(404, "Impersonation target not found")
    if is_platform_admin(target):
        raise HTTPException(400, "Cannot impersonate another platform admin")
    return {
        "access_token": create_token(target), "token_type": "bearer",
        "impersonated_user": {"id": target.id, "email": target.email, "role": target.role,
                              "tenant_id": target.tenant_id},
    }

# ===================== Client-admin user management =====================

@router.get("/users")
def client_list_users(db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tid = tenant_id_for(user)
    users = db.query(User).filter(User.tenant_id == tid).order_by(User.id).all()
    return [
        {"id": u.id, "email": u.email, "role": u.role, "is_active": u.is_active, "status": u.status}
        for u in users
    ]

def _own_tenant_member(db: Session, user: User, target_id: int) -> User:
    tid = tenant_id_for(user)
    target = db.get(User, target_id)
    if not target or target.tenant_id != tid:
        raise HTTPException(404, "User not found")
    return target

@router.post("/users/invite")
def client_invite(data: InviteIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tid = tenant_id_for(user)
    role = data.role if data.role in {CLIENT_ADMIN, CLIENT_USER} else CLIENT_USER
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(409, "User with this email already exists")
    token = generate_token()
    member = User(email=data.email, password_hash="", role=role, tenant_id=tid,
                  is_active=False, status="invited", invite_token=token, must_change_password=True)
    db.add(member); db.commit(); db.refresh(member)
    return {"id": member.id, "email": member.email, "role": member.role,
            "invite_token": token, "invite_link": f"/accept-invite?token={token}"}

@router.patch("/users/{user_id}")
def client_update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    target = _own_tenant_member(db, user, user_id)
    if data.role is not None:
        if data.role not in {CLIENT_ADMIN, CLIENT_USER}:
            raise HTTPException(400, "Client admin can only assign client roles")
        target.role = data.role
    if data.is_active is not None:
        if target.id == user.id and not data.is_active:
            raise HTTPException(400, "Cannot disable yourself")
        target.is_active = data.is_active
        target.status = "active" if data.is_active else "disabled"
    db.commit(); db.refresh(target)
    return {"id": target.id, "email": target.email, "role": target.role,
            "is_active": target.is_active, "status": target.status}

@router.post("/users/{user_id}/reset-password")
def client_reset_password(user_id: int, data: ResetPasswordIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    target = _own_tenant_member(db, user, user_id)
    new_password = data.password or generate_password()
    target.password_hash = hash_password(new_password)
    target.must_change_password = data.password is None
    target.invite_token = None
    if target.status == "invited":
        target.status = "active"
    db.commit()
    return {"id": target.id, "email": target.email, "password": new_password,
            "must_change_password": target.must_change_password}

def _kb_scope(scenario_id: int | None, db: Session, tid: int) -> None:
    if scenario_id is not None:
        sc = db.get(Scenario, scenario_id)
        if not sc or sc.tenant_id != tid:
            raise HTTPException(404, "Scenario not found")

@router.get("/knowledge")
def list_knowledge(db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = tenant_filter(db.query(KnowledgeDocument), KnowledgeDocument, user)
    docs = q.order_by(KnowledgeDocument.id.desc()).all()
    return [
        {"id": d.id, "title": d.title, "filename": d.filename, "scenario_id": d.scenario_id,
         "char_count": d.char_count, "is_active": d.is_active}
        for d in docs
    ]

@router.post("/knowledge")
def add_knowledge(data: KnowledgeDocIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tid = tenant_id_for(user)
    _kb_scope(data.scenario_id, db, tid)
    doc = save_document(db, tid, data.title, data.filename, data.content, data.scenario_id)
    return {"id": doc.id, "title": doc.title, "filename": doc.filename, "char_count": doc.char_count}

@router.post("/knowledge/upload")
async def upload_knowledge(
    file: UploadFile = File(...),
    scenario_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_client_admin),
):
    tid = tenant_id_for(user)
    _kb_scope(scenario_id, db, tid)
    if not (file.filename or "").lower().endswith((".md", ".markdown", ".txt")):
        raise HTTPException(400, "Only .md/.markdown/.txt files are supported")
    raw = await file.read()
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        content = raw.decode("utf-8", errors="ignore")
    doc = save_document(db, tid, file.filename, file.filename, content, scenario_id)
    return {"id": doc.id, "title": doc.title, "filename": doc.filename, "char_count": doc.char_count}

@router.post("/knowledge/search")
def search_knowledge(data: KnowledgeSearchIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tid = tenant_id_for(user)
    kb = KnowledgeBase(db, tid, data.scenario_id)
    hits = kb.search(data.query, top_k=data.top_k)
    return {"hits": [{"score": round(h.score, 4), "source": h.source, "text": h.text} for h in hits]}

@router.delete("/knowledge/{doc_id}")
def remove_knowledge(doc_id: int, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    doc = db.get(KnowledgeDocument, doc_id)
    if not doc or (not is_platform_admin(user) and doc.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Document not found")
    delete_document(db, doc)
    return {"ok": True}

@router.post("/calls/outbound")
async def outbound(data: CallCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tid = tenant_id_for(user)
    scenario = db.get(Scenario, data.scenario_id)
    if not scenario or scenario.tenant_id != tid: raise HTTPException(404, "Scenario not found")
    sip = db.get(SipTrunk, data.sip_trunk_id) if data.sip_trunk_id else None
    if sip and sip.tenant_id != tid:
        raise HTTPException(404, "Trunk not found")
    call = Call(tenant_id=tid, scenario_id=scenario.id, phone=data.phone,
                direction="outbound", status="created", trunk_id=sip.id if sip else None)
    db.add(call); db.commit(); db.refresh(call)
    _log_call_event(db, call, "initiated", {"phone": data.phone, "scenario_id": scenario.id})
    if sip:
        result = await TelephonyGateway().originate(data.phone, _sip_config(sip), scenario.id, call.id)
        call.provider_call_id = result.get("provider_call_id", "")
        if result.get("ok"):
            call.status = result.get("status", "dialing")
            _log_call_event(db, call, "ringing", {"provider": result.get("provider")})
        else:
            call.status = "failed"
            call.summary = f"Originate failed: {result.get('error', 'unknown')}"
            _log_call_event(db, call, "failed", {"error": result.get("error")})
        db.commit(); db.refresh(call)
    # Push the new call into the connected CRM so the lead lands in the client's system.
    crm = db.query(CrmConnection).filter(
        CrmConnection.tenant_id == tid, CrmConnection.is_active == True  # noqa: E712
    ).first()
    if crm:
        from app.crm.adapters import get_crm_adapter
        adapter = get_crm_adapter(crm.provider, crm.base_url, crm.token_secret, crm.mapping_json or {})
        result = await adapter.push_call_result({
            "call_id": call.id, "phone": call.phone, "scenario": scenario.name,
            "status": call.status, "direction": call.direction,
        })
        if not result.get("ok"):
            call.summary = f"CRM push failed: {result.get('error') or result.get('status')}"
            db.commit(); db.refresh(call)
    return call

@router.get("/calls")
def calls(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return tenant_filter(db.query(Call), Call, user).order_by(Call.id.desc()).limit(100).all()


@router.get("/calls/{call_id}")
def call_detail(call_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    call = db.get(Call, call_id)
    if not call:
        raise HTTPException(404, "Call not found")
    if not is_platform_admin(user) and call.tenant_id != tenant_id_for(user):
        raise HTTPException(404, "Call not found")
    scenario = db.get(Scenario, call.scenario_id) if call.scenario_id else None
    return _serialize_call_detail(call, scenario)


def _guard_call(db: Session, call_id: int, user: User) -> Call:
    call = db.get(Call, call_id)
    if not call or (not is_platform_admin(user) and call.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Call not found")
    return call

@router.get("/calls/{call_id}/events")
def call_events(call_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    call = _guard_call(db, call_id, user)
    events = db.query(CallEvent).filter(CallEvent.call_id == call.id).order_by(CallEvent.id).all()
    return [{"id": e.id, "type": e.type, "payload": e.payload_json, "created_at": e.created_at} for e in events]

@router.get("/calls/{call_id}/recording")
def call_recording(call_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    call = _guard_call(db, call_id, user)
    if not call.recording_url:
        raise HTTPException(404, "No recording for this call")
    return {"call_id": call.id, "recording_url": call.recording_url, "duration_seconds": call.duration_seconds}

# ===================== Telephony carrier webhooks =====================
# Public endpoints the carrier (Asterisk/Twilio) calls. Authenticated by the
# trunk's shared secret (settings_json.trunk_token), not by a user JWT.

def _trunk_by_token(db: Session, token: str) -> SipTrunk | None:
    if not token:
        return None
    for trunk in db.query(SipTrunk).filter(SipTrunk.is_active == True).all():  # noqa: E712
        if (trunk.settings_json or {}).get("trunk_token") == token:
            return trunk
    return None

def _match_inbound_route(db: Session, tenant_id: int, to_number: str) -> tuple[CallRoute | None, PhoneNumber | None, int | None]:
    number = (
        db.query(PhoneNumber)
        .filter(PhoneNumber.tenant_id == tenant_id, PhoneNumber.number == to_number, PhoneNumber.is_active == True)  # noqa: E712
        .first()
    )
    routes = (
        db.query(CallRoute)
        .filter(CallRoute.tenant_id == tenant_id, CallRoute.direction == "inbound", CallRoute.is_active == True)  # noqa: E712
        .order_by(CallRoute.priority)
        .all()
    )
    for route in routes:
        if number and route.number_id == number.id:
            return route, number, route.scenario_id
    for route in routes:
        pat = route.pattern or "*"
        if pat == "*" or to_number.startswith(pat.rstrip("*")):
            return route, number, route.scenario_id
    # Fall back to the number's own inbound scenario binding.
    if number and number.inbound_scenario_id:
        return None, number, number.inbound_scenario_id
    return None, number, None

@router.post("/telephony/inbound")
async def telephony_inbound(data: InboundCallIn, db: Session = Depends(get_db)):
    trunk = _trunk_by_token(db, data.trunk_token)
    if not trunk:
        raise HTTPException(401, "Invalid trunk token")
    route, number, scenario_id = _match_inbound_route(db, trunk.tenant_id, data.to_number)
    if not scenario_id:
        raise HTTPException(404, "No inbound route for this number")
    call = Call(
        tenant_id=trunk.tenant_id, scenario_id=scenario_id, trunk_id=trunk.id,
        number_id=number.id if number else None, phone=data.from_number or data.to_number,
        direction="inbound", status="ringing", provider_call_id=data.provider_call_id,
    )
    db.add(call); db.commit(); db.refresh(call)
    _log_call_event(db, call, "initiated", {"to": data.to_number, "from": data.from_number})
    _log_call_event(db, call, "ringing", {"route_id": route.id if route else None})
    return {"ok": True, "call_id": call.id, "scenario_id": scenario_id}

@router.post("/telephony/events")
async def telephony_events(data: CallEventIn, db: Session = Depends(get_db)):
    trunk = _trunk_by_token(db, data.trunk_token)
    if not trunk:
        raise HTTPException(401, "Invalid trunk token")
    call = (
        db.query(Call)
        .filter(Call.provider_call_id == data.provider_call_id, Call.tenant_id == trunk.tenant_id)
        .first()
    )
    if not call:
        raise HTTPException(404, "Call not found for provider_call_id")
    event_type = normalize_event(data.event)
    _log_call_event(db, call, event_type, {"raw": data.event, **data.payload})
    if event_type == "answered":
        call.status = "in_progress"
    elif event_type == "hangup":
        call.status = "completed"
    elif event_type == "failed":
        call.status = "failed"
    if data.duration_seconds is not None:
        call.duration_seconds = data.duration_seconds
    if data.recording_url:
        call.recording_url = data.recording_url
        _log_call_event(db, call, "recording", {"url": data.recording_url})
    db.commit(); db.refresh(call)
    # On call end, meter the duration against the tenant's subscription.
    billed = None
    if event_type == "hangup" and call.duration_seconds:
        billed = billing.consume_minutes(db, call.tenant_id, call.duration_seconds)
        _log_call_event(db, call, "billed", billed)
    return {"ok": True, "call_id": call.id, "status": call.status, "event": event_type, "billed": billed}

# ===================== Support chat =====================

def _serialize_thread(db: Session, thread: SupportThread, with_messages: bool = False) -> dict:
    out = {
        "id": thread.id, "tenant_id": thread.tenant_id, "subject": thread.subject,
        "status": thread.status, "priority": thread.priority,
        "created_by": thread.created_by, "assignee_id": thread.assignee_id,
        "created_at": thread.created_at, "last_message_at": thread.last_message_at,
        "message_count": db.query(func.count(SupportMessage.id)).filter(SupportMessage.thread_id == thread.id).scalar(),
    }
    if with_messages:
        msgs = db.query(SupportMessage).filter(SupportMessage.thread_id == thread.id).order_by(SupportMessage.id).all()
        out["messages"] = [
            {"id": m.id, "sender_id": m.sender_id, "sender_role": m.sender_role,
             "body": m.body, "created_at": m.created_at}
            for m in msgs
        ]
    return out

def _touch_thread(db: Session, thread: SupportThread) -> None:
    thread.last_message_at = func.now()

@router.post("/support/threads")
def create_thread(data: SupportThreadIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tid = tenant_id_for(user)
    thread = SupportThread(tenant_id=tid, subject=data.subject, priority=data.priority, created_by=user.id)
    db.add(thread); db.commit(); db.refresh(thread)
    db.add(SupportMessage(thread_id=thread.id, sender_id=user.id, sender_role=user.role, body=data.message))
    db.commit(); db.refresh(thread)
    return _serialize_thread(db, thread, with_messages=True)

@router.get("/support/threads")
def list_threads(
    status: str | None = Query(None),
    tenant_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    q = db.query(SupportThread)
    if is_platform_admin(user):
        if tenant_id is not None:
            q = q.filter(SupportThread.tenant_id == tenant_id)
    else:
        q = q.filter(SupportThread.tenant_id == tenant_id_for(user))
    if status:
        q = q.filter(SupportThread.status == status)
    threads = q.order_by(SupportThread.last_message_at.desc()).all()
    return [_serialize_thread(db, t) for t in threads]

def _guard_thread(db: Session, thread_id: int, user: User) -> SupportThread:
    thread = db.get(SupportThread, thread_id)
    if not thread or (not is_platform_admin(user) and thread.tenant_id != tenant_id_for(user)):
        raise HTTPException(404, "Thread not found")
    return thread

@router.get("/support/threads/{thread_id}")
def get_thread(thread_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    thread = _guard_thread(db, thread_id, user)
    return _serialize_thread(db, thread, with_messages=True)

@router.post("/support/threads/{thread_id}/messages")
def post_message(thread_id: int, data: SupportMessageIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    thread = _guard_thread(db, thread_id, user)
    msg = SupportMessage(thread_id=thread.id, sender_id=user.id, sender_role=user.role, body=data.body)
    db.add(msg)
    # A developer reply moves an open ticket to pending-on-client; a client reply reopens it.
    if is_platform_admin(user) and thread.status == "open":
        thread.status = "pending"
    elif not is_platform_admin(user) and thread.status in {"pending", "resolved"}:
        thread.status = "open"
    _touch_thread(db, thread)
    db.commit(); db.refresh(msg)
    return {"id": msg.id, "thread_id": thread.id, "sender_role": msg.sender_role,
            "body": msg.body, "created_at": msg.created_at, "thread_status": thread.status}

@router.patch("/support/threads/{thread_id}")
def update_thread(thread_id: int, data: SupportThreadUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    thread = _guard_thread(db, thread_id, user)
    if data.status is not None:
        if data.status not in {"open", "pending", "resolved", "closed"}:
            raise HTTPException(400, f"Unknown status '{data.status}'")
        thread.status = data.status
    # Only developers set priority / assignee.
    if is_platform_admin(user):
        if data.priority is not None:
            thread.priority = data.priority
        if data.assignee_id is not None:
            thread.assignee_id = data.assignee_id
    elif data.priority is not None or data.assignee_id is not None:
        raise HTTPException(403, "Only platform admin can set priority/assignee")
    db.commit(); db.refresh(thread)
    return _serialize_thread(db, thread)

# ---- Quick replies (canned answers) ----
@router.get("/support/quick-replies")
def list_quick_replies(db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = db.query(QuickReply)
    if not is_platform_admin(user):
        tid = tenant_id_for(user)
        q = q.filter((QuickReply.tenant_id == tid) | (QuickReply.tenant_id.is_(None)))
    return q.order_by(QuickReply.id).all()

@router.post("/support/quick-replies")
def create_quick_reply(data: QuickReplyIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if data.tenant_id is None and not is_platform_admin(user):
        raise HTTPException(403, "Only platform admin can create global quick replies")
    tid = data.tenant_id if is_platform_admin(user) else tenant_id_for(user)
    qr = QuickReply(tenant_id=tid, title=data.title, body=data.body)
    db.add(qr); db.commit(); db.refresh(qr)
    return qr

@router.delete("/support/quick-replies/{qr_id}")
def delete_quick_reply(qr_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    qr = db.get(QuickReply, qr_id)
    if not qr:
        raise HTTPException(404, "Quick reply not found")
    if qr.tenant_id is None and not is_platform_admin(user):
        raise HTTPException(403, "Only platform admin can delete global quick replies")
    if qr.tenant_id is not None and not is_platform_admin(user) and qr.tenant_id != tenant_id_for(user):
        raise HTTPException(404, "Quick reply not found")
    db.delete(qr); db.commit()
    return {"ok": True}

# ===================== Scenario templates marketplace =====================

@router.get("/templates")
def list_scenario_templates(user: User = Depends(current_user)):
    return scenario_templates.list_templates()

@router.get("/templates/{key}")
def get_scenario_template(key: str, user: User = Depends(current_user)):
    tpl = scenario_templates.get_template(key)
    if not tpl:
        raise HTTPException(404, "Template not found")
    return tpl

@router.post("/templates/{key}/instantiate")
def instantiate_template(key: str, data: TemplateInstantiateIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    tpl = scenario_templates.get_template(key)
    if not tpl:
        raise HTTPException(404, "Template not found")
    tid = tenant_id_for(user)
    scenario = Scenario(
        tenant_id=tid,
        name=data.name or tpl["title"],
        mode=tpl["mode"],
        system_prompt=tpl["system_prompt"],
        script_json=tpl["script_json"],
        knowledge_base=tpl["knowledge_base"],
        tools_json=tpl["tools_json"],
    )
    db.add(scenario); db.commit(); db.refresh(scenario)
    return scenario

# ===================== Scenario authoring tools (DSL) =====================
# Make scenarios easy to write: author in a tiny text DSL, compile/validate,
# round-trip existing scripts back to text, and dry-run sample phrases offline.

@router.get("/scenario-tools/actions")
def scenario_action_catalog(user: User = Depends(current_user)):
    """All available action types + params — so you never guess the schema."""
    return {"actions": scenario_dsl.ACTION_CATALOG, "dsl_help": scenario_dsl.__doc__}

@router.post("/scenario-tools/compile")
def scenario_compile(data: DslCompileIn, user: User = Depends(current_user)):
    res = scenario_dsl.compile_dsl(data.dsl)
    return {"ok": res.ok, "script_json": res.script_json, "errors": res.errors, "warnings": res.warnings}

@router.post("/scenario-tools/validate")
def scenario_validate(data: ScriptIn, user: User = Depends(current_user)):
    return scenario_dsl.validate_script(data.script_json)

@router.post("/scenario-tools/decompile")
def scenario_decompile(data: ScriptIn, user: User = Depends(current_user)):
    return {"dsl": scenario_dsl.decompile(data.script_json)}

@router.post("/scenario-tools/dry-run")
async def scenario_dry_run(data: DryRunIn, user: User = Depends(current_user)):
    if data.script_json is not None:
        script = data.script_json
    elif data.dsl is not None:
        compiled = scenario_dsl.compile_dsl(data.dsl)
        if not compiled.ok:
            raise HTTPException(400, {"errors": compiled.errors})
        script = compiled.script_json
    else:
        raise HTTPException(400, "Provide 'dsl' or 'script_json'")
    results = await scenario_dsl.dry_run(script, data.mode, data.messages, data.system_prompt)
    return {"results": results}

@router.post("/scenarios/from-dsl")
def create_scenario_from_dsl(data: ScenarioFromDslIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    compiled = scenario_dsl.compile_dsl(data.dsl)
    if not compiled.ok:
        raise HTTPException(400, {"errors": compiled.errors, "warnings": compiled.warnings})
    if is_platform_admin(user):
        if data.tenant_id is None:
            raise HTTPException(400, "tenant_id required for platform admin")
        tid = data.tenant_id
    else:
        tid = tenant_id_for(user)
    scenario = Scenario(
        tenant_id=tid, name=data.name, mode=data.mode,
        system_prompt=data.system_prompt, script_json=compiled.script_json,
        knowledge_base=data.knowledge_base, tools_json={},
    )
    db.add(scenario); db.commit(); db.refresh(scenario)
    return {"scenario": scenario, "warnings": compiled.warnings}

# ===================== Billing / subscriptions =====================

def _billing_tenant(user: User, requested: int | None) -> int:
    if is_platform_admin(user):
        if requested is None:
            raise HTTPException(400, "tenant_id required for platform admin")
        return requested
    return tenant_id_for(user)

@router.get("/billing/plans")
def billing_plans(user: User = Depends(current_user)):
    return {"plans": PLANS, "minute_packages": MINUTE_PACKAGES}

@router.get("/billing/subscription")
def billing_subscription(
    tenant_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    tid = _billing_tenant(user, tenant_id) if is_platform_admin(user) else tenant_id_for(user)
    return billing.usage_summary(db, tid)

@router.post("/billing/subscribe")
def billing_subscribe(data: SubscribeIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    if data.plan not in PLANS:
        raise HTTPException(400, f"Unknown plan '{data.plan}'")
    tid = _billing_tenant(user, data.tenant_id)
    sub = billing.subscribe(db, tid, data.plan)
    return billing.usage_summary(db, sub.tenant_id)

@router.post("/billing/topup")
def billing_topup(data: TopupIn, db: Session = Depends(get_db), user: User = Depends(require_client_admin)):
    if data.package not in MINUTE_PACKAGES:
        raise HTTPException(400, f"Unknown package '{data.package}'")
    tid = _billing_tenant(user, data.tenant_id)
    sub = billing.topup(db, tid, data.package)
    return billing.usage_summary(db, sub.tenant_id)

@router.get("/billing/transactions")
def billing_transactions(
    tenant_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    tid = _billing_tenant(user, tenant_id) if is_platform_admin(user) else tenant_id_for(user)
    txs = (
        db.query(BillingTransaction)
        .filter(BillingTransaction.tenant_id == tid)
        .order_by(BillingTransaction.id.desc())
        .limit(100)
        .all()
    )
    return [
        {"id": t.id, "type": t.type, "description": t.description, "amount": t.amount,
         "minutes": t.minutes, "currency": t.currency, "created_at": t.created_at}
        for t in txs
    ]

@router.get("/billing/notifications")
def billing_notifications(
    unread_only: bool = Query(False),
    tenant_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    tid = _billing_tenant(user, tenant_id) if is_platform_admin(user) else tenant_id_for(user)
    q = db.query(BillingNotification).filter(BillingNotification.tenant_id == tid)
    if unread_only:
        q = q.filter(BillingNotification.is_read == False)  # noqa: E712
    notes = q.order_by(BillingNotification.id.desc()).limit(50).all()
    return [
        {"id": n.id, "level": n.level, "message": n.message, "threshold": n.threshold,
         "is_read": n.is_read, "created_at": n.created_at}
        for n in notes
    ]

@router.post("/billing/notifications/{note_id}/read")
def read_billing_notification(note_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    note = db.get(BillingNotification, note_id)
    tid = None if is_platform_admin(user) else tenant_id_for(user)
    if not note or (tid is not None and note.tenant_id != tid):
        raise HTTPException(404, "Notification not found")
    note.is_read = True
    db.commit()
    return {"ok": True}

@router.get("/dev/billing/overview")
def dev_billing_overview(db: Session = Depends(get_db), _: User = Depends(require_platform_admin)):
    subs = db.query(Subscription).all()
    out = []
    for sub in subs:
        tenant = db.get(Tenant, sub.tenant_id)
        out.append({
            "tenant_id": sub.tenant_id,
            "tenant_name": tenant.name if tenant else "",
            **billing.usage_summary(db, sub.tenant_id),
        })
    return out


@router.get("/analytics")
def analytics(db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = tenant_filter(db.query(Call), Call, user)
    calls = query.order_by(Call.created_at.desc()).all()
    scenarios = {
        scenario.id: scenario
        for scenario in tenant_filter(db.query(Scenario), Scenario, user).all()
    }

    total = len(calls)
    booked = 0
    canceled = 0
    failed = 0
    loss_reasons: Counter[str] = Counter()
    services: Counter[str] = Counter()
    by_hour: dict[str, int] = defaultdict(int)
    by_day: dict[str, int] = defaultdict(int)
    scenario_stats: Counter[str] = Counter()

    for call in calls:
        scenario = scenarios.get(call.scenario_id)
        service_name = _extract_service_name(call, scenario)
        services[service_name] += 1
        if call.lead_status in BOOKED_LEAD_STATUSES:
            booked += 1
        if call.lead_status in CANCELED_LEAD_STATUSES:
            canceled += 1
            loss_reasons["Отмена"] += 1
        if call.status in FAILED_CALL_STATUSES:
            failed += 1
            loss_reasons[_call_error(call) or "Неуспешный звонок"] += 1
        elif call.lead_status not in BOOKED_LEAD_STATUSES and call.status != "completed":
            loss_reasons[call.status or "Не завершён"] += 1

        if call.created_at:
            ts = call.created_at
            by_hour[getattr(ts, "strftime", lambda *_: "00:00")("%H:00")] += 1
            by_day[getattr(ts, "strftime", lambda *_: "")("%Y-%m-%d")] += 1

        scenario_name = scenario.name if scenario else "Без сценария"
        scenario_stats[scenario_name] += 1

    conversion = round((booked / total) * 100, 2) if total else 0.0
    return {
        "totals": {
            "calls_total": total,
            "booked": booked,
            "canceled": canceled,
            "failed": failed,
            "conversion_to_booking": conversion,
        },
        "loss_reasons": [{"reason": reason, "count": count} for reason, count in loss_reasons.most_common(8)],
        "services": [{"service": service, "count": count} for service, count in services.most_common(8)],
        "scenarios": [{"scenario": scenario, "count": count} for scenario, count in scenario_stats.most_common(8)],
        "load_by_hour": [{"hour": hour, "count": count} for hour, count in sorted(by_hour.items())],
        "load_by_day": [{"day": day, "count": count} for day, count in sorted(by_day.items())],
    }

@router.websocket("/voice/simulate/{scenario_id}")
async def voice_simulator(ws: WebSocket, scenario_id: int):
    await ws.accept()
    db = next(get_db())
    scenario = db.get(Scenario, scenario_id)
    if not scenario:
        await ws.send_json({"error": "scenario not found"}); await ws.close(); return
    engine = build_engine(db, scenario)
    runtime = VoiceRuntime(engine)
    try:
        while True:
            msg = await ws.receive_text()
            turn = await runtime.handle_text_turn(msg)
            await ws.send_json({"type": "stt_final", "text": turn["stt"]["transcript"], "confidence": turn["stt"]["confidence"]})
            for tool in turn["tool_calls"]:
                await ws.send_json({"type": "tool_call", "tool": tool["type"], "ok": tool["ok"], "data": tool["data"]})
            for token in turn["assistant_text"].split(" "):
                await ws.send_json({"type": "assistant_token", "text": token})
            for chunk in turn["tts_chunks"]:
                await ws.send_json({"type": "tts_chunk", "index": chunk["index"], "text": chunk["text"]})
            await ws.send_json({"type": "barge_in_ready", "enabled": turn["barge_in"]})
            await ws.send_json({"type": "runtime_context", "data": turn["runtime_context"]})
            await ws.send_json({"type": "assistant_done"})
    except WebSocketDisconnect:
        pass
