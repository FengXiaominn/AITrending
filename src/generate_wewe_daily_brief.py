from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
import re
import sqlite3


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DB_PATH = ROOT / "wewe-rss-data" / "wewe-rss.db"


@dataclass
class Article:
    source: str
    title: str
    summary: str
    keywords: str
    category: str
    original_link: str
    published_at: str


@dataclass
class Cluster:
    duplicate_count: int
    category: str
    title: str
    summary: str
    sources: str
    original_links: str
    published_times: str
    keywords: str
    duplicate_titles: str
    bold: str


def normalize_text(value: str) -> str:
    value = (value or "").lower()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value)


def classify(title: str) -> str:
    text = title.lower()
    ai_chip = [
        "ai芯片",
        "芯片",
        "gpu",
        "hbm",
        "半导体",
        "晶圆",
        "封装",
        "光刻",
        "台积电",
        "三星",
        "sk海力士",
        "存储",
        "算力卡",
        "英伟达",
        "nvidia",
        "asic",
        "fpga",
        "npu",
    ]
    ai_infra = [
        "ai infra",
        "infra",
        "数据中心",
        "算力租赁",
        "gpu集群",
        "云",
        "网络",
        "推理",
        "训练",
        "agent工程",
        "data agent",
        "kubernetes",
        "k8s",
        "llmops",
        "mlops",
    ]
    ai_algo = [
        "算法",
        "大模型",
        "模型",
        "llm",
        "rag",
        "deepseek",
        "chatgpt",
        "gemini",
        "cvpr",
        "机器学习",
        "深度学习",
        "nlp",
        "多模态",
        "视频理解",
    ]
    ai_other = ["ai", "人工智能", "agent", "智能体", "aigc", "生成式", "机器人", "自动驾驶"]

    if any(word in text for word in ai_chip):
        return "AI芯片"
    if any(word in text for word in ai_infra):
        return "AI Infra"
    if any(word in text for word in ai_algo):
        return "AI算法"
    if any(word in text for word in ai_other):
        return "其他AI相关"
    return "AI不相关"


def extract_keywords(title: str) -> str:
    keyword_candidates = [
        "AI芯片",
        "芯片",
        "GPU",
        "HBM",
        "半导体",
        "晶圆",
        "封装",
        "光刻",
        "台积电",
        "三星",
        "SK海力士",
        "英伟达",
        "算力",
        "算力租赁",
        "数据中心",
        "Agent",
        "大模型",
        "模型",
        "算法",
        "RAG",
        "DeepSeek",
        "ChatGPT",
        "Gemini",
        "CVPR",
        "多模态",
        "NLP",
        "机器人",
        "自动驾驶",
    ]
    text = title.lower()
    hits = []
    for word in keyword_candidates:
        if word.lower() in text and word not in hits:
            hits.append(word)
    return "、".join(hits[:8])


def make_summary(title: str, category: str, keywords: str) -> str:
    if keywords:
        return f"标题显示该文关注{category}方向，核心关键词包括：{keywords}。"
    if category != "AI不相关":
        return f"标题显示该文关注{category}方向。"
    return f"标题显示该文主题为：{title}"


