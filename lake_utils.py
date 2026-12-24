"""Общие помощники: конфигурация из .env, клиент MinIO, работа с префиксами."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from minio import Minio

ROOT = Path(__file__).resolve().parent

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_config() -> dict:
    """Читает .env из папки проекта и возвращает параметры подключения."""
    load_dotenv(ROOT / ".env")
    cfg = {
        "user": os.environ["MINIO_ROOT_USER"],
        "password": os.environ["MINIO_ROOT_PASSWORD"],
        "endpoint": os.environ["MINIO_ENDPOINT"],
        "bucket": os.environ["MINIO_BUCKET"],
    }
    return cfg


def make_client(cfg: dict) -> Minio:
    return Minio(
        cfg["endpoint"],
        access_key=cfg["user"],
        secret_key=cfg["password"],
        secure=False,
    )


def ensure_bucket(client: Minio, bucket: str) -> None:
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)


def delete_prefix(client: Minio, bucket: str, prefix: str) -> int:
    """Удаляет все объекты под префиксом (для идемпотентной перезаписи)."""
    count = 0
    for obj in client.list_objects(bucket, prefix=prefix.rstrip("/") + "/", recursive=True):
        client.remove_object(bucket, obj.object_name)
        count += 1
    return count


def prefix_stats(client: Minio, bucket: str, prefix: str) -> tuple[int, int]:
    """Возвращает (число объектов, суммарный размер в байтах) под префиксом."""
    count = 0
    total = 0
    for obj in client.list_objects(bucket, prefix=prefix.rstrip("/") + "/", recursive=True):
        count += 1
        total += obj.size or 0
    return count, total
