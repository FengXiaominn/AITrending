from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from wechat_accounts import wechat_accounts


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

SOURCE_FILES = [
    DATA_DIR / "wechat_accounts_latest_articles_classified.csv",
    DATA_DIR / "wechat_accounts_articles_requested_format.csv",
    DATA_DIR / "wechat_accounts_ok_152.csv",
    DATA_DIR / "articles_2026-04-29_to_2026-05-06.csv",
]

MP_LINKS_TXT = DATA_DIR / "wewe_rss_mp_article_links.txt"
SOGOU_LINKS_TXT = DATA_DIR / "wewe_rss_sogou_redirect_links_for_reference.txt"
CANDIDATES_CSV = DATA_DIR / "wewe_rss_link_candidates.csv"
NEED_MP_CSV = DATA_DIR / "wewe_rss_accounts_need_mp_links.csv"
README_MD = DATA_DIR / "wewe_rss_links_readme.md"


@dataclass(frozen=True)
class Candidate:
    account: str
    title: str
    published_at: str
    link_type: str
    link: str
    source_file: str
    note: str


def normalize_link(value: str) -> str:
    return (value or "").strip().replace("&amp;", "&")


def link_type(link: str) -> str:
    host = urlparse(link).netloc.lower()
    path = urlparse(link).path.lower()
    if host == "mp.weixin.qq.com" and (path.startswith("/s/") or path == "/s" or path.startswith("/mp/")):
        return "mp_article"
    if host == "weixin.sogou.com" and path.startswith("/link"):
        return "sogou_redirect"
    if host.endswith("weixin.qq.com"):
        return "wechat_other"
    if link:
        return "external"
    return "empty"


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def collect_candidates() -> list[Candidate]:
    target_accounts = set(wechat_accounts)
    seen: set[tuple[str, str]] = set()
    candidates: list[Candidate] = []

    for source in SOURCE_FILES:
        for row in read_rows(source):
            account = (row.get("account") or "").strip()
            if account not in target_accounts:
                continue

            link = normalize_link(row.get("original_link") or row.get("url") or "")
            kind = link_type(link)
            if kind == "empty":
                continue

            key = (account, link)
            if key in seen:
                continue
            seen.add(key)

            note = ""
            if kind == "mp_article":
                note = "可直接粘贴到 WeWe RSS 的公众号源添加框"
            elif kind == "sogou_redirect":
                note = "搜狗跳转链接，不一定能被 WeWe RSS 接受；如果报错，需要打开后复制真实 mp.weixin.qq.com 分享链接"
            elif kind == "external":
                note = "外部转载链接，不能用于添加 WeWe RSS 公众号源"
            else:
                note = "微信域名链接，但不是标准文章分享链接，需人工验证"

            candidates.append(
                Candidate(
                    account=account,
                    title=(row.get("title") or "").strip(),
                    published_at=(row.get("published_at") or "").strip(),
                    link_type=kind,
                    link=link,
                    source_file=str(source.relative_to(ROOT)),
                    note=note,
                )
            )

    order = {account: index for index, account in enumerate(wechat_accounts)}
    candidates.sort(
        key=lambda item: (
            order.get(item.account, 10_000),
            {"mp_article": 0, "sogou_redirect": 1, "wechat_other": 2, "external": 3}.get(item.link_type, 9),
            item.published_at,
        )
    )
    return candidates


