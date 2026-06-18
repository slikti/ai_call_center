from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from app.core.config import settings


@dataclass
class JobResult:
    id: str
    backend: str
    status: str
    queued_at: str


class JobQueue:
    def __init__(self) -> None:
        self.backend = settings.jobs_backend

    def enqueue(self, job_name: str, payload: dict) -> JobResult:
        _ = payload
        return JobResult(
            id=f"{job_name}_{uuid4().hex[:12]}",
            backend=self.backend,
            status="queued" if self.backend != "inline" else "executed_inline",
            queued_at=datetime.now(UTC).isoformat(),
        )


job_queue = JobQueue()
