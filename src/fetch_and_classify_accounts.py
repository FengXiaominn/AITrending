from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from html import unescape
from pathlib import Path
import random
import re
import time
from typing import Optional
from urllib.parse import urljoin

import requests


ROOT = Path(__file__).resolve().parents[1]
INPUT_CSV = Path("/Users/xiaominfeng/Downloads/wechat_public_accounts_cleaned.csv")
OUTPUT_DIR = ROOT / "data"
OUTPUT_CSV = OUTPUT_DIR / "wechat_accounts_latest_articles_classified.csv"
OUTPUT_MD = OUTPUT_DIR / "wechat_accounts_latest_articles_classified.md"
REQUESTED_FORMAT_CSV = OUTPUT_DIR / "wechat_accounts_articles_requested_format.csv"
REQUESTED_FORMAT_MD = OUTPUT_DIR / "wechat_accounts_articles_requested_format.md"


@dataclass
class Result:
    account: str
    title: str
    summary: str
    keywords: str
    category: str
    original_link: str
    published_at: str
    matched_source: str
    status: str
    note: str


def strip_tags(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value, flags=re.S)
    value = re.sub(r"<script.*?</script>", "", value, flags=re.S)
    value = re.sub(r"<.*?>", " ", value, flags=re.S)
    return re.sub(r"\s+", " ", unescape(value)).strip()


def parse_time(block: str) -> str:
    hit = re.search(r"timeConvert\('(\d+)'\)", block)
    if not hit:
        return ""
    ts = int(hit.group(1))
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def split_result_blocks(html: str) -> list[str]:
    start = html.find('<ul class="news-list"')
    if start < 0:
        return []
    end = html.find("</ul>", start)
    area = html[start:end] if end > start else html[start:]
    return re.findall(r'<li id="sogou_vr_11002601_box_\d+".*?</li>', area, flags=re.S)


def parse_block(block: str) -> dict[str, str]:
    title_hit = re.search(r"<h3>\s*<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>\s*</h3>", block, flags=re.S)
    summary_hit = re.search(r'<p class="txt-info"[^>]*>(.*?)</p>', block, flags=re.S)
    source_hit = re.search(r'<span class="all-time-y2">(.*?)</span>', block, flags=re.S)
    href = unescape(title_hit.group(1)) if title_hit else ""
    return {
        "title": strip_tags(title_hit.group(2)) if title_hit else "",
        "summary": strip_tags(summary_hit.group(1)) if summary_hit else "",
        "source": strip_tags(source_hit.group(1)) if source_hit else "",
        "link": urljoin("https://weixin.sogou.com/weixin", href) if href else "",
        "published_at": parse_time(block),
    }


