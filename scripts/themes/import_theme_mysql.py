"""从已保存的 198 个 HTML 重新导入新题材库到 MySQL。

规则：
- 左侧导航每一行 = 一个根题材（parent_id = NULL），各自一个自增 id；
- 右侧页面里的题材作为该根的子节点，parent_id 指向父节点自增 id；
- 名称不做唯一校验，不同根下重名就是两个节点；
- raw_external_id 只记录数据源 HTML id，允许重复；
- 股票只挂在叶子节点；
- 每次导入前清空 theme_node / theme_node_stock（全量重建）。

运行：
    # 只解析、校验，不连接 MySQL、不写库
    .\\.venv\\Scripts\\python.exe scripts\\themes\\import_theme_mysql.py --dry-run

    # 只调试前 1 个 HTML
    .\\.venv\\Scripts\\python.exe scripts\\themes\\import_theme_mysql.py --dry-run --limit 1

    # 真正写库
    .\\.venv\\Scripts\\python.exe scripts\\themes\\import_theme_mysql.py
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from lxml import html as lxml_html
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.db.mysql import Base, SessionLocal, engine  # noqa: E402
from app.models import ThemeNode, ThemeNodeStock  # noqa: E402
from app.services.theme_site_parser import parse_theme_page, to_canonical_code  # noqa: E402

HTML_DIR = ROOT / "data" / "theme_site" / "roots"
SOURCE = "site_111"
FILE_RE = re.compile(r"^(\d{3})_.*\.html$")


def clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def nav_names(html: str) -> list[str]:
    tree = lxml_html.fromstring(html)
    names: list[str] = []
    for row in tree.xpath("//*[contains(@class,'tsp-row')]"):
        title = row.xpath(".//*[contains(@class,'tsp-name')]")
        if not title:
            continue
        name = clean(title[0].text_content())
        if name:
            names.append(name)
    return names


def page_root_raw_id(payload: dict) -> str | None:
    raw = payload["theme"].get("raw_external_id")
    if not raw or raw.startswith("root:") or "::" in raw:
        return None
    return raw


class DryRunSession:
    """模拟 SQLAlchemy Session：只分配自增 id、记录对象，不连接数据库。"""

    def __init__(self) -> None:
        self.next_id = 1
        self.theme_rows: list[ThemeNode] = []
        self.stock_rows: list[ThemeNodeStock] = []

    def add(self, obj) -> None:
        if isinstance(obj, ThemeNode):
            obj.id = self.next_id
            self.next_id += 1
            self.theme_rows.append(obj)
        elif isinstance(obj, ThemeNodeStock):
            self.stock_rows.append(obj)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从保存的 HTML 导入题材到 MySQL")
    parser.add_argument("--dry-run", action="store_true", help="只解析/校验，不连接 MySQL、不写库")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个 HTML，0 表示全部")
    args = parser.parse_args(argv)

    files = sorted(
        [p for p in HTML_DIR.glob("*.html") if FILE_RE.match(p.name)],
        key=lambda p: int(FILE_RE.match(p.name).group(1)),
    )
    if args.limit:
        files = files[: args.limit]
    if not files:
        print("没有找到 HTML 文件")
        return 1
    print(f"HTML 文件: {len(files)}" + ("（dry-run）" if args.dry_run else ""))

    first_html = files[0].read_text(encoding="utf-8")
    names = nav_names(first_html)
    print(f"左侧导航题材: {len(names)}")
    if not args.limit and len(names) != len(files):
        print("警告：导航数量与文件数量不一致，将按序号对不上的地方回退到页面标题")

    if not args.dry_run:
        Base.metadata.create_all(
            bind=engine, tables=[ThemeNode.__table__, ThemeNodeStock.__table__]
        )
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE theme_node_stock"))
            conn.execute(text("TRUNCATE TABLE theme_node"))

    now = datetime.now()
    session = DryRunSession() if args.dry_run else SessionLocal()
    root_count = node_count = stock_count = 0
    try:
        for index, path in enumerate(files):
            payload = parse_theme_page(path.read_text(encoding="utf-8"))
            page_root = payload["theme"]
            root_name = names[index] if index < len(names) else page_root["name"]
            root = ThemeNode(
                source=SOURCE,
                name=root_name,
                parent_id=None,
                raw_external_id=page_root_raw_id(payload),
                pct_chg=page_root.get("pct_chg"),
                description=page_root.get("description"),
                created_at=now,
            )
            session.add(root)
            session.flush()
            root_count += 1
            id_map: dict[str, int] = {page_root["external_id"]: root.id}

            nodes = [t for t in payload["themes"] if t["external_id"] != page_root["external_id"]]
            node_by_id = {t["external_id"]: t for t in nodes}
            children: dict[str, list[dict]] = defaultdict(list)
            for node in nodes:
                parent = node.get("parent_external_id")
                if parent == page_root["external_id"] or parent not in node_by_id:
                    parent = page_root["external_id"]
                children[parent].append(node)

            inserted: set[str] = set()

            def insert_children(parent_key: str) -> None:
                nonlocal node_count
                for node in children.get(parent_key, []):
                    if node["external_id"] in inserted:
                        continue
                    inserted.add(node["external_id"])
                    db_node = ThemeNode(
                        source=SOURCE,
                        name=node["name"],
                        parent_id=id_map[parent_key],
                        raw_external_id=node.get("raw_external_id"),
                        pct_chg=node.get("pct_chg"),
                        description=node.get("description"),
                        created_at=now,
                    )
                    session.add(db_node)
                    session.flush()
                    id_map[node["external_id"]] = db_node.id
                    node_count += 1
                    insert_children(node["external_id"])

            nodes_before = node_count
            insert_children(page_root["external_id"])

            # 股票只允许挂在叶子节点。
            parent_keys = {node.get("parent_external_id") for node in nodes}
            stocks_by_theme: dict[str, list[dict]] = defaultdict(list)
            for stock in payload["stocks"]:
                theme_key = stock.get("theme_external_id")
                if theme_key not in id_map:
                    raise ValueError(f"{path.name}: 股票 {stock.get('stock_code')} 找不到题材 {theme_key}")
                if theme_key in parent_keys:
                    raise ValueError(
                        f"{path.name}: 股票 {stock.get('stock_code')} 挂在非叶子题材 {theme_key} 下"
                    )
                stocks_by_theme[theme_key].append(stock)

            seen: set[tuple[int, str]] = set()
            stocks_before = stock_count
            for theme_key, rows in stocks_by_theme.items():
                theme_id = id_map[theme_key]
                for stock in rows:
                    code = stock.get("stock_code") or ""
                    canonical = to_canonical_code(code) or code
                    if not re.fullmatch(r"(sh|sz|bj)\d{6}", canonical):
                        raise ValueError(f"{path.name}: 股票代码不合法 {code!r}")
                    key = (theme_id, canonical)
                    if key in seen:
                        continue
                    seen.add(key)
                    session.add(
                        ThemeNodeStock(
                            theme_id=theme_id,
                            stock_code=canonical,
                            stock_name=stock.get("stock_name"),
                            pct_chg=stock.get("pct_chg"),
                            market_cap_yi=stock.get("market_cap_yi"),
                            reason=stock.get("reason"),
                            created_at=now,
                        )
                    )
                    stock_count += 1

            if args.dry_run:
                print(
                    f"  [{index + 1}] root_id={root.id} {root_name} | "
                    f"子节点 {node_count - nodes_before} | 股票 {stock_count - stocks_before}"
                )

            if (index + 1) % 20 == 0:
                print(f"  进度 {index + 1}/{len(files)}，根 {root_count}，节点 {node_count}，股票 {stock_count}")
                session.flush()

        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    print(
        f"\n完成：根题材 {root_count}，题材节点 {node_count}，股票关系 {stock_count}"
    )
    if args.dry_run:
        print("dry-run：未连接 MySQL、未写数据库")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001
        print(f"导入失败：{type(error).__name__}: {error}")
        sys.exit(1)
