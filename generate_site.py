from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
BASE_URL = "https://hanzo-genji233.github.io/haiou-english-podcast"
AUDIO_BASE_URL = os.environ.get("HAIOU_AUDIO_BASE_URL", "").rstrip("/") or BASE_URL
FEED_URL = f"{BASE_URL}/feed.xml"
COVER_URL = f"{BASE_URL}/cover.jpg"
XIAOYUZHOU_URL = "https://www.xiaoyuzhoufm.com/podcast/6b2db8f07f30cebd6b5b376f"
APPLE_PODCAST_URL = "https://podcasts.apple.com/cn/podcast/id6851909076"

FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="14" fill="#0d253f"/>'
    '<circle cx="32" cy="32" r="24" fill="none" stroke="#d49a4a" stroke-width="3"/>'
    '<path d="M8 36c9-1 16-6 21-14 3 6 6 9 10 11 5-8 11-12 17-13-2 7-7 13-14 17'
    '-5 3-10 3-15 2 3 4 7 6 12 7-9 4-19 1-25-10z" fill="#d49a4a"/>'
    '<circle cx="43" cy="25" r="2.2" fill="#0d253f"/>'
    '<path d="M45 25l7 2-7 1.5z" fill="#d49a4a"/>'
    '</svg>'
)
FAVICON_HREF = "data:image/svg+xml," + urllib.parse.quote(FAVICON_SVG, safe="")

SHOW_TITLE = "海鸥英语"
SHOW_SUBTITLE = "听热点，磨耳朵，用英文对谈聊透今天的新鲜事"
SHOW_DESC = (
    "欢迎来到《海鸥英语》！每期挑选一个你本来就想看的热门话题——消费商业、科技隐私、"
    "AI 前沿、生活争议——用 14–20 分钟地道美式双人英文对谈聊透背后逻辑，"
    "片尾附 3 个高频表达纯人声跟读与完整讲义。不背单词、不装老师，通勤路上轻松磨顺耳朵。"
    "片头与片尾配乐：City Sunshine (Kevin MacLeod / FreePD, CC0 1.0 Public Domain)。"
)
AUTHOR = "金金"
OWNER_EMAIL = "jimchen960@gmail.com"

ECHO_STRONG_PATTERNS = [
    re.compile(r"\bbefore we wrap\b"),
    re.compile(r"\bthree short phrases\b"),
    re.compile(r"\bpractice three\b"),
    re.compile(r"\brepeat after\b"),
    re.compile(r"\becho (?:it|them) (?:back )?out loud\b"),
    re.compile(r"\bsay it out loud\b"),
    re.compile(r"\becho-?practice\b"),
]

COMMON_CSS = """
    :root {
      --navy: #0d253f;
      --teal: #184e68;
      --cream: #faf6ef;
      --card: #ffffff;
      --gold: #d49a4a;
      --ink: #1b2a38;
      --muted: #5c6b78;
      --line: #e6dfd3;
      --soft-blue: #eef4f7;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
      background: var(--cream);
      color: var(--ink);
      line-height: 1.7;
      -webkit-font-smoothing: antialiased;
    }
    a { color: var(--teal); }
    .wrap {
      max-width: 860px;
      margin: 0 auto;
    }
    .chips {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 12px;
    }
    .chip-label {
      font-size: 12px;
      color: var(--muted);
      font-weight: 600;
    }
    .chip {
      font-size: 12px;
      padding: 3px 10px;
      border-radius: 999px;
      background: var(--soft-blue);
      color: var(--navy);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    footer {
      text-align: center;
      font-size: 12px;
      color: var(--muted);
      padding-top: 16px;
    }
"""


def audio_duration(path: Path) -> float:
    # 1. Zero-subprocess path (works on 226 Mac mini arm64 without ffprobe)
    try:
        from mutagen.mp3 import MP3

        return float(MP3(str(path)).info.length)
    except Exception:
        pass

    # 2. Fallback to ffprobe if available
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            text=True,
        ).strip()
        return float(out)

    # 3. Fallback to parsing ffmpeg stderr
    ffmpeg = shutil.which("ffmpeg") or str(Path.home() / ".local" / "bin" / "ffmpeg")
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if m:
        h, mn, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
        return h * 3600 + mn * 60 + s
    raise RuntimeError(f"Could not determine duration for {path}")