def search_latest_article(account: str, session: requests.Session) -> Optional[dict[str, str]]:
    params = {"type": 2, "query": account, "ie": "utf8"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Referer": "https://weixin.sogou.com/",
    }
    resp = session.get("https://weixin.sogou.com/weixin", params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    if "antispider" in resp.url or "请输入验证码" in resp.text:
        raise RuntimeError("sogou antispider/captcha")

    items = [parse_block(block) for block in split_result_blocks(resp.text)]
    items = [item for item in items if item["title"]]
    if not items:
        return None

    exact = [item for item in items if item["source"] == account]
    candidates = exact or items
    candidates.sort(key=lambda x: x.get("published_at", ""), reverse=True)
    return candidates[0]


def extract_keywords(title: str, summary: str) -> str:
    text = f"{title} {summary}".lower()
    keyword_map = [
        ("AI芯片", ["ai芯片", "芯片", "gpu", "npu", "asic", "fpga", "hbm", "cpu", "半导体", "晶圆", "封装", "光刻", "算力卡"]),
        ("AI算法", ["算法", "模型", "大模型", "llm", "nlp", "cv", "transformer", "diffusion", "moe", "rag", "强化学习", "机器学习", "深度学习"]),
        ("AI Infra", ["infra", "基础设施", "云原生", "kubernetes", "k8s", "llmops", "mlops", "向量数据库", "推理服务", "训练平台", "算力平台", "gpu集群", "数据中心"]),
        ("其他AI相关", ["ai", "人工智能", "agent", "智能体", "copilot", "aigc", "生成式", "自动化", "机器人"]),
    ]
    hits: list[str] = []
    for _, words in keyword_map:
        for word in words:
            if word.lower() in text and word not in hits:
                hits.append(word)
    return "、".join(hits[:8])


def classify(title: str, summary: str) -> str:
    text = f"{title} {summary}".lower()
    ai_chip = ["ai芯片", "芯片", "gpu", "npu", "asic", "fpga", "hbm", "cpu", "半导体", "晶圆", "封装", "光刻", "算力卡"]
    ai_algo = ["算法", "模型", "大模型", "llm", "nlp", "cv", "transformer", "diffusion", "moe", "rag", "强化学习", "机器学习", "深度学习"]
    ai_infra = ["infra", "基础设施", "云原生", "kubernetes", "k8s", "llmops", "mlops", "向量数据库", "推理服务", "训练平台", "算力平台", "gpu集群", "数据中心"]
    ai_other = ["ai", "人工智能", "agent", "智能体", "copilot", "aigc", "生成式", "自动化", "机器人"]

    if any(k in text for k in ai_chip):
        return "AI芯片"
    if any(k in text for k in ai_infra):
        return "AI Infra"
    if any(k in text for k in ai_algo):
        return "AI算法"
    if any(k in text for k in ai_other):
        return "其他AI相关"
    return "AI不相关"


def load_accounts() -> list[str]:
    with INPUT_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    accounts: list[str] = []
    for row in rows[1:]:
        if row and row[0].strip():
            accounts.append(row[0].strip())
    return accounts


def load_existing_results() -> dict[str, Result]:
    if not OUTPUT_CSV.exists():
        return {}
    with OUTPUT_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    results: dict[str, Result] = {}
    for row in rows:
        account = row.get("account", "").strip()
        if not account:
            continue
        results[account] = Result(
            account=account,
            title=row.get("title", ""),
            summary=row.get("summary", ""),
            keywords=row.get("keywords", ""),
            category=row.get("category", "AI不相关"),
            original_link=row.get("original_link", ""),
            published_at=row.get("published_at", ""),
            matched_source=row.get("matched_source", ""),
            status=row.get("status", ""),
            note=row.get("note", ""),
        )
    return results


def write_outputs(results: list[Result]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = [asdict(r) for r in results]
    with OUTPUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    lines = ["# 公众号最近文章分类结果", ""]
    for item in results:
        lines.append(f"## {item.account}")
        lines.append(f"- 标题：{item.title or '未抓到'}")
        lines.append(f"- 摘要：{item.summary or '未抓到'}")
        lines.append(f"- 关键词：{item.keywords or '无'}")
        lines.append(f"- 分类：{item.category}")
        lines.append(f"- 原文链接：{item.original_link or '未抓到'}")
        lines.append(f"- 状态：{item.status}")
        if item.note:
            lines.append(f"- 备注：{item.note}")
        lines.append("")
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")

    requested_fields = ["account", "title", "summary", "keywords", "category", "original_link", "status", "note"]
    with REQUESTED_FORMAT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=requested_fields)
        writer.writeheader()
        for item in results:
            row = asdict(item)
            writer.writerow({field: row.get(field, "") for field in requested_fields})

    requested_lines = [
        "# 公众号文章整理结果",
        "",
        "| 公众号 | 标题 | 摘要 | 关键词 | 分类 | 原文链接 | 状态 |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in results:
        requested_lines.append(
            "| "
            + " | ".join(
                [
                    _escape_md_cell(item.account),
                    _escape_md_cell(item.title or "待重试"),
                    _escape_md_cell(item.summary or "待重试"),
                    _escape_md_cell(item.keywords or "无"),
                    _escape_md_cell(item.category),
                    _escape_md_cell(item.original_link or "待重试"),
                    _escape_md_cell(item.status),
                ]
            )
            + " |"
        )
    REQUESTED_FORMAT_MD.write_text("\n".join(requested_lines), encoding="utf-8")


def _escape_md_cell(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch latest WeChat articles and classify them.")
    parser.add_argument("--resume", action="store_true", help="保留已有 ok/not_found 结果，只补失败账号。")
    parser.add_argument("--only-error", action="store_true", help="只重试 status=error 的账号。")
    parser.add_argument("--include-not-found", action="store_true", help="同时重试 not_found 账号。")
    parser.add_argument("--limit", type=int, default=25, help="本批最多处理多少个待抓账号。")
    parser.add_argument("--sleep-min", type=float, default=8.0, help="每个账号之间最短等待秒数。")
    parser.add_argument("--sleep-max", type=float, default=20.0, help="每个账号之间最长等待秒数。")
    parser.add_argument("--stop-on-captcha", action="store_true", help="遇到验证码后停止本批，避免继续消耗请求。")
    return parser


def should_process(account: str, existing: dict[str, Result], args: argparse.Namespace) -> bool:
    previous = existing.get(account)
    if not args.resume and not args.only_error:
        return True
    if previous is None:
        return True
    if args.only_error:
        return previous.status == "error" or (args.include_not_found and previous.status == "not_found")
    if previous.status == "ok":
        return False
    if previous.status == "not_found" and not args.include_not_found:
        return False
    return True


def main() -> None:
    args = build_parser().parse_args()
    accounts = load_accounts()
    existing = load_existing_results() if (args.resume or args.only_error) else {}
    session = requests.Session()
    results_by_account: dict[str, Result] = dict(existing)
    pending = [account for account in accounts if should_process(account, existing, args)]
    if args.limit > 0:
        pending = pending[: args.limit]
    print(f"accounts: {len(accounts)}")
    print(f"pending this batch: {len(pending)}")

    captcha_seen = False
    for idx, account in enumerate(pending, start=1):
        print(f"[{idx}/{len(pending)}] {account}", flush=True)
        try:
            item = search_latest_article(account, session)
            if item is None:
                results_by_account[account] = Result(account, "", "", "", "AI不相关", "", "", "", "not_found", "搜狗微信搜索无结果")
                continue
            title = item["title"]
            summary = item["summary"]
            results_by_account[account] = Result(
                account=account,
                title=title,
                summary=summary,
                keywords=extract_keywords(title, summary),
                category=classify(title, summary),
                original_link=item["link"],
                published_at=item["published_at"],
                matched_source=item["source"],
                status="ok",
                note="" if item["source"] == account else f"未找到完全同名来源，采用搜索最匹配来源：{item['source']}",
            )
        except Exception as exc:
            note = str(exc)
            results_by_account[account] = Result(account, "", "", "", "AI不相关", "", "", "", "error", note)
            if "antispider" in note or "captcha" in note:
                captcha_seen = True
                if args.stop_on_captcha:
                    print("captcha detected, stop this batch.", flush=True)
                    break
        if idx < len(pending):
            time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    results = [results_by_account.get(account) for account in accounts]
    results = [r for r in results if r is not None]
    write_outputs(results)
    print(f"saved: {OUTPUT_CSV}")
    print(f"saved: {OUTPUT_MD}")
    print(f"saved: {REQUESTED_FORMAT_CSV}")
    print(f"saved: {REQUESTED_FORMAT_MD}")
    if captcha_seen:
        print("captcha was detected in this batch; wait longer before the next retry.")


if __name__ == "__main__":
    main()
