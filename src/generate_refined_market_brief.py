from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


@dataclass
class RefinedArticle:
    section: str
    stage: str
    topic: str
    source: str
    title: str
    summary: str
    original_category: str
    original_link: str
    published_at: str


def contains_any(text: str, words: list[str]) -> bool:
    low = text.lower()
    return any(word.lower() in low for word in words)


def classify_refined(row: dict[str, str]) -> tuple[str, str, str]:
    title = row.get("title", "")
    source = row.get("source", "")
    original_category = row.get("category", "")
    text = f"{title} {source}"

    event_report_words = [
        "会议",
        "论坛",
        "报告",
        "白皮书",
        "活动",
        "大会",
        "研讨会",
        "培训",
        "课程",
        "招募",
        "邀请报告",
        "财报",
        "光博会",
        "更新议题",
    ]
    if contains_any(text, event_report_words):
        return "会议/报告/活动资讯", "会议/报告/活动/课程", "会议、报告、白皮书、活动与课程"

    optical_words = [
        "光互连",
        "光连接",
        "光模块",
        "光通信",
        "光收发器",
        "lumentum",
        "康宁",
        "硅光",
        "光子",
        "photonics",
        "光电子",
        "光博会",
        "光计算",
    ]
    if contains_any(text, optical_words):
        return "光互连/光计算/光模块", "光通信与光互连", "光互连/光模块/光子技术"

    upstream_words = [
        "芯片",
        "gpu",
        "cpu",
        "xpu",
        "hbm",
        "存储",
        "半导体",
        "晶圆",
        "封装",
        "光刻",
        "台积电",
        "三星",
        "sk海力士",
        "英伟达",
        "amd",
        "arm",
        "覆铜板",
        "材料",
        "硬件仿真",
    ]
    infra_words = [
        "算力",
        "算力租赁",
        "数据中心",
        "服务器",
        "网络",
        "noetl",
        "data agent",
        "gpu集群",
        "推理",
        "训练",
        "云",
    ]
    downstream_words = [
        "agent",
        "自动驾驶",
        "机器人",
        "claude",
        "xai",
        "ai用户",
        "ai监管",
        "ai赋能",
        "ai互联",
        "顶会",
    ]
    model_words = [
        "模型",
        "算法",
        "多模态",
        "llada",
        "rag",
        "deepseek",
        "chatgpt",
        "gemini",
        "cvpr",
        "机器学习",
        "深度学习",
        "sam",
        "falcon",
        "3d高斯",
    ]

    if contains_any(text, upstream_words):
        return "AI产业链", "上游：芯片/存储/制造/材料", "芯片、半导体、存储、制造与材料"
    if contains_any(text, infra_words):
        return "AI产业链", "中游：算力基础设施/服务器/数据中心", "算力、服务器、数据中心与工程基础设施"
    if contains_any(text, downstream_words):
        return "AI产业链", "下游：AI应用/Agent/机器人/自动驾驶", "Agent、行业应用、机器人与自动驾驶"
    if contains_any(text, model_words):
        return "AI产业链", "模型层：算法/大模型/多模态", "模型、算法与多模态能力"
    if original_category in {"AI芯片", "AI Infra", "AI算法", "其他AI相关"}:
        return "AI产业链", "待细分：AI相关", "AI相关但需人工复核"
    return "其他", "其他", "暂未归入重点观察主题"


def build_summary(row: dict[str, str], section: str, stage: str, topic: str) -> str:
    title = row.get("title", "")
    if section == "AI产业链":
        return f"产业链位置：{stage}；关注点：{topic}。"
    if section == "光互连/光计算/光模块":
        return "从原始文章中提取出的光通信、光模块、光互连或光子技术相关线索。"
    if section == "会议/报告/活动资讯":
        return "会议、报告、白皮书、活动、课程或招募类资讯，单独放入资料/活动池。"
    return f"暂归为其他：{title}"


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def build_refined(rows: list[dict[str, str]]) -> list[RefinedArticle]:
    refined: list[RefinedArticle] = []
    for row in rows:
        section, stage, topic = classify_refined(row)
        refined.append(
            RefinedArticle(
                section=section,
                stage=stage,
                topic=topic,
                source=row.get("source", ""),
                title=row.get("title", ""),
                summary=build_summary(row, section, stage, topic),
                original_category=row.get("category", ""),
                original_link=row.get("original_link", ""),
                published_at=row.get("published_at", ""),
            )
        )
    order = {
        "AI产业链": 0,
        "光互连/光计算/光模块": 1,
        "会议/报告/活动资讯": 2,
        "其他": 3,
    }
    stage_order = {
        "上游：芯片/存储/制造/材料": 0,
        "中游：算力基础设施/服务器/数据中心": 1,
        "模型层：算法/大模型/多模态": 2,
        "下游：AI应用/Agent/机器人/自动驾驶": 3,
        "待细分：AI相关": 4,
        "光通信与光互连": 5,
        "会议/报告/活动/课程": 6,
        "其他": 9,
    }
    refined.sort(key=lambda item: (order.get(item.section, 9), stage_order.get(item.stage, 9), item.published_at, item.title))
    return refined