def write_lines(path: Path, links: list[str]) -> None:
    path.write_text("\n".join(links) + ("\n" if links else ""), encoding="utf-8")


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_need_mp_rows(candidates: list[Candidate]) -> list[dict[str, str]]:
    by_account: dict[str, list[Candidate]] = {}
    for item in candidates:
        by_account.setdefault(item.account, []).append(item)

    rows: list[dict[str, str]] = []
    for account in wechat_accounts:
        items = by_account.get(account, [])
        mp_items = [item for item in items if item.link_type == "mp_article"]
        sogou_items = [item for item in items if item.link_type == "sogou_redirect"]
        external_items = [item for item in items if item.link_type == "external"]
        best = (mp_items or sogou_items or external_items or [None])[0]

        if mp_items:
            status = "已有 mp 链接，可直接导入"
        elif sogou_items:
            status = "只有搜狗跳转链接，需解析/人工打开后复制 mp 链接"
        elif external_items:
            status = "只有外部转载链接，不能用于添加公众号源"
        else:
            status = "暂无文章链接，需要手动找任意一篇该公众号文章分享链接"

        rows.append(
            {
                "account": account,
                "status": status,
                "candidate_title": best.title if best else "",
                "candidate_published_at": best.published_at if best else "",
                "candidate_link_type": best.link_type if best else "",
                "candidate_link": best.link if best else "",
            }
        )
    return rows


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    candidates = collect_candidates()

    mp_links = []
    sogou_links = []
    seen_mp: set[str] = set()
    seen_sogou: set[str] = set()

    for item in candidates:
        if item.link_type == "mp_article" and item.link not in seen_mp:
            mp_links.append(item.link)
            seen_mp.add(item.link)
        if item.link_type == "sogou_redirect" and item.link not in seen_sogou:
            sogou_links.append(item.link)
            seen_sogou.add(item.link)

    write_lines(MP_LINKS_TXT, mp_links)
    write_lines(SOGOU_LINKS_TXT, sogou_links)

    write_csv(
        CANDIDATES_CSV,
        ["account", "title", "published_at", "link_type", "link", "source_file", "note"],
        [item.__dict__ for item in candidates],
    )

    need_rows = build_need_mp_rows(candidates)
    write_csv(
        NEED_MP_CSV,
        ["account", "status", "candidate_title", "candidate_published_at", "candidate_link_type", "candidate_link"],
        need_rows,
    )

    status_counts: dict[str, int] = {}
    for row in need_rows:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1

    README_MD.write_text(
        "\n".join(
            [
                "# WeWe RSS 公众号源链接整理",
                "",
                "## 文件说明",
                "",
                f"- `{MP_LINKS_TXT.name}`：标准 `mp.weixin.qq.com` 文章链接，一行一个。这个文件可直接复制到 WeWe RSS 的“添加公众号源”窗口。",
                f"- `{SOGOU_LINKS_TXT.name}`：搜狗微信跳转链接，仅作参考；WeWe RSS 通常不接受这类链接。",
                f"- `{CANDIDATES_CSV.name}`：所有候选链接明细。",
                f"- `{NEED_MP_CSV.name}`：每个公众号当前是否已有可用 mp 链接，以及缺口说明。",
                "",
                "## 当前统计",
                "",
                f"- 公众号总数：{len(wechat_accounts)}",
                f"- 可直接粘贴的 mp 链接数：{len(mp_links)}",
                f"- 搜狗跳转候选链接数：{len(sogou_links)}",
                "",
                "## 每个公众号状态",
                "",
                *[f"- {status}：{count}" for status, count in sorted(status_counts.items())],
                "",
                "## 重要提醒",
                "",
                "WeWe RSS 添加公众号源时需要真实公众号文章分享链接，通常形如 `https://mp.weixin.qq.com/s/...`。",
                "仅凭公众号中文名无法稳定生成这种链接；如果这里只有搜狗跳转链接，需要先打开跳转页并复制最终的微信文章链接。",
            ]
        ),
        encoding="utf-8",
    )

    print(f"accounts={len(wechat_accounts)}")
    print(f"candidates={len(candidates)}")
    print(f"mp_links={len(mp_links)}")
    print(f"sogou_redirect_links={len(sogou_links)}")
    print(f"need_mp_file={NEED_MP_CSV}")
    print(f"mp_links_file={MP_LINKS_TXT}")


if __name__ == "__main__":
    main()
