"""MySQL 连接层（SQLAlchemy 2.x + PyMySQL）。

说明：
- 现在只提供连接池和 Session，不创建任何表；
- 后续模型统一继承 Base，用 Alembic 管理表结构；
- 不要在启动时调用 Base.metadata.create_all()。
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.settings import settings

engine = create_engine(
    settings.mysql_url,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=5,
    max_overflow=10,
    future=True,
    connect_args={"init_command": "SET time_zone = '+08:00'"},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """后续 MySQL 模型基类；当前不建表。"""


def get_db():
    """FastAPI 依赖：请求级 Session。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
