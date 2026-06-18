from sqlalchemy.orm import Session

from app.models.entities import AuditLog, User


def write_audit_log(
    db: Session,
    action: str,
    *,
    user: User | None = None,
    tenant_id: int | None = None,
    scope: str = "platform",
    entity_type: str = "",
    entity_id: str = "",
    status: str = "success",
    payload: dict | None = None,
    ip_address: str = "",
) -> AuditLog:
    log = AuditLog(
        tenant_id=tenant_id if tenant_id is not None else getattr(user, "tenant_id", None),
        user_id=getattr(user, "id", None),
        scope=scope,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        status=status,
        ip_address=ip_address,
        payload_json=payload or {},
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log
