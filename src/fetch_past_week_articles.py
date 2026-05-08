from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from typing import Iterable

import requests


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
START_DATE = "2026-04-29"
END_DATE = "2026-05-06"


SEED_URLS = [
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30900/7",
    },
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30895/7",
    },
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30892/7",
    },
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30887/7",
    },
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30879/7",
    },
    {
        "account": "半导体产业纵横",
        "url": "https://www.icviews.cn/news/30827/7",
    },
    {
        "account": "半导体行业观察",
        "url": "https://news.pedaily.cn/202605/563432.shtml",
    },
    {
        "account": "半导体行业观察",
        "url": "https://news.pedaily.cn/202605/563418.shtml",
    },
]


@dataclass
class Article:
    account: str
    title: str
    published_at: str
    author: str
    source: str
    url: str
    summary: str
    content_preview: str
    fetched_at: str


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_name = tag.lower()
        if tag_name in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if tag_name == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.lower()
        if tag_name in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if tag_name == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        text = re.sub(r"\s+", " ", data).strip()
        if not text:
            return
        if self._in_title and not self.title:
            self.title = text
        self._parts.append(text)

    @property
    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._parts)).strip()


def fetch_html(url: str) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def first_match(patterns: Iterable[str], text: str) -> str:
    for pattern in patterns:
        hit = re.search(pattern, text, flags=re.S)
        if hit:
            return re.sub(r"\s+", " ", hit.group(1)).strip()
    return ""


def strip_tags(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return parser.text


def parse_icviews(account: str, url: str, html: str) -> Article:
    parser = TextExtractor()
    parser.feed(html)
    title = first_match([r'<h1[^>]*>(.*?)</h1>', r"<title>(.*?)</title>"], html) or parser.title
    title = strip_tags(title)
    published_at = first_match([r"发布时间：<!-- -->\s*([^<]+)", r'"publishTime":"([^"]+)"'], html)
    author = first_match([r"作者：<!-- -->\s*([^<]+)", r'"author":"([^"]*)"'], html)
    source = first_match([r"来源：<!-- -->\s*([^<]+)", r'"source":"([^"]*)"'], html) or account
    summary = first_match([r'<meta name="description" content="([^"]*)"', r'"summary":"([^"]*)"'], html)
    content = strip_tags(html)
    return Article(
        account=account,
        title=title,
        published_at=published_at,
        author=author,
        source=source,
        url=url,
        summary=summary,
        content_preview=content[:1200],
        fetched_at=datetime.now().isoformat(timespec="seconds"),
    )


def parse_pedaily(account: str, url: str, html: str) -> Article:
    parser = TextExtractor()
    parser.feed(html)
    title = first_match([r"<h1[^>]*>(.*?)</h1>", r"<title>(.*?)</title>"], html) or parser.title
    title = strip_tags(title).replace("_投资界", "")
    text = parser.text
    published_at = first_match([r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})"], text)
    author = first_match([r"微信公众号：半导体行业观察([^ ]*)"], text)
    source = "微信公众号：半导体行业观察"
    summary = first_match([r"AI投资人解读 (.*?) 在"], text)[:220]
    return Article(
        account=account,
        title=title,
        published_at=published_at,
        author=author,
        source=source,
        url=url,
        summary=summary,
        content_preview=text[:1200],
        fetched_at=datetime.now().isoformat(timespec="seconds"),
    )


def parse_article(account: str, url: str, html: str) -> Article:
    if "icviews.cn" in url:
        return parse_icviews(account, url, html)
    if "pedaily.cn" in url:
        return parse_pedaily(account, url, html)
    parser = TextExtractor()
    parser.feed(html)
    return Article(
        account=account,
        title=parser.title or url,
        published_at="",
        author="",
        source=account,
        url=url,
        summary="",
        content_preview=parser.text[:1200],
        fetched_at=datetime.now().isoformat(timespec="seconds"),
    )


def write_outputs(articles: list[Article]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"articles_{START_DATE}_to_{END_DATE}"
    json_path = DATA_DIR / f"{stem}.json"
    csv_path = DATA_DIR / f"{stem}.csv"
    md_path = DATA_DIR / f"{stem}.md"

    rows = [asdict(article) for article in articles]
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    lines = [f"# 公众号文章抓取结果（{START_DATE} 至 {END_DATE}）", ""]
    for article in articles:
        lines.append(f"## {article.title}")
        lines.append(f"- 公众号：{article.account}")
        lines.append(f"- 时间：{article.published_at or '未识别'}")
        lines.append(f"- 作者：{article.author or '未识别'}")
        lines.append(f"- 来源：{article.source}")
        lines.append(f"- 链接：{article.url}")
        if article.summary:
            lines.append(f"- 摘要：{article.summary}")
        lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"saved {len(articles)} articles")
    print(json_path)
    print(csv_path)
    print(md_path)


def main() -> None:
    articles: list[Article] = []
    for item in SEED_URLS:
        url = item["url"]
        account = item["account"]
        print(f"fetching {account}: {url}")
        html = fetch_html(url)
        articles.append(parse_article(account, url, html))
    articles.sort(key=lambda x: (x.account, x.published_at), reverse=True)
    write_outputs(articles)


if __name__ == "__main__":
    main()
