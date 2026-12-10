"""
基于 eltdx 的盘后全市场截面统计
输出：涨跌家数、涨跌成交量（股/手）、涨跌成交额、阿姆氏指标（TRIN）
"""

from dataclasses import asdict
import pandas as pd
from eltdx import TdxClient


def fetch_all_snapshots(client: TdxClient) -> pd.DataFrame:
    """获取全市场 A 股盘后快照，返回结构化 DataFrame。"""
    codes = [item.full_code for item in client.codes.all_a_shares()]
    print(f"全市场 A 股代码数：{len(codes)}")

    # get_snapshots 内置分批，默认 batch_size=80，自动分发到连接池
    snapshots = client.quotes.get_snapshots(codes)
    print(f"获取快照数：{len(snapshots)}")

    records = []
    for s in snapshots:
        row = asdict(s)
        records.append(row)
    return pd.DataFrame(records)


def compute_cross_section(df: pd.DataFrame) -> dict:
    """基于快照 DataFrame 计算盘后截面指标。"""
    # 剔除停牌或无效记录：total_hand 为 0 通常代表未交易
    df = df[df["total_hand"].fillna(0) > 0].copy()

    # 用 change_pct 区分涨跌；change_pct 是 eltdx 的派生字段
    df["direction"] = "flat"
    df.loc[df["change_pct"] > 0, "direction"] = "up"
    df.loc[df["change_pct"] < 0, "direction"] = "down"

    up = df[df["direction"] == "up"]
    down = df[df["direction"] == "down"]
    flat = df[df["direction"] == "flat"]

    # 成交量：total_hand 单位为手，转换为股
    up_vol_shares = up["total_hand"].sum() * 100
    down_vol_shares = down["total_hand"].sum() * 100

    # 成交额：amount 单位元，转换为亿元便于阅读
    up_amt_yi = up["amount"].sum() / 1e8
    down_amt_yi = down["amount"].sum() / 1e8

    # 阿姆氏指标（TRIN） = (上涨家数/下跌家数) / (上涨成交量/下跌成交量)
    trin = None
    if len(down) > 0 and down_vol_shares > 0:
        trin = (len(up) / len(down)) / (up_vol_shares / down_vol_shares)

    return {
        "上涨家数": len(up),
        "下跌家数": len(down),
        "平盘家数": len(flat),
        "上涨成交量_亿股": round(up_vol_shares / 1e8, 2),
        "下跌成交量_亿股": round(down_vol_shares / 1e8, 2),
        "上涨成交额_亿元": round(up_amt_yi, 2),
        "下跌成交额_亿元": round(down_amt_yi, 2),
        "阿姆氏指标_TRIN": round(trin, 4) if trin is not None else None,
    }


def main():
    with TdxClient(timeout=10, pool_size=4) as client:
        df = fetch_all_snapshots(client)

    result = compute_cross_section(df)

    print("\n===== 盘后行情截面 =====")
    for key, value in result.items():
        print(f"{key}: {value}")

    return result


if __name__ == "__main__":
    main()