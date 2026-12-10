"""MySQL 题材节点模型（新题材库）。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.mysql import Base


class ThemeNode(Base):
    __tablename__ = "theme_node"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    raw_external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pct_chg: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("idx_theme_node_parent", "parent_id"),
    )


class ThemeNodeStock(Base):
    __tablename__ = "theme_node_stock"

    theme_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    stock_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pct_chg: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    market_cap_yi: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("idx_theme_node_stock_code", "stock_code"),
    )