ffprobe_duration = audio_duration


def fmt_hms(sec: float) -> str:
    total = int(round(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    m = total // 60
    s = total % 60
    return f"{m:02d}:{s:02d}"


def fmt_human_dur(sec: float) -> str:
    total = int(round(sec))
    m = total // 60
    s = total % 60
    return f"{m} 分 {s:02d} 秒"


def fmt_rfc2822(iso_str: str) -> str:
    return email.utils.format_datetime(dt.datetime.fromisoformat(iso_str))


def audio_url_for(ep: dict) -> str:
    if ep.get("audio_url"):
        return str(ep["audio_url"])
    return f"{AUDIO_BASE_URL}/{ep['audio']}"


def html_audio_src(ep: dict, prefix: str = "") -> str:
    if ep.get("audio_url") or os.environ.get("HAIOU_AUDIO_BASE_URL"):
        return audio_url_for(ep)
    return f"{prefix}{ep['audio']}"


def notes_html_rel(ep: dict) -> str:
    return f"notes/{ep['slug']}.html"


def _parse_srt_ts(ts: str) -> float:
    h, m, rest = ts.strip().split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def extract_echo_start_s(ep: dict, srt_root: Path | None = None) -> float | None:
    if ep.get("echo_start_s") is not None:
        return float(ep["echo_start_s"])
    root = srt_root or ROOT
    srt_rel = ep.get("srt")
    if not srt_rel:
        return None
    srt_path = root / srt_rel
    if not srt_path.exists():
        return None
    raw = srt_path.read_text(encoding="utf-8", errors="ignore").strip()
    segs: list[tuple[float, float, str]] = []
    for block in re.split(r"\r?\n\r?\n", raw):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        t0_str, t1_str = lines[1].split("-->", 1)
        try:
            segs.append((_parse_srt_ts(t0_str), _parse_srt_ts(t1_str), " ".join(lines[2:])))
        except Exception:
            continue
    if not segs:
        return None
    total_s = segs[-1][1]
    search_from = max(0.0, total_s - 210.0)
    for st, _, txt in segs:
        if st < search_from:
            continue
        low = txt.lower()
        if any(pat.search(low) for pat in ECHO_STRONG_PATTERNS):
            return st
    return None


def _render_inline(text: str) -> str:
    """Escape raw HTML first, then safely render inline code, links, bold, italic."""
    code_stash: list[str] = []

    def stash_code(match: re.Match[str]) -> str:
        code_html = f"<code>{html.escape(match.group(1))}</code>"
        token = f"\x00CODE{len(code_stash)}\x00"
        code_stash.append(code_html)
        return token

    # Extract inline code spans before escaping so backtick content stays literal
    tmp = re.sub(r"`([^`]+)`", stash_code, text)
    escaped = html.escape(tmp)

    # Links [label](url) - allow https/http/mailto/relative only
    def repl_link(match: re.Match[str]) -> str:
        label = match.group(1)
        href = match.group(2).strip()
        if re.match(r"^(?:https?://|mailto:|/|\.\.?/)", href) or re.match(r"^[a-zA-Z0-9._#-]+$", href):
            is_ext = href.startswith("http://") or href.startswith("https://")
            extra = ' target="_blank" rel="noopener"' if is_ext else ""
            return f'<a href="{href}"{extra}>{label}</a>'
        return label

    escaped = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", repl_link, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", escaped)

    for idx, code_html in enumerate(code_stash):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", code_html)
    return escaped


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_sep(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = _split_table_row(stripped)
    return bool(cells) and all(bool(re.fullmatch(r":?-{2,}:?", c.replace(" ", ""))) for c in cells)


def render_markdown(md_text: str) -> str:
    """Zero-dependency Markdown -> HTML renderer tailored for 《海鸥英语》 study guides."""
    lines = (md_text or "").replace("\r\n", "\n").splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{_render_inline(hm.group(2).strip())}</h{lvl}>")
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,})", stripped):
            out.append("<hr>")
            i += 1
            continue

        # Markdown table
        if "|" in stripped and i + 1 < n and _is_table_sep(lines[i + 1]):
            headers = _split_table_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            thead = "".join(f"<th>{_render_inline(h)}</th>" for h in headers)
            tbody_rows = []
            for row in rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                tds = "".join(f"<td>{_render_inline(c)}</td>" for c in padded[: len(headers)])
                tbody_rows.append(f"<tr>{tds}</tr>")
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
                f'<tbody>{"".join(tbody_rows)}</tbody></table></div>'
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            out.append(f"<blockquote><p>{_render_inline(' '.join(bq_lines))}</p></blockquote>")
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items_html: list[str] = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                items_html.append(f"<li>{_render_inline(re.sub(r'^[-*]\s+', '', lines[i].strip()))}</li>")
                i += 1
            out.append(f"<ul>{''.join(items_html)}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items_html = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                items_html.append(f"<li>{_render_inline(re.sub(r'^\d+\.\s+', '', lines[i].strip()))}</li>")
                i += 1
            out.append(f"<ol>{''.join(items_html)}</ol>")
            continue

        # Paragraph
        para_lines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or re.match(r"^#{1,3}\s+", cur)
                or cur.startswith(">")
                or re.match(r"^[-*]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
                or ("|" in cur and i + 1 < n and _is_table_sep(lines[i + 1]))
            ):
                break
            para_lines.append(cur)
            i += 1
        out.append(f"<p>{_render_inline(' '.join(para_lines))}</p>")

    return "\n".join(out)


def build_notes_html(ep: dict, md_text: str) -> str:
    body_html = render_markdown(md_text)
    page_url = f"{BASE_URL}/{notes_html_rel(ep)}"
    date_short = ep["pub_date"][:10]
    mb = ep["bytes"] / (1024 * 1024)
    chips = "".join(f'<span class="chip">{html.escape(p)}</span>' for p in ep["phrases"])
    player_src = html_audio_src(ep, prefix="../")
    echo_s = ep.get("echo_start_s")
    echo_badge = (
        f'<span>跟读起点 {fmt_mmss(echo_s)}</span>' if echo_s is not None else ""
    )
    meta_desc = html.escape(ep["summary"][:160])
    page_title = html.escape(f"{ep['title']}｜学习讲义 · {SHOW_TITLE}")

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="{FAVICON_HREF}">
  <title>{page_title}</title>
  <meta name="description" content="{meta_desc}">
  <meta property="og:type" content="article">
  <meta property="og:title" content="{page_title}">
  <meta property="og:description" content="{meta_desc}">
  <meta property="og:image" content="{COVER_URL}">
  <meta property="og:url" content="{page_url}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{page_title}">
  <meta name="twitter:description" content="{meta_desc}">
  <meta name="twitter:image" content="{COVER_URL}">
  <style>
{COMMON_CSS}
    .topbar {{
      background: linear-gradient(135deg, var(--navy), var(--teal));
      color: #fff8eb;
      padding: 20px 20px 24px;
    }}
    .back-link {{
      display: inline-block;
      color: var(--gold);
      text-decoration: none;
      font-size: 14px;
      font-weight: 600;
      margin-bottom: 10px;
    }}
    .back-link:hover {{ text-decoration: underline; }}
    .meta-row {{
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
      font-size: 12px;
      color: rgba(255, 248, 235, 0.85);
      margin-bottom: 6px;
      font-weight: 600;
    }}
    .topbar h1 {{
      margin: 0;
      font-size: 24px;
      line-height: 1.3;
    }}
    main {{ padding: 24px 16px 56px; }}
    .player-card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 18px 20px;
      margin-bottom: 20px;
      box-shadow: 0 6px 20px rgba(13, 37, 63, 0.04);
    }}
    .player-card audio {{
      width: 100%;
      margin-bottom: 12px;
    }}
    .dl-links {{
      display: flex;
      gap: 14px;
      flex-wrap: wrap;
      font-size: 13px;
    }}
    .dl-links a {{
      text-decoration: none;
      font-weight: 600;
    }}
    .dl-links a:hover {{ text-decoration: underline; }}
    .note-body {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 24px 28px;
      box-shadow: 0 6px 20px rgba(13, 37, 63, 0.04);
    }}
    .note-body h1 {{
      display: none;
    }}
    .note-body h2 {{
      font-size: 19px;
      color: var(--navy);
      margin: 26px 0 10px;
      padding-bottom: 6px;
      border-bottom: 2px solid #efe7d9;
    }}
    .note-body h2:first-of-type {{ margin-top: 0; }}
    .note-body h3 {{
      font-size: 16px;
      color: var(--teal);
      margin: 18px 0 8px;
    }}
    .note-body p, .note-body li {{
      font-size: 15px;
      color: var(--ink);
    }}
    .note-body ul, .note-body ol {{
      padding-left: 22px;
    }}
    .note-body li {{ margin-bottom: 8px; }}
    .note-body code {{
      background: var(--soft-blue);
      color: var(--navy);
      padding: 1px 6px;
      border-radius: 6px;
      font-size: 0.92em;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .note-body blockquote {{
      margin: 14px 0;
      padding: 10px 16px;
      border-left: 4px solid var(--gold);
      background: #fbf7ef;
      border-radius: 0 8px 8px 0;
    }}
    .table-wrap {{
      overflow-x: auto;
      margin: 14px 0;
      -webkit-overflow-scrolling: touch;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
      min-width: 540px;
    }}
    th, td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    th {{
      background: #f5efe4;
      color: var(--navy);
      font-weight: 700;
      white-space: nowrap;
    }}
    @media (max-width: 640px) {{
      .topbar h1 {{ font-size: 20px; }}
      .note-body {{ padding: 18px 16px; }}
      .note-body h2 {{ font-size: 17px; }}
      .note-body p, .note-body li {{ font-size: 14px; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="wrap">
      <a class="back-link" href="../index.html#{ep['slug']}">← 返回《{SHOW_TITLE}》节目列表</a>
      <div class="meta-row">
        <span>S1 · EP{ep['number']:02d}</span>
        <span>{date_short}</span>
        <span>{ep['human_dur']}</span>
        <span>{mb:.1f} MB</span>
        {echo_badge}
      </div>
      <h1>{html.escape(ep['title'])}</h1>
    </div>
  </header>

  <main class="wrap">
    <section class="player-card">
      <audio controls preload="none" src="{html.escape(player_src)}"></audio>
      <div class="chips"><span class="chip-label">片尾跟读</span>{chips}</div>
      <div class="dl-links">
        <a href="{html.escape(player_src)}" download>下载 MP3</a>
        <a href="../{ep['srt']}" download>下载英文字幕 SRT</a>
        <a href="../play.html?ep={ep['slug']}">🎮 去游乐场玩这期</a>
        <a href="../{ep['notes']}" download>讲义源码 MD</a>
        <a href="{html.escape(ep['source_url'])}" target="_blank" rel="noopener">原始参考</a>
      </div>
    </section>

    <article class="note-body">
{body_html}
    </article>

    <footer>
      © 2026 {SHOW_TITLE} · 主播：{AUTHOR} · <a href="../index.html">全部单集</a>
    </footer>
  </main>
</body>
</html>
"""


def build_feed(items: list[dict]) -> str:
    last_build = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    xml_items = []
    for ep in items:
        phrases_str = " / ".join(ep["phrases"])
        notes_url = f"{BASE_URL}/{notes_html_rel(ep)}"
        enclosure_url = audio_url_for(ep)
        echo_s = ep.get("echo_start_s")
        chapter_line = (
            f"⏱ 00:00 开场导读 · {fmt_mmss(echo_s)} 片尾 3 个短语跟读\n"
            if echo_s is not None
            else ""
        )
        chapter_html = (
            f"<p><strong>⏱ 章节时间轴：</strong>00:00 开场导读 · {fmt_mmss(echo_s)} 片尾 3 个短语跟读</p>"
            if echo_s is not None
            else ""
        )
        plain_desc = (
            f"{ep['summary']}\n\n"
            f"{chapter_line}"
            f"🎯 片尾跟读：{phrases_str}\n"
            f"📰 参考：{ep['source_label']} ({ep['source_url']})\n"
            f"📄 字幕：{BASE_URL}/{ep['srt']}\n"
            f"📝 讲义：{notes_url}"
        )
        rich_html = (
            f"<p>{html.escape(ep['summary'])}</p>"
            f"{chapter_html}"
            f"<p><strong>🎯 片尾跟读：</strong>"
            + " / ".join(f"<code>{html.escape(p)}</code>" for p in ep["phrases"])
            + "</p>"
            f"<p><strong>📰 原始参考：</strong><a href=\"{html.escape(ep['source_url'])}\">{html.escape(ep['source_label'])}</a></p>"
            f"<p><strong>📄 配套材料：</strong>"
            f"<a href=\"{BASE_URL}/{ep['srt']}\">对齐英文字幕 SRT</a> · "
            f"<a href=\"{notes_url}\">中文学习讲义（网页版）</a></p>"
        )
        xml_items.append(
            f"""    <item>
      <title>{escape(ep['title'])}</title>
      <link>{BASE_URL}/#{ep['slug']}</link>
      <guid isPermaLink="false">{escape(ep['guid'])}</guid>
      <pubDate>{ep['rfc_date']}</pubDate>
      <description>{escape(plain_desc)}</description>
      <content:encoded><![CDATA[{rich_html}]]></content:encoded>
      <enclosure url="{escape(enclosure_url)}" length="{ep['bytes']}" type="audio/mpeg"/>
      <itunes:title>{escape(ep['title'])}</itunes:title>
      <itunes:author>{escape(AUTHOR)}</itunes:author>
      <itunes:summary>{escape(ep['summary'])}</itunes:summary>
      <itunes:duration>{ep['hms']}</itunes:duration>
      <itunes:episode>{ep['number']}</itunes:episode>
      <itunes:season>1</itunes:season>
      <itunes:episodeType>full</itunes:episodeType>
      <itunes:explicit>false</itunes:explicit>
      <itunes:image href="{COVER_URL}"/>
    </item>"""
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
  xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
  xmlns:atom="http://www.w3.org/2005/Atom"
  xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>{escape(SHOW_TITLE)}</title>
    <link>{BASE_URL}/</link>
    <language>zh-cn</language>
    <copyright>© 2026 {escape(SHOW_TITLE)} · BGM City Sunshine (CC0 1.0)</copyright>
    <lastBuildDate>{last_build}</lastBuildDate>
    <atom:link href="{FEED_URL}" rel="self" type="application/rss+xml"/>
    <description>{escape(SHOW_DESC)}</description>
    <itunes:subtitle>{escape(SHOW_SUBTITLE)}</itunes:subtitle>
    <itunes:summary>{escape(SHOW_DESC)}</itunes:summary>
    <itunes:author>{escape(AUTHOR)}</itunes:author>
    <itunes:type>episodic</itunes:type>
    <itunes:explicit>false</itunes:explicit>
    <itunes:owner>
      <itunes:name>{escape(AUTHOR)}</itunes:name>
      <itunes:email>{OWNER_EMAIL}</itunes:email>
    </itunes:owner>
    <itunes:image href="{COVER_URL}"/>
    <itunes:category text="Education">
      <itunes:category text="Language Learning"/>
    </itunes:category>
    <itunes:category text="Technology"/>
    <image>
      <url>{COVER_URL}</url>
      <title>{escape(SHOW_TITLE)}</title>
      <link>{BASE_URL}/</link>
    </image>
{chr(10).join(xml_items)}
  </channel>
</rss>
"""


def build_html(items: list[dict]) -> str:
    cards = []
    for ep in items:
        chips = "".join(f'<span class="chip">{html.escape(p)}</span>' for p in ep["phrases"])
        date_short = ep["pub_date"][:10]
        mb = ep["bytes"] / (1024 * 1024)
        source_link_label = html.escape(ep.get("source_label") or "原文参考")
        player_src = html_audio_src(ep)
        echo_s = ep.get("echo_start_s")
        echo_span = f"<span>跟读 {fmt_mmss(echo_s)}</span>" if echo_s is not None else ""
        cards.append(
            f"""      <article class="ep-card" id="{ep['slug']}">
        <div class="ep-meta">
          <span>S1 · EP{ep['number']:02d}</span>
          <span>{date_short}</span>
          <span>{ep['human_dur']}</span>
          <span>{mb:.1f} MB</span>
          {echo_span}
        </div>
        <h2>{html.escape(ep['title'])}</h2>
        <p class="ep-summary">{html.escape(ep['summary'])}</p>
        <audio controls preload="none" src="{html.escape(player_src)}"></audio>
        <div class="chips"><span class="chip-label">片尾跟读</span>{chips}</div>
        <div class="ep-links">
          <a href="play.html?ep={ep['slug']}">🎮 玩这期</a>
          <a href="{notes_html_rel(ep)}">阅读学习讲义</a>
          <a href="{html.escape(player_src)}" download>下载 MP3</a>
          <a href="{ep['srt']}" download>英文字幕 SRT</a>
          <a href="{html.escape(ep['source_url'])}" target="_blank" rel="noopener">{source_link_label}</a>
        </div>
      </article>"""
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="{FAVICON_HREF}">
  <title>{SHOW_TITLE}｜{SHOW_SUBTITLE}</title>
  <meta name="description" content="{html.escape(SHOW_SUBTITLE)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{SHOW_TITLE}｜{SHOW_SUBTITLE}">
  <meta property="og:description" content="{html.escape(SHOW_DESC)}">
  <meta property="og:image" content="{COVER_URL}">
  <meta property="og:url" content="{BASE_URL}/">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{SHOW_TITLE}｜{SHOW_SUBTITLE}">
  <meta name="twitter:description" content="{html.escape(SHOW_SUBTITLE)}">
  <meta name="twitter:image" content="{COVER_URL}">
  <link rel="alternate" type="application/rss+xml" title="{SHOW_TITLE}" href="{FEED_URL}">
  <style>
{COMMON_CSS}
    .hero {{
      background: linear-gradient(135deg, var(--navy), var(--teal));
      color: #fff8eb;
      padding: 44px 20px 40px;
    }}
    .hero-grid {{
      display: flex;
      gap: 28px;
      align-items: center;
      flex-wrap: wrap;
    }}
    .cover {{
      width: 190px;
      height: 190px;
      border-radius: 18px;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
      object-fit: cover;
      flex-shrink: 0;
    }}
    .hero-text {{ flex: 1; min-width: 260px; }}
    .eyebrow {{
      font-size: 12px;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: var(--gold);
      margin-bottom: 6px;
      font-weight: 600;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 36px;
      line-height: 1.15;
    }}
    .subtitle {{
      margin: 0 0 16px;
      color: rgba(255, 248, 235, 0.88);
      font-size: 16px;
    }}
    .actions {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      padding: 10px 16px;
      border-radius: 999px;
      font-size: 14px;
      font-weight: 600;
      text-decoration: none;
      border: 1px solid rgba(255, 248, 235, 0.3);
      cursor: pointer;
      transition: transform 0.12s ease, opacity 0.12s ease;
    }}
    .btn:hover {{ transform: translateY(-1px); opacity: 0.94; }}
    .btn-primary {{
      background: var(--gold);
      color: #0d253f;
      border-color: var(--gold);
    }}
    .btn-ghost {{
      background: rgba(255, 255, 255, 0.1);
      color: #fff8eb;
    }}
    main {{ padding: 28px 20px 60px; }}
    .rss-bar {{
      background: #f0e8da;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px 16px;
      margin-bottom: 24px;
      font-size: 13px;
      color: var(--muted);
      word-break: break-all;
    }}
    .rss-bar strong {{ color: var(--ink); }}
    .ep-card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 22px 24px;
      margin-bottom: 18px;
      box-shadow: 0 6px 20px rgba(13, 37, 63, 0.04);
    }}
    .ep-meta {{
      display: flex;
      gap: 14px;
      flex-wrap: wrap;
      font-size: 12px;
      font-weight: 600;
      color: var(--teal);
      letter-spacing: 0.04em;
      margin-bottom: 6px;
    }}
    .ep-card h2 {{
      margin: 0 0 8px;
      font-size: 20px;
      line-height: 1.35;
    }}
    .ep-summary {{
      margin: 0 0 14px;
      color: var(--muted);
      font-size: 15px;
    }}
    audio {{
      width: 100%;
      margin-bottom: 12px;
    }}
    .ep-links {{
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
      font-size: 13px;
    }}
    .ep-links a {{
      color: var(--teal);
      text-decoration: none;
      font-weight: 600;
    }}
    .ep-links a:hover {{ text-decoration: underline; }}
    #toast {{
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%);
      background: var(--navy);
      color: #fff8eb;
      padding: 10px 18px;
      border-radius: 999px;
      font-size: 13px;
      display: none;
      box-shadow: 0 10px 24px rgba(0,0,0,0.2);
    }}
  </style>
</head>
<body>
  <header class="hero">
    <div class="wrap hero-grid">
      <img class="cover" src="cover.jpg" alt="{SHOW_TITLE}封面">
      <div class="hero-text">
        <div class="eyebrow">Seagull English Podcast · Season 1</div>
        <h1>{SHOW_TITLE}</h1>
        <p class="subtitle">{SHOW_SUBTITLE}。美式双人英文对谈聊透真实热点，片尾纯人声跟读与完整讲义。</p>
        <div class="actions">
          <a class="btn btn-primary" href="play.html">🎮 边玩边学 · 游乐场</a>
          <a class="btn btn-ghost" href="{XIAOYUZHOU_URL}" target="_blank" rel="noopener">小宇宙收听</a>
          <a class="btn btn-ghost" href="{APPLE_PODCAST_URL}" target="_blank" rel="noopener">Apple 播客</a>
          <button class="btn btn-ghost" onclick="copyRss()">复制 RSS 订阅链接</button>
          <a class="btn btn-ghost" href="feed.xml">RSS XML</a>
        </div>
      </div>
    </div>
  </header>

  <main class="wrap">
    <div class="rss-bar">
      <strong>通用 RSS 订阅源：</strong>{FEED_URL}（支持 Apple 播客 / 小宇宙 / Overcast / Pocket Casts / Spotify 导入）
    </div>
{chr(10).join(cards)}
    <footer>
      © 2026 {SHOW_TITLE} · 主播：{AUTHOR} · 片头片尾配乐：City Sunshine (Kevin MacLeod / FreePD, CC0 1.0 Public Domain)
    </footer>
  </main>

  <div id="toast">已复制 RSS 链接</div>
  <script>
    function copyRss() {{
      navigator.clipboard.writeText("{FEED_URL}").then(() => {{
        const t = document.getElementById("toast");
        t.style.display = "block";
        setTimeout(() => t.style.display = "none", 2200);
      }});
    }}
  </script>
</body>
</html>
"""


def main() -> None:
    raw_eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    enriched = []
    for ep in raw_eps:
        audio_path = ROOT / ep["audio"]
        dur = audio_duration(audio_path)
        size = audio_path.stat().st_size
        echo_s = extract_echo_start_s(ep, ROOT)
        enriched.append(
            {
                **ep,
                "duration": dur,
                "hms": fmt_hms(dur),
                "human_dur": fmt_human_dur(dur),
                "bytes": size,
                "rfc_date": fmt_rfc2822(ep["pub_date"]),
                "echo_start_s": echo_s,
            }
        )
    # Render mobile HTML study guide for every episode without modifying .md source
    (ROOT / "notes").mkdir(exist_ok=True)
    for ep in enriched:
        notes_md_path = ROOT / ep["notes"]
        if notes_md_path.exists():
            md_text = notes_md_path.read_text(encoding="utf-8")
            (ROOT / notes_html_rel(ep)).write_text(build_notes_html(ep, md_text), encoding="utf-8")

    # Newest first in RSS & web page
    enriched.sort(key=lambda x: x["number"], reverse=True)
    (ROOT / "feed.xml").write_text(build_feed(enriched), encoding="utf-8")
    (ROOT / "index.html").write_text(build_html(enriched), encoding="utf-8")

    # Build playable Arcade game data packs (curated EP01–EP08 + auto-fallback EP09+)
    try:
        import build_game_data

        build_game_data.build_all()
    except Exception as exc:
        if os.environ.get("STRICT_GAME_BUILD") == "1":
            raise
        print(f"[WARN] Game data build skipped: {exc}", file=sys.stderr)

    print(f"[OK] Generated feed.xml, index.html, and {len(enriched)} HTML study guides.")
    for e in enriched:
        echo_info = fmt_mmss(e["echo_start_s"]) if e["echo_start_s"] is not None else "n/a"
        print(f"  EP{e['number']:02d}: {e['hms']} | echo@{echo_info} | {e['bytes']} bytes | {notes_html_rel(e)}")


if __name__ == "__main__":
    main()
