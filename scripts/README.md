# scripts 目录说明

所有脚本都从**项目根目录**运行，使用项目虚拟环境：

```powershell
cd C:\Users\ycx\PycharmProjects\PythonProject
.\.venv\Scripts\python.exe scripts\<分类>\<脚本>.py
```

## 目录结构

| 目录 | 用途 |
|---|---|
| `breadth/` | 市场宽度历史回填、质量检查、单次调试 |
| `themes/` | 题材库同步、每日热门抓取、HTML 解析、落库查看 |
| `tools/` | 可选工具（HTTP 引擎需要的 Cookie 导出） |
| `tests/` | 历史测试脚本（AkShare 接口自检，平时不需要跑） |

## breadth/ 市场宽度

| 脚本 | 说明 |
|---|---|
| `backfill_breadth.py` | 回填历史市场宽度到 `market_breadth_daily` |
| `inspect_breadth.py` | 查看回填质量、覆盖率、抽样明细 |
| `debug_market_breadth.py` | 单次拉取实时宽度快照，便于断点调试 |

```powershell
# 回填 2024 年至今
.\.venv\Scripts\python.exe scripts\breadth\backfill_breadth.py --start 2024-01-01

# 查看质量
.\.venv\Scripts\python.exe scripts\breadth\inspect_breadth.py --bad-only
```

## themes/ 题材库

| 脚本 | 说明 |
|---|---|
| `tgb_browser_top10.py` | **每日推荐**：纯 DrissionPage 抓榜单前 N 个题材并局部落库 |
| `sync_tgb_themes.py` | 全量/样本同步（Browser 或 HTTP 引擎） |
| `parse_tgb_detail_html.py` | 解析已保存的淘股吧题材详情 HTML |
| `parse_theme_site_html.py` | 解析 111.170.164.89 题材详情 HTML，写入独立表 `theme_ext_*`（旧方案） |
| `import_theme_mysql.py` | 从已保存的 198 个 HTML 导入新题材库到 MySQL（`theme_node` / `theme_node_stock`） |
| `inspect_themes.py` | 查看题材、成分股、股票反查题材 |

```powershell
# 每天开盘后：抓前 10 个热门题材并落库
.\.venv\Scripts\python.exe scripts\themes\tgb_browser_top10.py --save-db

# 全量同步（首次或需要重建时）
.\.venv\Scripts\python.exe scripts\themes\sync_tgb_themes.py --engine browser --fresh

# 查看
.\.venv\Scripts\python.exe scripts\themes\inspect_themes.py --theme 290
.\.venv\Scripts\python.exe scripts\themes\inspect_themes.py --stock sz002139
```

## tools/ 可选工具

| 脚本 | 说明 |
|---|---|
| `tgb_probe_session.py` | 登录并导出 Cookie 到 `.secrets/tgb_cookies.json`，只有使用 `--engine http` 时才需要 |
| `probe_theme_site.py` | 探测另一个题材站点的页面结构：纯 DrissionPage 打开一次，打印标题/表格/列表/可见文本并保存 HTML/截图 |
| `check_mysql.py` | 验证 MySQL 连接：确保 `market_data` 库存在，打印版本/字符集/时区，不建表 |
| `init_theme_mysql.py` | 在 MySQL 中创建新题材库表 `theme_node` / `theme_node_stock`（不自动建表于应用启动） |
| `click_theme_list.py` | 点击左侧指定题材，保存点击后的 HTML/截图 |
| `click_top_themes.py` | 依次点击左侧根题材（前 N 个或 `--all` 全部），自动滚动、断点续跑，解析并批量写入 `theme_ext_*` |

## tests/ 历史测试

| 脚本 | 说明 |
|---|---|
| `testAkshare.py` | 打印 AkShare 期权价值分析接口原始返回 |
| `test_akshare_sse_etf_shares.py` | 检查 AkShare 上交所 ETF 份额接口 |

## 相关模块

- `app/services/browser_fetcher.py`：可复用的 DrissionPage 浏览器抓取层
- `app/services/tgb_page_parser.py`：题材详情页解析
- `app/services/theme_site_parser.py`：另一个题材站点（111.170.164.89）解析与 `theme_ext_*` 落库
- `app/services/theme_service.py`：题材库落库与查询
- `app/services/breadth_history_service.py`：市场宽度回填
- `docs/browser-crawler.md`：浏览器抓取层使用说明
