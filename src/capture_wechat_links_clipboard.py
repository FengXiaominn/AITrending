from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from html import unescape
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlparse

import requests

from wechat_accounts import wechat_accounts


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DEFAULT_OUTPUT_CSV = DATA_DIR / "wechat_mp_links_manual_capture.csv"
DEFAULT_LINKS_TXT = DATA_DIR / "wechat_mp_links_for_wewe_rss.txt"
DEFAULT_STATUS_MD = DATA_DIR / "wechat_mp_links_manual_capture_status.md"
DEFAULT_UNMATCHED_CSV = DATA_DIR / "wechat_mp_links_unmatched.csv"

COMMANDS = {
    "/skip": "跳过当前公众号",
    "/quit": "保存并退出",
    "/retry": "重新复制当前公众号名称",
}


@dataclass
class CaptureRow:
    account: str
    article_share_link: str
    status: str
    captured_at: str
    note: str


@dataclass
class UnmatchedRow:
    article_share_link: str
    status: str
    captured_at: str
    inferred_account: str
    title: str
    note: str


def run_text_command(command: list[str], input_text: str | None = None) -> str:
    completed = subprocess.run(
        command,
        input=input_text.encode("utf-8") if input_text is not None else None,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(message)
    return completed.stdout.decode("utf-8", errors="replace")


def set_clipboard(value: str) -> None:
    run_text_command(["pbcopy"], input_text=value)


def get_clipboard() -> str:
    return run_text_command(["pbpaste"]).strip()


def notify(title: str, message: str) -> None:
    script = f'display notification "{escape_applescript(message)}" with title "{escape_applescript(title)}"'
    subprocess.run(["osascript", "-e", script], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def escape_applescript(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def normalize_mp_link(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""

    hit = re.search(r"https?://mp\.weixin\.qq\.com/[^\s\"'<>]+", value)
    if hit:
        value = hit.group(0)

    parsed = urlparse(value)
    if parsed.netloc.lower() != "mp.weixin.qq.com":
        return ""
    if not (parsed.path.startswith("/s/") or parsed.path == "/s" or parsed.path.startswith("/mp/")):
        return ""
    return parsed._replace(fragment="").geturl()


def decode_js_string(value: str) -> str:
    value = value or ""
    try:
        value = json.loads(f'"{value}"')
    except Exception:
        pass
    return unescape(value).strip()


def strip_tags(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value or "", flags=re.S)
    value = re.sub(r"<script.*?</script>", "", value, flags=re.S)
    value = re.sub(r"<.*?>", " ", value, flags=re.S)
    return re.sub(r"\s+", " ", unescape(value)).strip()


def infer_article_meta(link: str) -> tuple[str, str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Referer": "https://mp.weixin.qq.com/",
    }
    resp = requests.get(link, headers=headers, timeout=15)
    resp.raise_for_status()
    html = resp.text

    def first(patterns: list[str], js: bool = False) -> str:
        for pattern in patterns:
            hit = re.search(pattern, html, flags=re.S)
            if hit:
                value = hit.group(1)
                return decode_js_string(value) if js else strip_tags(value)
        return ""

    account = first(
        [
            r'var\s+nickname\s*=\s*"([^"]+)"',
            r'<strong\s+class="profile_nickname"[^>]*>(.*?)</strong>',
            r'nickname\s*:\s*"([^"]+)"',
        ],
        js=True,
    )
    title = first(
        [
            r'var\s+msg_title\s*=\s*"([^"]+)"',
            r'<meta\s+property="og:title"\s+content="([^"]+)"',
            r"<title>(.*?)</title>",
        ],
        js=True,
    )
    return account, title


def account_from_inferred_name(value: str) -> str:
    value = re.sub(r"\s+", " ", (value or "").strip())
    if not value:
        return ""
    exact = {account: account for account in wechat_accounts}
    if value in exact:
        return exact[value]
    lower_map = {account.lower(): account for account in wechat_accounts}
    if value.lower() in lower_map:
        return lower_map[value.lower()]
    for account in wechat_accounts:
        if value in account or account in value:
            return account
    return ""


def read_existing(path: Path) -> dict[str, CaptureRow]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    existing: dict[str, CaptureRow] = {}
    for row in rows:
        account = (row.get("account") or "").strip()
        if not account:
            continue
        existing[account] = CaptureRow(
            account=account,
            article_share_link=row.get("article_share_link", ""),
            status=row.get("status", ""),
            captured_at=row.get("captured_at", ""),
            note=row.get("note", ""),
        )
    return existing


def read_unmatched(path: Path) -> list[UnmatchedRow]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [
        UnmatchedRow(
            article_share_link=row.get("article_share_link", ""),
            status=row.get("status", ""),
            captured_at=row.get("captured_at", ""),
            inferred_account=row.get("inferred_account", ""),
            title=row.get("title", ""),
            note=row.get("note", ""),
        )
        for row in rows
        if row.get("article_share_link")
    ]


def write_unmatched(path: Path, rows: list[UnmatchedRow]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(UnmatchedRow.__dataclass_fields__.keys()))
        writer.writeheader()
        writer.writerows(row.__dict__ for row in rows)


def has_link(rows_by_account: dict[str, CaptureRow], unmatched_rows: list[UnmatchedRow], link: str) -> bool:
    for row in rows_by_account.values():
        if normalize_mp_link(row.article_share_link) == link:
            return True
    return any(normalize_mp_link(row.article_share_link) == link for row in unmatched_rows)


def write_outputs(
    path: Path,
    links_txt: Path,
    status_md: Path,
    rows_by_account: dict[str, CaptureRow],
    unmatched_csv: Path = DEFAULT_UNMATCHED_CSV,
    unmatched_rows: list[UnmatchedRow] | None = None,
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if unmatched_rows is None:
        unmatched_rows = read_unmatched(unmatched_csv)

    ordered_rows = [
        rows_by_account.get(
            account,
            CaptureRow(account=account, article_share_link="", status="pending", captured_at="", note=""),
        )
        for account in wechat_accounts
    ]

    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(CaptureRow.__dataclass_fields__.keys()))
        writer.writeheader()
        writer.writerows(row.__dict__ for row in ordered_rows)

    links = []
    seen = set()
    for row in ordered_rows:
        link = normalize_mp_link(row.article_share_link)
        if row.status == "ok" and link and link not in seen:
            links.append(link)
            seen.add(link)
    for row in unmatched_rows:
        link = normalize_mp_link(row.article_share_link)
        if row.status == "ok" and link and link not in seen:
            links.append(link)
            seen.add(link)
    links_txt.write_text("\n".join(links) + ("\n" if links else ""), encoding="utf-8")
    write_unmatched(unmatched_csv, unmatched_rows)

    ok = sum(1 for row in ordered_rows if row.status == "ok")
    skipped = sum(1 for row in ordered_rows if row.status == "skipped")
    pending = sum(1 for row in ordered_rows if row.status == "pending")
    unmatched_ok = sum(1 for row in unmatched_rows if row.status == "ok")
    lines = [
        "# 微信公众号文章分享链接采集状态",
        "",
        f"- 总公众号数：{len(ordered_rows)}",
        f"- 已采集：{ok}",
        f"- 已跳过：{skipped}",
        f"- 待处理：{pending}",
        f"- 未匹配但已保存链接：{unmatched_ok}",
        "",
        "| 公众号 | 状态 | 链接 | 时间 | 备注 |",
        "|---|---|---|---|---|",
    ]
    for row in ordered_rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_md(row.account),
                    escape_md(row.status),
                    escape_md(row.article_share_link),
                    escape_md(row.captured_at),
                    escape_md(row.note),
                ]
            )
            + " |"
        )
    if unmatched_rows:
        lines.extend(
            [
                "",
                "## 未匹配链接",
                "",
                "| 链接 | 推断公众号 | 标题 | 时间 | 备注 |",
                "|---|---|---|---|---|",
            ]
        )
        for row in unmatched_rows:
            lines.append(
                "| "
                + " | ".join(
                    [
                        escape_md(row.article_share_link),
                        escape_md(row.inferred_account),
                        escape_md(row.title),
                        escape_md(row.captured_at),
                        escape_md(row.note),
                    ]
                )
                + " |"
            )
    status_md.write_text("\n".join(lines), encoding="utf-8")


def escape_md(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def pending_accounts(rows_by_account: dict[str, CaptureRow], resume: bool) -> list[str]:
    if not resume:
        return list(wechat_accounts)
    pending = []
    for account in wechat_accounts:
        row = rows_by_account.get(account)
        if row and row.status == "ok" and normalize_mp_link(row.article_share_link):
            continue
        pending.append(account)
    return pending


def find_account(value: str) -> str:
    normalized = re.sub(r"\s+", " ", (value or "").strip())
    if not normalized:
        return ""

    exact = {account: account for account in wechat_accounts}
    if normalized in exact:
        return exact[normalized]

    lower_map = {account.lower(): account for account in wechat_accounts}
    return lower_map.get(normalized.lower(), "")


def run_manual_account_mode(args: argparse.Namespace) -> None:
    rows_by_account = read_existing(args.output)
    unmatched_rows = read_unmatched(args.unmatched_csv)
    write_outputs(args.output, args.links_txt, args.status_md, rows_by_account, args.unmatched_csv, unmatched_rows)

    current_account = ""
    last_seen = ""
    print("手动公众号名模式已启动。", flush=True)
    print("操作方式：你先复制公众号名，再复制该公众号任意一篇文章的分享链接；脚本只负责监听并保存。", flush=True)
    print("如果直接复制文章链接，脚本会尝试从文章页推断公众号名；推断失败也会先保存到未匹配链接。", flush=True)
    print("剪贴板指令：/skip 跳过当前公众号；/quit 保存并退出。", flush=True)

    while True:
        time.sleep(args.poll_interval)
        try:
            value = get_clipboard()
        except Exception as exc:
            print(f"读取剪贴板失败：{exc}", flush=True)
            continue

        if not value or value == last_seen:
            continue
        last_seen = value
        command = value.strip().lower()

        if command == "/quit":
            write_outputs(args.output, args.links_txt, args.status_md, rows_by_account, args.unmatched_csv, unmatched_rows)
            print("收到 /quit，已保存并退出。", flush=True)
            return

        if command == "/skip":
            if not current_account:
                print("收到 /skip，但当前还没有识别到公众号名。", flush=True)
                continue
            rows_by_account[current_account] = CaptureRow(
                account=current_account,
                article_share_link="",
                status="skipped",
                captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                note="用户通过剪贴板指令跳过",
            )
            write_outputs(args.output, args.links_txt, args.status_md, rows_by_account, args.unmatched_csv, unmatched_rows)
            print(f"已跳过：{current_account}", flush=True)
            current_account = ""
            continue

        account = find_account(value)
        if account:
            current_account = account
            previous = rows_by_account.get(account)
            if previous and previous.status == "ok":
                print(f"已识别公众号：{account}（已有链接，复制新链接将覆盖旧值）", flush=True)
            else:
                print(f"已识别公众号：{account}。请复制该公众号任意一篇文章的分享链接。", flush=True)
            continue

        link = normalize_mp_link(value)
        if link:
            note = ""
            if has_link(rows_by_account, unmatched_rows, link):
                print(f"检测到已保存过的链接，忽略重复：{link}", flush=True)
                continue
            if not current_account:
                inferred_name = ""
                inferred_account = ""
                title = ""
                note = "未先复制公众号名，已保存为未匹配链接"
                try:
                    inferred_name, title = infer_article_meta(link)
                    inferred_account = account_from_inferred_name(inferred_name)
                    if inferred_account:
                        current_account = inferred_account
                        note = f"从文章页推断公众号名：{inferred_name}"
                    elif inferred_name:
                        note = f"从文章页读到公众号名但未匹配名单：{inferred_name}"
                except Exception as exc:
                    note = f"未先复制公众号名；自动读取文章页失败：{exc}"

                if not current_account:
                    unmatched_rows.append(
                        UnmatchedRow(
                            article_share_link=link,
                            status="ok",
                            captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            inferred_account=inferred_name,
                            title=title,
                            note=note,
                        )
                    )
                    write_outputs(args.output, args.links_txt, args.status_md, rows_by_account, args.unmatched_csv, unmatched_rows)
                    print(f"已保存未匹配链接：{link}", flush=True)
                    continue

            rows_by_account[current_account] = CaptureRow(
                account=current_account,
                article_share_link=link,
                status="ok",
                captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                note=note,
            )
            write_outputs(args.output, args.links_txt, args.status_md, rows_by_account, args.unmatched_csv, unmatched_rows)
            print(f"已保存：{current_account} -> {link}", flush=True)
            if not args.no_notify:
                notify("已保存公众号链接", current_account)
            current_account = ""
            continue

        print("检测到剪贴板变化，但既不是名单内公众号名，也不是 mp.weixin.qq.com 文章链接。", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="半自动采集微信公众号文章分享链接：复制公众号名，监听剪贴板里的 mp.weixin.qq.com 链接。")
    parser.add_argument("--offset", type=int, default=0, help="从待处理列表第几个开始，0 表示第一个。")
    parser.add_argument("--limit", type=int, default=0, help="本次最多处理多少个待处理公众号；0 表示不限。")
    parser.add_argument("--poll-interval", type=float, default=0.8, help="剪贴板轮询间隔秒数。")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--links-txt", type=Path, default=DEFAULT_LINKS_TXT)
    parser.add_argument("--status-md", type=Path, default=DEFAULT_STATUS_MD)
    parser.add_argument("--unmatched-csv", type=Path, default=DEFAULT_UNMATCHED_CSV)
    parser.add_argument("--manual-account", action="store_true", help="不自动复制公众号名；改为监听你手动复制的公众号名和后续文章链接。")
    parser.add_argument("--no-resume", action="store_true", help="不跳过已采集账号，从头处理。")
    parser.add_argument("--no-notify", action="store_true", help="不发送 macOS 通知。")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.manual_account:
        run_manual_account_mode(args)
        return

    rows_by_account = read_existing(args.output)
    todo = pending_accounts(rows_by_account, resume=not args.no_resume)
    todo = todo[args.offset :]
    if args.limit > 0:
        todo = todo[: args.limit]

    write_outputs(args.output, args.links_txt, args.status_md, rows_by_account)

    print("半自动采集已启动。", flush=True)
    print("操作方式：脚本会复制公众号名；你在微信里粘贴搜索，打开任意文章，复制文章分享链接。", flush=True)
    print("剪贴板指令：/skip 跳过；/retry 重复制当前公众号；/quit 保存并退出。", flush=True)
    print(f"本次待处理：{len(todo)} 个。", flush=True)

    for index, account in enumerate(todo, start=1):
        set_clipboard(account)
        if not args.no_notify:
            notify("公众号链接采集", f"{index}/{len(todo)} 已复制：{account}")
        print(f"\n[{index}/{len(todo)}] 已复制公众号名：{account}", flush=True)
        print("请在微信中粘贴搜索，打开任意一篇文章，然后复制文章分享链接。", flush=True)

        last_seen = account
        while True:
            time.sleep(args.poll_interval)
            try:
                value = get_clipboard()
            except Exception as exc:
                print(f"读取剪贴板失败：{exc}", flush=True)
                continue

            if not value or value == last_seen or value == account:
                continue
            last_seen = value
            command = value.strip().lower()

            if command == "/quit":
                write_outputs(args.output, args.links_txt, args.status_md, rows_by_account)
                print("收到 /quit，已保存并退出。", flush=True)
                return

            if command == "/retry":
                set_clipboard(account)
                last_seen = account
                print(f"已重新复制公众号名：{account}", flush=True)
                continue

            if command == "/skip":
                rows_by_account[account] = CaptureRow(
                    account=account,
                    article_share_link="",
                    status="skipped",
                    captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    note="用户通过剪贴板指令跳过",
                )
                write_outputs(args.output, args.links_txt, args.status_md, rows_by_account)
                print(f"已跳过：{account}", flush=True)
                break

            link = normalize_mp_link(value)
            if not link:
                print("检测到剪贴板变化，但不是 mp.weixin.qq.com 文章链接，继续等待。", flush=True)
                continue

            rows_by_account[account] = CaptureRow(
                account=account,
                article_share_link=link,
                status="ok",
                captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                note="",
            )
            write_outputs(args.output, args.links_txt, args.status_md, rows_by_account)
            print(f"已保存：{account} -> {link}", flush=True)
            if not args.no_notify:
                notify("已保存公众号链接", f"{account}")
            break

    write_outputs(args.output, args.links_txt, args.status_md, rows_by_account)
    print("\n本批处理完成，已保存结果。", flush=True)
    print(f"CSV：{args.output}", flush=True)
    print(f"WeWe RSS 链接清单：{args.links_txt}", flush=True)
    print(f"状态表：{args.status_md}", flush=True)


if __name__ == "__main__":
    main()
