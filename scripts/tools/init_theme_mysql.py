"""在 MySQL 中创建新题材库表（不删除、不重建已有数据）。

运行：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\init_theme_mysql.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import inspect, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.db.mysql import Base, engine  # noqa: E402
from app.models import ThemeNode, ThemeNodeStock  # noqa: E402


def main() -> int:
    Base.metadata.create_all(bind=engine, tables=[ThemeNode.__table__, ThemeNodeStock.__table__])
    inspector = inspect(engine)
    print("tables:", inspector.get_table_names())
    with engine.connect() as conn:
        for table in ("theme_node", "theme_node_stock"):
            count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            print(f"{table}: {count} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
