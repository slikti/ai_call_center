from prometheus_client import Counter, Gauge, generate_latest

from app.core.config import settings


CALLS_TOTAL = Counter("elia_calls_total", "Total calls processed", ["direction", "status"])
SCENARIO_PUBLISH_TOTAL = Counter("elia_scenario_publish_total", "Scenario publishes", ["tenant_id"])
ACTIVE_TENANTS = Gauge("elia_active_tenants", "Active tenants count")


def metrics_payload() -> bytes:
    return generate_latest()


def monitoring_overview() -> dict:
    return {
        "enabled": settings.monitoring_enabled,
        "sentry_configured": bool(settings.sentry_dsn),
        "metrics_token_set": bool(settings.metrics_token),
    }