def escape_md(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def write_csv(path: Path, rows: list[RefinedArticle]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(RefinedArticle.__dataclass_fields__.keys()))
        writer.writeheader()
        writer.writerows(row.__dict__ for row in rows)


def write_markdown(path: Path, rows: list[RefinedArticle], day: str) -> None:
    section_counts: dict[str, int] = {}
    stage_counts: dict[str, int] = {}
    for row in rows:
        section_counts[row.section] = section_counts.get(row.section, 0) + 1
        if row.section == "AI产业链":
            stage_counts[row.stage] = stage_counts.get(row.stage, 0) + 1

    lines = [
        f"# {day} AI 产业链情报整理",
        "",
        "## 快速概览",
        "",
        f"- AI产业链：{section_counts.get('AI产业链', 0)} 条",
        f"- 光互连/光计算/光模块：{section_counts.get('光互连/光计算/光模块', 0)} 条",
        f"- 会议/报告/活动资讯：{section_counts.get('会议/报告/活动资讯', 0)} 条",
        f"- 其他：{section_counts.get('其他', 0)} 条",
        "",
        "## AI产业链分布",
        "",
    ]
    for stage in [
        "上游：芯片/存储/制造/材料",
        "中游：算力基础设施/服务器/数据中心",
        "模型层：算法/大模型/多模态",
        "下游：AI应用/Agent/机器人/自动驾驶",
        "待细分：AI相关",
    ]:
        lines.append(f"- {stage}：{stage_counts.get(stage, 0)} 条")

    def add_table(title: str, filtered: list[RefinedArticle], include_stage: bool = True) -> None:
        lines.extend(["", f"## {title}", ""])
        if not filtered:
            lines.append("无。")
            return
        if include_stage:
            lines.append("| 产业链位置 | 主题 | 标题 | 来源 | 时间 | 链接 |")
            lines.append("|---|---|---|---|---|---|")
            for row in filtered:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            escape_md(row.stage),
                            escape_md(row.topic),
                            escape_md(row.title),
                            escape_md(row.source),
                            escape_md(row.published_at),
                            escape_md(row.original_link),
                        ]
                    )
                    + " |"
                )
        else:
            lines.append("| 主题 | 标题 | 来源 | 时间 | 链接 |")
            lines.append("|---|---|---|---|---|")
            for row in filtered:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            escape_md(row.topic),
                            escape_md(row.title),
                            escape_md(row.source),
                            escape_md(row.published_at),
                            escape_md(row.original_link),
                        ]
                    )
                    + " |"
                )

    ai_rows = [row for row in rows if row.section == "AI产业链"]
    optical_rows = [row for row in rows if row.section == "光互连/光计算/光模块"]
    event_rows = [row for row in rows if row.section == "会议/报告/活动资讯"]
    other_rows = [row for row in rows if row.section == "其他"]

    for stage in [
        "上游：芯片/存储/制造/材料",
        "中游：算力基础设施/服务器/数据中心",
        "模型层：算法/大模型/多模态",
        "下游：AI应用/Agent/机器人/自动驾驶",
        "待细分：AI相关",
    ]:
        add_table(stage, [row for row in ai_rows if row.stage == stage], include_stage=False)

    add_table("光互连/光计算/光模块观察池", optical_rows, include_stage=False)
    add_table("会议/报告/活动资讯", event_rows, include_stage=False)
    add_table("其他", other_rows, include_stage=False)

    path.write_text("\n".join(lines), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate a refined AI market brief from daily WeWe RSS raw CSV.")
    parser.add_argument("--date", default="2026-05-07")
    parser.add_argument("--input", type=Path, default=None)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    input_path = args.input or DATA_DIR / f"wewe_daily_brief_{args.date}_raw.csv"
    rows = load_rows(input_path)
    refined = build_refined(rows)

    out_csv = DATA_DIR / f"wewe_daily_brief_{args.date}_refined_market_view.csv"
    out_md = DATA_DIR / f"wewe_daily_brief_{args.date}_refined_market_view.md"
    write_csv(out_csv, refined)
    write_markdown(out_md, refined, args.date)

    print(f"input={input_path}")
    print(f"rows={len(refined)}")
    for section in ["AI产业链", "光互连/光计算/光模块", "会议/报告/活动资讯", "其他"]:
        print(f"{section}={sum(1 for row in refined if row.section == section)}")
    print(f"csv={out_csv}")
    print(f"md={out_md}")


if __name__ == "__main__":
    main()
