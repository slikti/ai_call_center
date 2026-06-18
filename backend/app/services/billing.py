"""Billing engine: subscriptions, minute packages, usage, overage, notifications.

Minute accounting: each completed call consumes ceil(seconds/60) minutes. Minutes
are drawn first from the plan's included pool, then from purchased extra balance,
then billed as overage. Crossing usage thresholds raises persistent notifications.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.plans import (
    USAGE_THRESHOLDS,
    included_minutes,
    overage_rate,
    package_info,
    plan_info,
)
from app.models.entities import (
    BillingNotification,
    BillingTransaction,
    Subscription,
    Tenant,
)


def get_or_create_subscription(db: Session, tenant_id: int) -> Subscription:
    sub = db.query(Subscription).filter(Subscription.tenant_id == tenant_id).first()
    if sub:
        return sub
    tenant = db.get(Tenant, tenant_id)
    plan = tenant.plan if tenant else "trial"
    sub = Subscription(
        tenant_id=tenant_id,
        plan=plan,
        included_minutes=included_minutes(plan),
        period_start=datetime.now(timezone.utc),
        period_end=datetime.now(timezone.utc) + timedelta(days=30),
    )
    db.add(sub); db.commit(); db.refresh(sub)
    return sub


def subscribe(db: Session, tenant_id: int, plan: str) -> Subscription:
    """Activate/switch a plan and start a fresh 30-day billing period."""
    sub = get_or_create_subscription(db, tenant_id)
    sub.plan = plan
    sub.status = "active"
    sub.included_minutes = included_minutes(plan)
    sub.used_minutes = 0
    sub.notified_threshold = 0
    sub.period_start = datetime.now(timezone.utc)
    sub.period_end = datetime.now(timezone.utc) + timedelta(days=30)
    info = plan_info(plan)
    db.add(BillingTransaction(
        tenant_id=tenant_id, type="subscription",
        description=f"Подписка {info['name']}",
        amount=info.get("price", 0), minutes=info.get("included_minutes", 0),
        currency=info.get("currency", "RUB"),
    ))
    # Keep tenant.plan in sync so super-panel limits match.
    tenant = db.get(Tenant, tenant_id)
    if tenant:
        tenant.plan = plan
    db.commit(); db.refresh(sub)
    return sub


def topup(db: Session, tenant_id: int, package_key: str) -> Subscription:
    pkg = package_info(package_key)
    if not pkg:
        raise ValueError(f"Unknown package '{package_key}'")
    sub = get_or_create_subscription(db, tenant_id)
    sub.extra_minutes += pkg["minutes"]
    db.add(BillingTransaction(
        tenant_id=tenant_id, type="topup",
        description=f"Пакет {pkg['name']}",
        amount=pkg["price"], minutes=pkg["minutes"], currency=pkg.get("currency", "RUB"),
    ))
    db.commit(); db.refresh(sub)
    return sub


def usage_summary(db: Session, tenant_id: int) -> dict:
    sub = get_or_create_subscription(db, tenant_id)
    unlimited = sub.included_minutes < 0
    if unlimited:
        remaining_included = -1
        percent = 0
    else:
        remaining_included = max(sub.included_minutes - sub.used_minutes, 0)
        percent = round((sub.used_minutes / sub.included_minutes) * 100, 1) if sub.included_minutes else 100.0
    return {
        "plan": sub.plan,
        "status": sub.status,
        "included_minutes": sub.included_minutes,
        "used_minutes": sub.used_minutes,
        "remaining_included": remaining_included,
        "extra_minutes": sub.extra_minutes,
        "usage_percent": percent,
        "overage_per_minute": overage_rate(sub.plan),
        "period_start": sub.period_start,
        "period_end": sub.period_end,
        "auto_renew": sub.auto_renew,
        "unlimited": unlimited,
    }


def _raise_notification(db: Session, tenant_id: int, level: str, threshold: int, percent: float) -> None:
    messages = {
        "warning": f"Использовано {percent}% включённых минут тарифа.",
        "critical": f"Осталось менее 5% минут ({percent}% использовано). Пополните баланс.",
        "exhausted": "Включённые минуты тарифа исчерпаны. Звонки тарифицируются как доп. минуты/овередж.",
    }
    db.add(BillingNotification(
        tenant_id=tenant_id, level=level, threshold=threshold,
        message=messages.get(level, f"{percent}% минут использовано"),
    ))


def consume_minutes(db: Session, tenant_id: int, seconds: int) -> dict:
    """Deduct call minutes from a tenant's subscription. Returns the breakdown.

    Order: included pool -> extra (top-up) balance -> overage (billed)."""
    minutes = max(math.ceil(max(seconds, 0) / 60), 0)
    sub = get_or_create_subscription(db, tenant_id)
    if minutes == 0:
        return {"charged_minutes": 0, "from_included": 0, "from_extra": 0, "overage": 0}

    from_included = from_extra = overage = 0
    if sub.included_minutes < 0:  # unlimited
        sub.used_minutes += minutes
        from_included = minutes
    else:
        remaining_included = max(sub.included_minutes - sub.used_minutes, 0)
        from_included = min(minutes, remaining_included)
        sub.used_minutes += from_included
        rest = minutes - from_included
        if rest > 0 and sub.extra_minutes > 0:
            from_extra = min(rest, sub.extra_minutes)
            sub.extra_minutes -= from_extra
            rest -= from_extra
        if rest > 0:
            overage = rest
            sub.used_minutes += overage  # tracked for reporting

    if overage > 0:
        cost = round(overage * overage_rate(sub.plan), 2)
        db.add(BillingTransaction(
            tenant_id=tenant_id, type="overage",
            description=f"Овередж {overage} мин",
            amount=cost, minutes=overage, currency=plan_info(sub.plan).get("currency", "RUB"),
        ))

    # Threshold notifications (only for limited plans), once per threshold crossing.
    if sub.included_minutes > 0:
        percent = round((sub.used_minutes / sub.included_minutes) * 100, 1)
        for level, thr in sorted(USAGE_THRESHOLDS.items(), key=lambda kv: kv[1]):
            if percent >= thr and sub.notified_threshold < thr:
                _raise_notification(db, tenant_id, level, thr, percent)
                sub.notified_threshold = thr

    db.commit(); db.refresh(sub)
    return {"charged_minutes": minutes, "from_included": from_included,
            "from_extra": from_extra, "overage": overage}
