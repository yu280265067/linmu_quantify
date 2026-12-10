"""验证 MySQL 接入：自动确保数据库存在，打印连接信息。

不创建任何业务表。

运行：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\check_mysql.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pymysql
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.core.settings import settings  # noqa: E402
from app.db.mysql import engine  # noqa: E402


def ensure_database() -> None:
    if not re.fullmatch(r"[A-Za-z0-9_]+", settings.mysql_database):
        raise ValueError(f"数据库名不合法：{settings.mysql_database!r}")
    conn = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.mysql_database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
    finally:
        conn.close()


def main() -> int:
    print(
        f"连接 {settings.mysql_user}@{settings.mysql_host}:{settings.mysql_port}"
        f"/{settings.mysql_database}"
    )
    ensure_database()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT VERSION(), DATABASE(), @@character_set_server, "
                "@@collation_server, @@time_zone, NOW()"
            )
        ).one()
        tables = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = DATABASE()"
            )
        ).scalar_one()
    print("version    :", row[0])
    print("database   :", row[1])
    print("charset    :", row[2])
    print("collation  :", row[3])
    print("time_zone  :", row[4])
    print("now        :", row[5])
    print("table count:", tables, "（按约定暂不建表）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001
        print(f"连接失败：{type(error).__name__}: {error}")
        sys.exit(1)
