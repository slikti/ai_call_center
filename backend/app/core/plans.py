"""Tariff plans catalog and usage limits.

Limits use -1 to mean unlimited. Usage endpoints compare live counts against
the tenant's plan limits so the platform admin sees capacity at a glance.
"""

PLANS: dict[str, dict] = {
    "trial": {
        "name": "Trial",
        "price": 0,
        "currency": "RUB",
        "included_minutes": 60,
        "overage_per_minute": 9.0,
        "limits": {"calls_per_month": 100, "scenarios": 3, "users": 2, "kb_docs": 5},
    },
    "starter": {
        "name": "Starter",
        "price": 9900,
        "currency": "RUB",
        "included_minutes": 1000,
        "overage_per_minute": 6.0,
        "limits": {"calls_per_month": 1000, "scenarios": 10, "users": 5, "kb_docs": 25},
    },
    "pro": {
        "name": "Pro",
        "price": 29900,
        "currency": "RUB",
        "included_minutes": 5000,
        "overage_per_minute": 4.0,
        "limits": {"calls_per_month": 10000, "scenarios": 50, "users": 25, "kb_docs": 200},
    },
    "enterprise": {
        "name": "Enterprise",
        "price": 99900,
        "currency": "RUB",
        "included_minutes": -1,        # unlimited minutes
        "overage_per_minute": 0.0,
        "limits": {"calls_per_month": -1, "scenarios": -1, "users": -1, "kb_docs": -1},
    },
}

# Top-up packages of extra minutes a client can buy on top of the plan.
MINUTE_PACKAGES: dict[str, dict] = {
    "pack_500": {"name": "500 минут", "minutes": 500, "price": 3900, "currency": "RUB"},
    "pack_2000": {"name": "2000 минут", "minutes": 2000, "price": 13900, "currency": "RUB"},
    "pack_10000": {"name": "10000 минут", "minutes": 10000, "price": 59900, "currency": "RUB"},
}

# Usage thresholds (% of included minutes) that raise exhaustion notifications.
USAGE_THRESHOLDS = {"warning": 80, "critical": 95, "exhausted": 100}

DEFAULT_PLAN = "trial"


def included_minutes(plan: str) -> int:
    return plan_info(plan).get("included_minutes", 0)


def overage_rate(plan: str) -> float:
    return plan_info(plan).get("overage_per_minute", 0.0)


def package_info(key: str) -> dict | None:
    return MINUTE_PACKAGES.get(key)


def plan_info(plan: str) -> dict:
    return PLANS.get(plan, PLANS[DEFAULT_PLAN])


def limits_for(plan: str) -> dict:
    return plan_info(plan)["limits"]


def usage_with_limits(plan: str, usage: dict) -> dict:
    """Pair each usage count with its limit and remaining capacity."""
    limits = limits_for(plan)
    out: dict[str, dict] = {}
    for key, used in usage.items():
        limit = limits.get(key, -1)
        remaining = -1 if limit < 0 else max(limit - used, 0)
        out[key] = {"used": used, "limit": limit, "remaining": remaining}
    return out
