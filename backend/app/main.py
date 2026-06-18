from sqlalchemy import inspect, text
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from app.models.db import Base, engine, SessionLocal
from app.models.entities import Tenant, User, Scenario
from app.core.security import PLATFORM_ADMIN, CLIENT_ADMIN, CLIENT_USER, hash_password
from app.core.config import settings
from app.api.routes import router
from app.services.monitoring import metrics_payload

Base.metadata.create_all(bind=engine)

def ensure_columns():
    """Lightweight additive migration for SQLite dev DBs created before the
    super-panel / user-management columns existed."""
    new_columns = {
        "tenants": {
            "status": "VARCHAR(30) DEFAULT 'active'",
            "plan": "VARCHAR(30) DEFAULT 'trial'",
        },
        "users": {
            "is_active": "BOOLEAN DEFAULT 1",
            "status": "VARCHAR(30) DEFAULT 'active'",
            "invite_token": "VARCHAR(64)",
            "must_change_password": "BOOLEAN DEFAULT 0",
            "created_at": "DATETIME",
        },
        "sip_trunks": {
            "provider": "VARCHAR(40) DEFAULT 'mock'",
            "port": "INTEGER DEFAULT 5060",
            "transport": "VARCHAR(10) DEFAULT 'udp'",
            "register": "BOOLEAN DEFAULT 1",
            "settings_json": "JSON DEFAULT '{}'",
        },
        "calls": {
            "trunk_id": "INTEGER",
            "number_id": "INTEGER",
            "provider_call_id": "VARCHAR(120) DEFAULT ''",
            "recording_url": "VARCHAR(500) DEFAULT ''",
            "duration_seconds": "INTEGER DEFAULT 0",
        },
    }
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))

ensure_columns()

def seed():
    if not settings.seed_demo_data:
        return
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.name == "Demo Salon").first()
        if not tenant:
            tenant = Tenant(name="Demo Salon")
            db.add(tenant); db.flush()

        for user in db.query(User).all():
            if user.role == "dev":
                user.role = PLATFORM_ADMIN if user.email == "dev@elia.local" else CLIENT_ADMIN
                if user.role == PLATFORM_ADMIN:
                    user.tenant_id = None
            elif user.role == "user":
                user.role = CLIENT_USER

        platform_admin = db.query(User).filter(User.email == "dev@elia.local").first()
        if not platform_admin:
            db.add(User(email="dev@elia.local", password_hash=hash_password("dev12345"), role=PLATFORM_ADMIN, tenant_id=None))

        client_admin = db.query(User).filter(User.email == "user@elia.local").first()
        if not client_admin:
            db.add(User(email="user@elia.local", password_hash=hash_password("user12345"), role=CLIENT_ADMIN, tenant_id=tenant.id))
        else:
            # Demo account is the tenant's client admin (keep coherent across dev DBs).
            client_admin.role = CLIENT_ADMIN
            client_admin.tenant_id = tenant.id

        has_demo_scenario = db.query(Scenario).filter(Scenario.tenant_id == tenant.id, Scenario.name == "Запись в салон").first()
        if not has_demo_scenario:
            db.add(Scenario(
                tenant_id=tenant.id,
                name="Запись в салон",
                mode="hybrid",
                system_prompt="Ты AI-администратор салона. Быстро отвечай, уточняй услугу, мастера и время.",
                knowledge_base="Салон работает 10:00-21:00. Подключение к CRM выполняется через адаптер. Можно записать, перенести или отменить визит.",
                script_json={"nodes":[
                    {"triggers":["цена","стоимость"],"answer":"Стоимость зависит от услуги. Скажите, пожалуйста, какая услуга вас интересует?"},
                    {"triggers":["записаться","запись"],"answer":"Конечно, запишу вас. Назовите услугу, желаемый день и удобное время."},
                    {"triggers":["оператор","человек"],"answer":"Сейчас передам ваш запрос администратору. Подскажите, как к вам обращаться?"}
                ]}
            ))

        db.commit()
    finally:
        db.close()

seed()
app = FastAPI(title="Elia AI Call Center", version="0.1.0")
origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins or ["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)

@app.get("/")
def root():
    return {"name":"Elia AI Call Center", "docs":"/docs", "health":"ok", "environment": settings.environment}

@app.get("/healthz")
def healthz():
    return {"status": "ok", "environment": settings.environment}

@app.get("/readyz")
def readyz():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ready", "database": engine.dialect.name}

@app.get("/metrics")
def metrics():
    return Response(metrics_payload(), media_type="text/plain; version=0.0.4; charset=utf-8")
