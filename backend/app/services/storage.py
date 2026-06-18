from pathlib import Path
from uuid import uuid4

from app.core.config import settings


class StorageService:
    def __init__(self) -> None:
        self.backend = settings.storage_backend
        self.bucket = settings.storage_bucket
        self.local_root = Path("./storage")
        self.local_root.mkdir(parents=True, exist_ok=True)

    def save_text(self, prefix: str, content: str, suffix: str = ".txt") -> dict:
        key = f"{prefix}/{uuid4().hex}{suffix}"
        if self.backend == "local":
            path = self.local_root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            return {"backend": "local", "bucket": self.bucket, "key": key, "url": f"/storage/{key}"}

        return {
            "backend": "s3",
            "bucket": self.bucket,
            "key": key,
            "url": f"s3://{self.bucket}/{key}",
            "endpoint_url": settings.storage_endpoint_url,
        }


storage_service = StorageService()
