from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
BASE_URL = "https://hanzo-genji233.github.io/haiou-english-podcast"
FEED_URL = f"{BASE_URL}/feed.xml"
COVER_URL = f"{BASE_URL}/cover.jpg"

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
    proc = subprocess.run(
        [ffmpeg, "-i", str(path)],
        capture_output=True,
        text=True,
    )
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


def fmt_human_dur(sec: float) -> str:
    total = int(round(sec))
    m = total // 60
    s = total % 60
    return f"{m} 分 {s:02d} 秒"


def fmt_rfc2822(iso_str: str) -> str:
    return email.utils.format_datetime(dt.datetime.fromisoformat(iso_str))


def build_feed(items: list[dict]) -> str:
    last_build = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    xml_items = []
    for ep in items:
        phrases_str = " / ".join(ep["phrases"])
        plain_desc = (
            f"{ep['summary']}\n\n"
            f"🎯 片尾跟读：{phrases_str}\n"
            f"📰 参考：{ep['source_label']} ({ep['source_url']})\n"
            f"📄 字幕：{BASE_URL}/{ep['srt']}\n"
            f"📝 讲义：{BASE_URL}/{ep['notes']}"
        )
        rich_html = (
            f"<p>{html.escape(ep['summary'])}</p>"
            f"<p><strong>🎯 片尾跟读：</strong>"
            + " / ".join(f"<code>{html.escape(p)}</code>" for p in ep["phrases"])
            + "</p>"
            f"<p><strong>📰 原始参考：</strong><a href=\"{html.escape(ep['source_url'])}\">{html.escape(ep['source_label'])}</a></p>"
            f"<p><strong>📄 配套材料：</strong>"
            f"<a href=\"{BASE_URL}/{ep['srt']}\">对齐英文字幕 SRT</a> · "
            f"<a href=\"{BASE_URL}/{ep['notes']}\">中文学习讲义</a></p>"
        )
        xml_items.append(
            f"""    <item>
      <title>{escape(ep['title'])}</title>
      <link>{BASE_URL}/#{ep['slug']}</link>
      <guid isPermaLink="false">{escape(ep['guid'])}</guid>
      <pubDate>{ep['rfc_date']}</pubDate>
      <description>{escape(plain_desc)}</description>
      <content:encoded><![CDATA[{rich_html}]]></content:encoded>
      <enclosure url="{BASE_URL}/{ep['audio']}" length="{ep['bytes']}" type="audio/mpeg"/>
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
        chips = "".join(
            f'<span class="chip">{html.escape(p)}</span>' for p in ep["phrases"]
        )
        date_short = ep["pub_date"][:10]
        mb = ep["bytes"] / (1024 * 1024)
        source_link_label = html.escape(ep.get("source_label") or "原文参考")
        cards.append(
            f"""      <article class="ep-card" id="{ep['slug']}">
        <div class="ep-meta">
          <span>S1 · EP{ep['number']:02d}</span>
          <span>{date_short}</span>
          <span>{ep['human_dur']}</span>
          <span>{mb:.1f} MB</span>
        </div>
        <h2>{html.escape(ep['title'])}</h2>
        <p class="ep-summary">{html.escape(ep['summary'])}</p>
        <audio controls preload="none" src="{ep['audio']}"></audio>
        <div class="chips"><span class="chip-label">片尾跟读</span>{chips}</div>
        <div class="ep-links">
          <a href="{ep['audio']}" download>下载 MP3</a>
          <a href="{ep['srt']}" download>下载英文字幕 SRT</a>
          <a href="{ep['notes']}">查看学习讲义</a>
          <a href="{html.escape(ep['source_url'])}" target="_blank" rel="noopener">{source_link_label}</a>
        </div>
      </article>"""
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{SHOW_TITLE}｜{SHOW_SUBTITLE}</title>
  <meta name="description" content="{html.escape(SHOW_SUBTITLE)}">
  <link rel="alternate" type="application/rss+xml" title="{SHOW_TITLE}" href="{FEED_URL}">
  <style>
    :root {{
      --navy: #0d253f;
      --teal: #184e68;
      --cream: #faf6ef;
      --card: #ffffff;
      --gold: #d49a4a;
      --ink: #1b2a38;
      --muted: #5c6b78;
      --line: #e6dfd3;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
      background: var(--cream);
      color: var(--ink);
      line-height: 1.65;
    }}
    .hero {{
      background: linear-gradient(135deg, var(--navy), var(--teal));
      color: #fff8eb;
      padding: 44px 20px 40px;
    }}
    .wrap {{
      max-width: 860px;
      margin: 0 auto;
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
    .chips {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 12px;
    }}
    .chip-label {{
      font-size: 12px;
      color: var(--muted);
      font-weight: 600;
    }}
    .chip {{
      font-size: 12px;
      padding: 3px 10px;
      border-radius: 999px;
      background: #eef4f7;
      color: var(--navy);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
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
    footer {{
      text-align: center;
      font-size: 12px;
      color: var(--muted);
      padding-top: 12px;
    }}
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
          <a class="btn btn-primary" href="podcast://{FEED_URL.replace('https://', '')}">在 Apple 播客中订阅</a>
          <button class="btn btn-ghost" onclick="copyRss()">复制 RSS 订阅链接</button>
          <a class="btn btn-ghost" href="feed.xml">查看 RSS XML</a>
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
        enriched.append(
            {
                **ep,
                "duration": dur,
                "hms": fmt_hms(dur),
                "human_dur": fmt_human_dur(dur),
                "bytes": size,
                "rfc_date": fmt_rfc2822(ep["pub_date"]),
            }
        )
    # Newest first in RSS & web page
    enriched.sort(key=lambda x: x["number"], reverse=True)
    (ROOT / "feed.xml").write_text(build_feed(enriched), encoding="utf-8")
    (ROOT / "index.html").write_text(build_html(enriched), encoding="utf-8")
    print(f"[OK] Generated feed.xml and index.html for {len(enriched)} episodes.")
    for e in enriched:
        print(f"  EP{e['number']:02d}: {e['hms']} | {e['bytes']} bytes | {e['audio']}")


if __name__ == "__main__":
    main()
