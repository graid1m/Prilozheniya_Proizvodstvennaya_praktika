"""Подключение DuckDB к MinIO через расширение httpfs."""
import duckdb

from lake_utils import load_config


def connect():
    """Возвращает соединение DuckDB с загруженным httpfs и секретом MinIO."""
    cfg = load_config()
    con = duckdb.connect()
    try:
        con.execute("LOAD httpfs")
    except duckdb.Error:
        con.execute("INSTALL httpfs")
        con.execute("LOAD httpfs")
    con.execute(
        f"""
        CREATE OR REPLACE SECRET lake_s3 (
            TYPE s3,
            KEY_ID '{cfg["user"]}',
            SECRET '{cfg["password"]}',
            REGION 'us-east-1',
            ENDPOINT '{cfg["endpoint"]}',
            URL_STYLE 'path',
            USE_SSL false
        )
        """
    )
    return con


def s3_uri(cfg: dict, key: str) -> str:
    return f"s3://{cfg['bucket']}/{key}"
