"""查询 theme_ext_*（另一个题材站点的层级题材库）。"""

from __future__ import annotations

import duckdb

from app.services.theme_service import DATABASE_PATH
from app.services.theme_site_parser import SOURCE


def _connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DATABASE_PATH), read_only=True)


def _rows(cursor) -> list[dict]:
    names = [item[0] for item in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def load_theme_ext_table(source: str = SOURCE) -> dict:
    """一次性返回全部题材节点 + 全部股票关系，供前端渲染多级表格。"""
    conn = _connect()
    try:
        themes = _rows(
            conn.execute(
                """
                SELECT t.*,
                       (SELECT count(*) FROM theme_ext c
                        WHERE c.source = t.source AND c.parent_external_id = t.external_id) AS child_count,
                       (SELECT count(*) FROM theme_ext_stock s
                        WHERE s.source = t.source AND s.theme_external_id = t.external_id) AS stock_count
                FROM theme_ext t
                WHERE t.source = ?
                ORDER BY t.depth, t.path
                """,
                [source],
            )
        )
        stocks = _rows(
            conn.execute(
                """
                SELECT theme_external_id, stock_code, stock_code_raw, stock_name, pct_chg,
                       reason, market_cap_text, market_cap_yi, depth, theme_path, mapped
                FROM theme_ext_stock
                WHERE source = ?
                ORDER BY theme_external_id, market_cap_yi DESC NULLS LAST, stock_code
                """,
                [source],
            )
        )
        return {"themes": themes, "stocks": stocks}
    finally:
        conn.close()


def load_theme_ext_list(query: str | None = None, source: str = SOURCE) -> list[dict]:
    conn = _connect()
    try:
        sql = """
            SELECT t.*,
                   (SELECT count(*) FROM theme_ext c
                    WHERE c.source = t.source AND c.parent_external_id = t.external_id) AS child_count,
                   (SELECT count(*) FROM theme_ext_stock s
                    WHERE s.source = t.source AND s.theme_external_id = t.external_id) AS stock_count
            FROM theme_ext t
            WHERE t.source = ?
        """
        params: list = [source]
        if query:
            sql += " AND t.name ILIKE ?"
            params.append(f"%{query}%")
        sql += " ORDER BY t.depth, t.path"
        return _rows(conn.execute(sql, params))
    finally:
        conn.close()


def load_theme_ext(theme_id: str, source: str = SOURCE) -> dict | None:
    conn = _connect()
    try:
        cursor = conn.execute(
            "SELECT * FROM theme_ext WHERE source = ? AND external_id = ?",
            [source, theme_id],
        )
        rows = _rows(cursor)
        if not rows:
            return None
        theme = rows[0]
        children = _rows(
            conn.execute(
                """
                SELECT t.*,
                       (SELECT count(*) FROM theme_ext_stock s
                        WHERE s.source = t.source AND s.theme_external_id = t.external_id) AS stock_count
                FROM theme_ext t
                WHERE t.source = ? AND t.parent_external_id = ?
                ORDER BY t.name
                """,
                [source, theme_id],
            )
        )
        stocks = _rows(
            conn.execute(
                """
                SELECT stock_code, stock_code_raw, stock_name, pct_chg, reason,
                       market_cap_text, market_cap_yi, depth, mapped
                FROM theme_ext_stock
                WHERE source = ? AND theme_external_id = ?
                ORDER BY market_cap_yi DESC NULLS LAST, stock_code
                """,
                [source, theme_id],
            )
        )
        return {"theme": theme, "children": children, "stocks": stocks}
    finally:
        conn.close()


def load_stock_theme_ext(stock_code: str, source: str = SOURCE) -> list[dict]:
    conn = _connect()
    try:
        return _rows(
            conn.execute(
                """
                SELECT s.theme_external_id, t.name AS theme_name, t.path,
                       s.stock_code, s.stock_name, s.pct_chg, s.market_cap_text
                FROM theme_ext_stock s
                JOIN theme_ext t ON t.source = s.source AND t.external_id = s.theme_external_id
                WHERE s.source = ? AND (s.stock_code = ? OR s.stock_code_raw = ?)
                ORDER BY t.path
                """,
                [source, stock_code, stock_code],
            )
        )
    finally:
        conn.close()