def fetch_articles(day: str, db_path: Path) -> list[Article]:
    start = f"{day} 00:00:00"
    end = f"{day} 23:59:59"
    query = """
        select
            feeds.mp_name as source,
            articles.title as title,
            'https://mp.weixin.qq.com/s/' || articles.id as original_link,
            datetime(articles.publish_time, 'unixepoch', 'localtime') as published_at
        from articles
        join feeds on articles.mp_id = feeds.id
        where datetime(articles.publish_time, 'unixepoch', 'localtime') between ? and ?
        order by articles.publish_time desc, feeds.mp_name asc
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(query, (start, end)).fetchall()
    conn.close()

    articles = []
    for row in rows:
        title = row["title"] or ""
        category = classify(title)
        keywords = extract_keywords(title)
        articles.append(
            Article(
                source=row["source"] or "",
                title=title,
                summary=make_summary(title, category, keywords),
                keywords=keywords,
                category=category,
                original_link=row["original_link"] or "",
                published_at=row["published_at"] or "",
            )
        )
    return articles


def similarity(left: Article, right: Article) -> float:
    a = normalize_text(left.title)
    b = normalize_text(right.title)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def cluster_articles(articles: list[Article], threshold: float) -> list[Cluster]:
    groups: list[list[Article]] = []
    for article in articles:
        for group in groups:
            if similarity(article, group[0]) >= threshold:
                group.append(article)
                break
        else:
            groups.append([article])

    category_rank = {"AI芯片": 0, "AI Infra": 1, "AI算法": 2, "其他AI相关": 3, "AI不相关": 4}
    clusters = []
    for group in groups:
        group.sort(key=lambda item: item.published_at, reverse=True)
        head = group[0]
        title = f"**{head.title}**" if len(group) > 1 else head.title
        all_keywords = []
        for item in group:
            for keyword in item.keywords.split("、"):
                if keyword and keyword not in all_keywords:
                    all_keywords.append(keyword)
        clusters.append(
            Cluster(
                duplicate_count=len(group),
                category=head.category,
                title=title,
                summary=head.summary,
                sources="；".join(item.source for item in group),
                original_links="；".join(item.original_link for item in group),
                published_times="；".join(item.published_at for item in group),
                keywords="、".join(all_keywords[:10]),
                duplicate_titles="；".join(item.title for item in group),
                bold="yes" if len(group) > 1 else "no",
            )
        )

    clusters.sort(key=lambda item: (-item.duplicate_count, category_rank.get(item.category, 9), item.title))
    return clusters


def write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = list(rows[0].keys()) if rows else []
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def escape_md(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def write_brief(path: Path, articles: list[Article], clusters: list[Cluster], day: str) -> None:
    category_counts: dict[str, int] = {}
    for article in articles:
        category_counts[article.category] = category_counts.get(article.category, 0) + 1

    lines = [
        f"# {day} 公众号情报简报",
        "",
        "## MVP 功能",
        "",
        "本 MVP 从 WeWe RSS 已订阅的公众号源中自动读取指定日期文章，生成文章表，并按 AI芯片、AI算法、AI Infra、其他AI相关、AI不相关进行分类；随后按标题相似度做聚合去重，将重复度高的内容排在前面并加粗。",
        "",
        "## 今日概览",
        "",
        f"- 订阅源文章数：{len(articles)}",
        f"- 聚合后主题数：{len(clusters)}",
        f"- 重复主题数：{sum(1 for item in clusters if item.duplicate_count > 1)}",
    ]
    for category in ["AI芯片", "AI Infra", "AI算法", "其他AI相关", "AI不相关"]:
        lines.append(f"- {category}：{category_counts.get(category, 0)}")

    lines.extend(
        [
            "",
            "## 聚合去重结果",
            "",
            "| 重复数 | 分类 | 标题 | 摘要 | 公众号 | 原文链接 | 发布时间 |",
            "|---:|---|---|---|---|---|---|",
        ]
    )
    for row in clusters:
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_md(row.duplicate_count),
                    escape_md(row.category),
                    escape_md(row.title),
                    escape_md(row.summary),
                    escape_md(row.sources),
                    escape_md(row.original_links),
                    escape_md(row.published_times),
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## 原始文章表",
            "",
            "| 发布时间 | 公众号 | 分类 | 标题 | 摘要 | 原文链接 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for article in articles:
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_md(article.published_at),
                    escape_md(article.source),
                    escape_md(article.category),
                    escape_md(article.title),
                    escape_md(article.summary),
                    escape_md(article.original_link),
                ]
            )
            + " |"
        )

    path.write_text("\n".join(lines), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate daily brief from local WeWe RSS SQLite data.")
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--similarity-threshold", type=float, default=0.82)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    articles = fetch_articles(args.date, args.db)
    clusters = cluster_articles(articles, args.similarity_threshold)

    stem = f"wewe_daily_brief_{args.date}"
    raw_csv = DATA_DIR / f"{stem}_raw.csv"
    cluster_csv = DATA_DIR / f"{stem}_clustered.csv"
    brief_md = DATA_DIR / f"{stem}.md"

    write_csv(raw_csv, [asdict(article) for article in articles], list(Article.__dataclass_fields__.keys()))
    write_csv(cluster_csv, [asdict(cluster) for cluster in clusters], list(Cluster.__dataclass_fields__.keys()))
    write_brief(brief_md, articles, clusters, args.date)

    category_counts: dict[str, int] = {}
    for article in articles:
        category_counts[article.category] = category_counts.get(article.category, 0) + 1

    print(f"date={args.date}")
    print(f"articles={len(articles)}")
    print(f"clusters={len(clusters)}")
    print(f"duplicates={sum(1 for item in clusters if item.duplicate_count > 1)}")
    for category in ["AI芯片", "AI Infra", "AI算法", "其他AI相关", "AI不相关"]:
        print(f"{category}={category_counts.get(category, 0)}")
    print(f"raw_csv={raw_csv}")
    print(f"cluster_csv={cluster_csv}")
    print(f"brief_md={brief_md}")


if __name__ == "__main__":
    main()
