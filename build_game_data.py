#!/usr/bin/env python3
"""Build playable game data for 《海鸥英语游乐场 · Seagull Arcade》.

Reads:
  - episodes.json
  - notes/<slug>.md
  - subtitles/<slug>.srt
  - audio/<slug>.mp3 (duration via mutagen, fallback ffmpeg -i)
  - play-data/curated.json (handcrafted content for EP01–EP08+)

Writes:
  - play-data/manifest.json
  - play-data/<slug>.json for every episode in episodes.json

Any episode present in play-data/curated.json is merged & strictly validated
against the real SRT / audio duration. Any future episode NOT in curated.json
(e.g. EP09+) is auto-generated from notes + SRT so it still ships playable.

Usage:
  python build_game_data.py            # build manifest + all episode packs
  python build_game_data.py --check    # strict validation of curated + outputs
  python build_game_data.py --self-test-fallback  # test EP09+ fallback in memory
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLAY_DIR = ROOT / "play-data"
CURATED_PATH = PLAY_DIR / "curated.json"
MANIFEST_PATH = PLAY_DIR / "manifest.json"

TZ_CN = dt.timezone(dt.timedelta(hours=8))

ECHO_STRONG_PATTERNS = [
    re.compile(r"\bbefore we wrap\b"),
    re.compile(r"\bthree short phrases\b"),
    re.compile(r"\bpractice three\b"),
    re.compile(r"\brepeat after\b"),
    re.compile(r"\becho (?:it|them) (?:back )?out loud\b"),
    re.compile(r"\bsay it out loud\b"),
    re.compile(r"\becho-?practice\b"),
]

RANKS_DEFAULT = {
    "S": {"title": "海鸥大法官", "roast": "法庭当场鸦雀无声，对手连夜注销了发言账号。"},
    "A": {"title": "金牌嘴替", "roast": "逻辑犀利、英语地道，对面差点把假发气掉。"},
    "B": {"title": "实习辩手", "roast": "赢了道理，但偶尔被中式直译绊了一脚。"},
    "C": {"title": "社死旁听生", "roast": "法官建议你先回偷师表达本喝杯咖啡再上庭。"},
}

STOPWORDS = {
    "a", "an", "the", "of", "to", "in", "on", "at", "for", "and", "or", "is",
    "are", "be", "with", "from", "somebody", "someone", "something", "its",
    "it", "your", "our", "their", "up", "down", "out", "off",
}

# ---------------------------------------------------------------------------
# Audio / SRT / notes helpers
# ---------------------------------------------------------------------------


def audio_duration(path: Path) -> float:
    """Duration in seconds via mutagen first, then ffprobe, then ffmpeg -i."""
    try:
        from mutagen.mp3 import MP3

        return float(MP3(str(path)).info.length)
    except Exception:
        pass

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            text=True,
        ).strip()
        return float(out)

    ffmpeg = shutil.which("ffmpeg") or str(Path.home() / ".local" / "bin" / "ffmpeg")
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if m:
        h, mn, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
        return h * 3600 + mn * 60 + s
    raise RuntimeError(f"Could not determine audio duration for {path}")


def parse_srt(path: Path) -> list[tuple[float, float, str]]:
    raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    segs: list[tuple[float, float, str]] = []
    for block in re.split(r"\r?\n\r?\n", raw):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        t0, t1 = lines[1].split("-->", 1)

        def ts(x: str) -> float:
            h, m, rest = x.strip().split(":")
            s, ms = rest.replace(".", ",").split(",")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

        try:
            segs.append((ts(t0), ts(t1), " ".join(lines[2:])))
        except Exception:
            continue
    return segs


def find_echo_start_s(ep: dict, segs: list[tuple[float, float, str]]) -> float | None:
    if ep.get("echo_start_s") is not None:
        return round(float(ep["echo_start_s"]), 2)
    if not segs:
        return None
    total_s = segs[-1][1]
    search_from = max(0.0, total_s - 210.0)
    for st, _en, txt in segs:
        if st < search_from:
            continue
        low = txt.lower()
        if any(pat.search(low) for pat in ECHO_STRONG_PATTERNS):
            return round(st, 2)
    # last resort: first segment in the final 120s that looks like a short echo phrase
    for st, _en, txt in segs:
        if st >= max(0.0, total_s - 120.0) and 2 <= len(txt.split()) <= 7:
            return round(st, 2)
    return None


def parse_notes(md_text: str) -> dict:
    """Extract the 3 echo phrases table and the 6 high-frequency idioms."""
    echo: list[dict] = []
    idioms: list[dict] = []
    section: str | None = None

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            if "片尾" in line and "短语" in line:
                section = "echo"
            elif "高频" in line and "表达" in line:
                section = "idioms"
            else:
                section = None
            continue
        if section == "echo":
            if line.startswith("|") and "**" in line:
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 4:
                    phrase = cells[0].strip().strip("*").strip()
                    meaning = cells[1].strip()
                    tip = cells[2].strip()
                    example = re.sub(r"^\*+|\*+$", "", cells[3].strip()).strip()
                    if phrase and not phrase.startswith("-"):
                        echo.append(
                            {"phrase": phrase, "meaningZh": meaning,
                             "phoneticTip": tip, "exampleEn": example}
                        )
        elif section == "idioms":
            m = re.match(r"^\d+\.\s*\*\*(.+?)\*\*\s*[—–-]\s*(.+)$", line)
            if m:
                idioms.append({"phrase": m.group(1).strip(), "meaningZh": m.group(2).strip()})
    return {"echo": echo, "idioms": idioms}


# ---------------------------------------------------------------------------
# Phrase matching / fallback helpers
# ---------------------------------------------------------------------------


def norm_phrase(text: str) -> str:
    text = text.lower().replace("–", "-").replace("—", "-")
    text = re.sub(r"[\-_/]+", " ", text)
    text = re.sub(r"[^a-z0-9\s']", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def flexible_regex(phrase: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in norm_phrase(phrase).split() if w]
    if not words:
        return re.compile(r"(?!x)x")
    body = r"[\W_]+(?:\w+[\W_]+){0,2}?".join(words)
    return re.compile(r"\b" + body + r"\b", re.I)


def _stem(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    return w[:4] if len(w) > 4 else w


def find_segment_for_phrase(phrase: str, segs: list[tuple[float, float, str]]):
    """Return (index, method) for the best real SRT moment containing phrase."""
    rx = flexible_regex(phrase)
    for i, (_a, _b, txt) in enumerate(segs):
        if rx.search(txt):
            return i, "exact"
    words = [w for w in norm_phrase(phrase).split() if w]
    content = [w for w in words if w not in STOPWORDS and len(w) > 2] or words
    best_i, best_score = None, 0.0
    for i, (_a, _b, txt) in enumerate(segs):
        low = txt.lower()
        if not re.search(r"[a-zA-Z]", low):
            continue
        stems = {_stem(w) for w in re.findall(r"[A-Za-z']+", low)}
        hits = sum(1 for w in content if _stem(w) in stems or _stem(w) in low)
        score = hits / max(1, len(content))
        if hits and score > best_score:
            best_i, best_score = i, score
    if best_i is not None and best_score >= 0.5:
        return best_i, "fuzzy"
    return None, "none"


def tokenize_phrase(phrase: str) -> list[str]:
    return [t for t in re.split(r"[\s\-]+", phrase.strip()) if t]


def clean_phrase_variants(raw: str) -> list[str]:
    base = re.sub(r"[（(].*?[)）]", "", raw).strip()
    base = re.sub(r"\.\.\.$", "", base).strip()
    if "/" in base:
        parts = [p.strip() for p in base.split("/") if p.strip()]
        return parts or [base]
    return [base]


def pick_phrase_variant(raw: str, segs) -> tuple[str, int, str]:
    variants = clean_phrase_variants(raw)
    best = None
    for v in variants:
        idx, method = find_segment_for_phrase(v, segs)
        if idx is not None:
            if method == "exact":
                return v, idx, method
            if best is None:
                best = (v, idx, method)
    if best:
        return best
    v = variants[0]
    idx, method = find_segment_for_phrase(v, segs)
    if idx is None:
        # choose a fallback segment with real spoken content near the middle
        candidates = [i for i, s in enumerate(segs) if re.search(r"[A-Za-z]{3,}", s[2])]
        idx = candidates[len(candidates) // 2] if candidates else 1
        method = "fallback"
    return v, idx, method


SOUND_MAP = {
    "letter": "ladder", "ladder": "letter", "line": "lion", "lion": "line",
    "stake": "steak", "steak": "stake", "price": "prize", "prize": "price",
    "safeguards": "safe guards", "filmed": "filled", "film": "fill",
    "behalf": "behave", "keys": "kids", "kids": "keys", "flag": "flap",
    "tasks": "tax", "tax": "tasks", "tracks": "trucks", "trucks": "tracks",
    "bank": "blank", "blank": "bank", "point": "coin", "coin": "point",
    "stops": "shops", "shops": "stops", "noise": "boys", "boys": "noise",
    "over": "oven", "oven": "over", "loss": "lost", "lost": "loss",
    "leader": "leaders", "governance": "government", "assets": "asses",
}


def soundalike_variant(phrase: str) -> str:
    words = phrase.split()
    for idx in range(len(words) - 1, -1, -1):
        core = re.sub(r"[^A-Za-z]", "", words[idx]).lower()
        if core in SOUND_MAP:
            repl = SOUND_MAP[core]
            words[idx] = words[idx][: len(words[idx]) - len(core)] + repl if len(words[idx]) >= len(core) else repl
            result = " ".join(words)
            if result.lower() != phrase.lower():
                return result
    if len(words) >= 2:
        a, b = words[-2], words[-1]
        if a and b:
            words[-2] = b[0] + a[1:]
            words[-1] = a[0] + b[1:]
            result = " ".join(words)
            if result.lower() != phrase.lower():
                return result
    result = "the " + phrase if not phrase.lower().startswith("the ") else phrase + " thing"
    return result


CHINGLISH_WORDS = {
    "privacy": "private", "safeguards": "safe guards", "open": "public open",
    "letter": "speak letter", "twice": "two times", "rate": "speed",
    "inflation": "money up", "sticker": "paper sticker", "shock": "surprise",
    "price": "price", "transparency": "open clear", "marital": "marriage",
    "assets": "money things", "corporate": "company", "ownership": "belong to who",
    "legal": "law", "saga": "long story", "pull": "use", "stops": "all power",
    "expense": "cost", "break": "open", "bank": "money bag", "loss": "lose money",
    "leader": "goods", "knock": "one thing after one thing", "effect": "effect",
    "hold": "make", "accountable": "take the account", "back": "go and come",
    "forth": "talking", "clog": "block", "lines": "phone road",
    "on": "for", "our": "we", "behalf": "body", "at": "in", "stake": "risk line",
    "cutting": "front knife", "edge": "line", "solicit": "ask people feel sorry",
    "empathy": "sympathy",
}


def chinglish_variant(phrase: str) -> str:
    words = phrase.split()
    mapped = []
    for w in words:
        lw = re.sub(r"[^a-zA-Z]", "", w).lower()
        mapped.append(CHINGLISH_WORDS.get(lw, w))
    result = " ".join(mapped)
    if result.lower() == phrase.lower() or not re.search(r"[A-Za-z]", result):
        result = "say " + phrase
    return result


def padded_clip(seg_start: float, seg_end: float, duration: float,
                min_len: float, max_len: float) -> tuple[float, float]:
    st = max(0.0, seg_start - 0.35)
    en = min(duration, seg_end + 0.45)
    if en - st < min_len:
        en = min(duration, st + min_len)
        if en - st < min_len:
            st = max(0.0, en - min_len)
    if en - st > max_len:
        en = st + max_len
    return round(st, 2), round(en, 2)


def blank_phrase(text: str, phrase: str) -> tuple[str, str]:
    """Return (sentence_with_blank, full_sentence) with consistent replacement."""
    text = re.sub(r"\s+", " ", text).strip()
    rx = flexible_regex(phrase)
    m = rx.search(text)
    if m:
        full = text[: m.start()] + phrase + text[m.end():]
        return full.replace(phrase, "____", 1), full
    full = f'The speaker said the phrase "{phrase}" in this episode.'
    return f'The speaker said the phrase "____" in this episode.', full


# ---------------------------------------------------------------------------
# Auto-fallback pack generation (for EP09+ and any uncurated episode)
# ---------------------------------------------------------------------------


def generate_fallback_pack(ep: dict, duration: float, segs: list[tuple[float, float, str]],
                           notes: dict) -> dict:
    slug = ep["slug"]

    # Build the 6 target phrases: 3 required echo phrases + 3 idioms from notes.
    targets: list[dict] = []
    seen: set[str] = set()

    for item in notes.get("echo", [])[:3]:
        phrase, seg_i, method = pick_phrase_variant(item["phrase"], segs)
        key = norm_phrase(phrase)
        if key in seen:
            continue
        seen.add(key)
        targets.append({
            "phrase": phrase,
            "meaningZh": item.get("meaningZh") or "本期重点表达",
            "phoneticTip": item.get("phoneticTip") or "注意关键词重音与连读，跟读时放慢半拍。",
            "exampleEn": item.get("exampleEn") or "",
            "segIdx": seg_i, "match": method, "isEcho": True,
        })

    for item in ep.get("phrases", []):
        if len(targets) >= 3:
            break
        phrase, seg_i, method = pick_phrase_variant(item, segs)
        key = norm_phrase(phrase)
        if key in seen:
            continue
        seen.add(key)
        targets.append({
            "phrase": phrase,
            "meaningZh": notes.get("echo", [{}])[0].get("meaningZh", "本期高频表达")
            if notes.get("echo") else "本期高频表达",
            "phoneticTip": "注意关键词重音与连读，跟读时放慢半拍。",
            "exampleEn": "",
            "segIdx": seg_i, "match": method, "isEcho": True,
        })

    for item in notes.get("idioms", []):
        if len(targets) >= 6:
            break
        phrase, seg_i, method = pick_phrase_variant(item["phrase"], segs)
        key = norm_phrase(phrase)
        if key in seen:
            continue
        seen.add(key)
        targets.append({
            "phrase": phrase,
            "meaningZh": item.get("meaningZh") or "本期高频地道表达",
            "phoneticTip": "重音落在核心实词上，虚词轻读，跟读时注意节奏。",
            "exampleEn": "",
            "segIdx": seg_i, "match": method, "isEcho": False,
        })

    # Last-resort fill from episode phrases if notes were incomplete
    for item in ep.get("phrases", []):
        if len(targets) >= 6:
            break
        phrase, seg_i, method = pick_phrase_variant(item, segs)
        key = norm_phrase(phrase)
        if key in seen:
            continue
        seen.add(key)
        targets.append({
            "phrase": phrase, "meaningZh": "本期重点表达",
            "phoneticTip": "注意关键词重音与连读。", "exampleEn": "",
            "segIdx": seg_i, "match": method, "isEcho": False,
        })

    if len(targets) < 6:
        raise RuntimeError(
            f"[{slug}] auto-fallback needs 6 phrases, found {len(targets)}; "
            f"check notes/{slug}.md 片尾短语表与高频表达列表"
        )

    # Compute clips + full sentences for each target.
    for t in targets:
        a, b, txt = segs[t["segIdx"]]
        t["clipStart"], t["clipEnd"] = padded_clip(a, b, duration, 5.0, 14.0)
        sentence, full = blank_phrase(txt, t["phrase"])
        t["sentence"] = sentence
        t["fullSentence"] = full
        if not t["exampleEn"]:
            t["exampleEn"] = full

    # ---------------- sniper (6) ----------------
    sniper = []
    for i, t in enumerate(targets):
        phrase = t["phrase"]
        mis = soundalike_variant(phrase)
        if mis.lower() == phrase.lower():
            mis = "the " + phrase
        ching = chinglish_variant(phrase)
        if ching.lower() in {phrase.lower(), mis.lower()}:
            ching = "say " + phrase
        other = targets[(i + 1) % len(targets)]
        if norm_phrase(other["phrase"]) == norm_phrase(phrase):
            other = targets[(i + 2) % len(targets)]
        choices = [
            {"text": phrase, "tag": "exact", "roast": ""},
            {
                "text": mis, "tag": "misheard",
                "roast": f"空耳预警！原文说的是「{phrase}」，不是「{mis}」，耳朵该清灰啦。",
            },
            {
                "text": ching, "tag": "chinglish",
                "roast": f"中式直译翻车：想说「{t['meaningZh']}」结果冒出「{ching}」，老外当场皱眉。",
            },
            {
                "text": other["phrase"], "tag": "context",
                "roast": f"串台啦！「{other['phrase']}」意思是「{other['meaningZh']}」，语境对不上。",
            },
        ]
        # Ensure 4 distinct choice texts even for odd phrase shapes.
        texts = [c["text"] for c in choices]
        if len({x.lower() for x in texts}) < 4:
            choices[2]["text"] = f"public {phrase}"
            choices[2]["roast"] = f"中式硬拼：「{t['meaningZh']}」别写成「public {phrase}」。"
        sniper.append({
            "id": f"{slug}-s{i + 1}",
            "clipStart": t["clipStart"], "clipEnd": t["clipEnd"],
            "sentence": t["sentence"], "fullSentence": t["fullSentence"],
            "answer": phrase, "choices": choices,
            "meaningZh": t["meaningZh"], "tipZh": t["phoneticTip"],
        })

    # ---------------- court (4 rounds) ----------------
    # Pick 4 distinct, substantial SRT segments (6–16s after padding) for evidence.
    cands = []
    for i, (a, b, txt) in enumerate(segs):
        if i == 0 or not re.search(r"[A-Za-z]{4,}", txt):
            continue
        if len(txt.split()) < 6:
            continue
        st, en = padded_clip(a, b, duration, 6.0, 16.0)
        if not (6.0 <= en - st <= 16.0):
            continue
        score = 0.0
        low_txt = txt.lower()
        for t in targets:
            if norm_phrase(t["phrase"]) in norm_phrase(low_txt):
                score += 2.0
        score += min(len(txt.split()), 24) / 24.0
        cands.append((score, i, st, en, txt))
    cands.sort(key=lambda x: (-x[0], x[1]))
    chosen = []
    for c in cands:
        if all(abs(c[2] - x[2]) > 8.0 for x in chosen):
            chosen.append(c)
        if len(chosen) == 4:
            break
    for c in cands:
        if len(chosen) >= 4:
            break
        if c not in chosen:
            chosen.append(c)
    chosen.sort(key=lambda x: x[2])
    if len(chosen) < 4:
        # repeat safe padded segments from the episode body if SRT is tiny
        body = [(a, b, t) for i, (a, b, t) in enumerate(segs) if i > 0] or segs
        for k in range(4 - len(chosen)):
            a, b, t = body[k % len(body)]
            st, en = padded_clip(a, b, duration, 6.0, 16.0)
            chosen.append((0.0, k, st, en, t))

    round_titles = [
        "第 1 回合｜开庭交锋",
        "第 2 回合｜证据交锋",
        "第 3 回合｜反转追问",
        "第 4 回合｜终极结案",
    ]
    scenes = [
        "对方一上来就摆出公关微笑，试图把本期争议说成小事一桩。",
        "你把节目里的真实报道和数据甩到桌上，对方开始坐立不安。",
        "对方抛出看似有理的辩解，你决定用更锋利的细节反击。",
        "终局结案：双方围绕本期最核心的价值冲突做最后交锋。",
    ]
    opp_en = [
        "Come on, is this really a big deal? Everybody does it!",
        "You are blowing this way out of proportion — where is your evidence?",
        "Fine, but what about the other side of the story?",
        "Last chance, counselor: why should the public care about this at all?",
    ]
    opp_zh = [
        "拜托，这算什么大事？大家都这么干！",
        "你太小题大做了——证据呢？",
        "行吧，但另一方的说法呢？",
        "最后一次机会，律师：公众凭什么要关心这件事？",
    ]

    rounds = []
    for r in range(4):
        hit_t = targets[r % len(targets)]
        cringe_t = targets[(r + 1) % len(targets)]
        miss_t = targets[(r + 2) % len(targets)]
        ching = chinglish_variant(cringe_t["phrase"])
        if ching.lower() == cringe_t["phrase"].lower():
            ching = "say " + cringe_t["phrase"]
        _score, _idx, st, en, _txt = chosen[r]
        rounds.append({
            "id": f"{slug}-c{r + 1}",
            "roundTitle": round_titles[r],
            "sceneZh": scenes[r],
            "opponentLineEn": opp_en[r],
            "opponentLineZh": opp_zh[r],
            "evidenceClip": {"start": st, "end": en, "label": "原声证词：主播怎么说"},
            "options": [
                {
                    "id": "a", "phrase": hit_t["phrase"],
                    "cardEn": hit_t["fullSentence"],
                    "cardZh": f"节目原声重点：「{hit_t['phrase']}」——{hit_t['meaningZh']}。",
                    "verdict": "hit", "damage": 30, "selfDamage": 0,
                    "reactionEn": f"Whoa — you actually used \"{hit_t['phrase']}\" against me?!",
                    "reactionZh": f"等等——你居然用「{hit_t['phrase']}」反将我一军？！",
                    "explanationZh": f"用本期真实表达 {hit_t['phrase']}（{hit_t['meaningZh']}）精准回击。",
                },
                {
                    "id": "b", "phrase": ching,
                    "cardEn": f"{ching} — that is how you say it, right?",
                    "cardZh": f"「{ching}」——应该就是这么说的吧？（中式硬拼）",
                    "verdict": "cringe", "damage": 0, "selfDamage": 20,
                    "reactionEn": "OBJECTION! That grammar just made the whole courtroom wince.",
                    "reactionZh": "反对！这句语法让整个法庭当场龇牙咧嘴。",
                    "explanationZh": f"「{ching}」是中式硬拼，地道说法是 {cringe_t['phrase']}。",
                },
                {
                    "id": "c", "phrase": miss_t["phrase"],
                    "cardEn": f"Let's talk about \"{miss_t['phrase']}\" instead — {miss_t['meaningZh']}!",
                    "cardZh": f"不如聊聊「{miss_t['phrase']}」——{miss_t['meaningZh']}！",
                    "verdict": "miss", "damage": 0, "selfDamage": 12,
                    "reactionEn": "That is from another part of the episode — stay on topic, counsel!",
                    "reactionZh": "那是节目里另一个话题——请扣住主题，律师！",
                    "explanationZh": f"{miss_t['phrase']} 是本期另一个表达，跟当前辩论焦点不匹配。",
                },
            ],
        })

    court = {
        "caseTitle": f"{ep['title'].split('｜')[-1]}｜海鸥法庭",
        "caseIntro": ep.get("summary") or ep.get("title", ""),
        "opponent": {
            "name": "圆滑公关机器人",
            "role": "临时被告发言官",
            "avatarEmoji": "🤖",
            "openingLine": "Look, everybody does it — why are you making such a big deal out of this?",
        },
        "rounds": rounds,
        "ranks": RANKS_DEFAULT,
    }

    # ---------------- echo (6) ----------------
    echo_items = []
    for i, t in enumerate(targets):
        st, en = padded_clip(segs[t["segIdx"]][0], segs[t["segIdx"]][1], duration, 3.5, 12.0)
        echo_items.append({
            "id": f"{slug}-e{i + 1}",
            "phrase": t["phrase"],
            "meaningZh": t["meaningZh"],
            "phoneticTip": t["phoneticTip"],
            "exampleEn": t["exampleEn"],
            "clipStart": st, "clipEnd": en,
            "tiles": tokenize_phrase(t["phrase"]),
        })

    return {
        "slug": slug,
        "number": ep["number"],
        "title": ep["title"],
        "shortTitle": ep.get("shortTitle") or ep["title"].split("｜")[-1][:14],
        "audio": ep["audio"],
        "notesHtml": f"notes/{slug}.html",
        "sourceLabel": ep.get("source_label") or ep.get("sourceLabel") or "",
        "sourceUrl": ep.get("source_url") or ep.get("sourceUrl") or "",
        "sniper": sniper,
        "court": court,
        "echo": echo_items,
    }


# ---------------------------------------------------------------------------
# Curated episode validation & merge
# ---------------------------------------------------------------------------


def _err(errors: list[str], where: str, msg: str) -> None:
    errors.append(f"{where}: {msg}")


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _overlapping_segments(segs, start: float, end: float):
    return [s for s in segs if s[1] > start + 0.05 and s[0] < end - 0.05]


def merge_and_validate_curated(ep: dict, cur: dict, duration: float,
                               segs: list[tuple[float, float, str]]) -> tuple[dict, list[str]]:
    """Validate handcrafted episode content and merge with episodes.json metadata."""
    slug = ep["slug"]
    errors: list[str] = []

    for key in ("shortTitle", "themeTag", "difficulty"):
        if not isinstance(cur.get(key), str) or not cur[key].strip():
            _err(errors, f"{slug}.{key}", "must be a non-empty string")

    # ----- sniper -----
    sniper_out = []
    sniper = cur.get("sniper")
    if not isinstance(sniper, list) or len(sniper) != 6:
        _err(errors, f"{slug}.sniper", f"must be a list of exactly 6 items (got {len(sniper) if isinstance(sniper, list) else type(sniper).__name__})")
        sniper = sniper if isinstance(sniper, list) else []
    seen_ids = set()
    for i, item in enumerate(sniper):
        w = f"{slug}.sniper[{i}]"
        if not isinstance(item, dict):
            _err(errors, w, "must be an object")
            continue
        sid = item.get("id")
        if not isinstance(sid, str) or not sid:
            _err(errors, w, "missing id")
        elif sid in seen_ids:
            _err(errors, w, f"duplicate id {sid}")
        else:
            seen_ids.add(sid)

        cs, ce = item.get("clipStart"), item.get("clipEnd")
        if not (_is_num(cs) and _is_num(ce)):
            _err(errors, w, "clipStart/clipEnd must be numbers")
        else:
            if cs < 0 or ce > duration + 1e-6:
                _err(errors, w, f"clip out of bounds [{cs}, {ce}] vs duration {duration:.2f}")
            if not cs < ce:
                _err(errors, w, f"clipStart must be < clipEnd ({cs} >= {ce})")

        sentence = item.get("sentence")
        full = item.get("fullSentence")
        answer = item.get("answer")
        for k, v in (("sentence", sentence), ("fullSentence", full), ("answer", answer)):
            if not isinstance(v, str) or not v.strip():
                _err(errors, w, f"missing/empty {k}")
        if isinstance(sentence, str) and "____" not in sentence:
            _err(errors, w, "sentence must contain ____")
        if isinstance(sentence, str) and isinstance(full, str) and isinstance(answer, str):
            expected = sentence.replace("____", answer)
            if expected != full:
                _err(errors, w, f"fullSentence mismatch: expected {expected!r} got {full!r}")
            if answer not in full:
                _err(errors, w, "answer must appear in fullSentence")

        choices = item.get("choices")
        if not isinstance(choices, list) or len(choices) != 4:
            _err(errors, w, "choices must contain exactly 4 options")
            choices = []
        tags: list[str] = []
        texts: list[str] = []
        for j, ch in enumerate(choices):
            if not isinstance(ch, dict):
                _err(errors, f"{w}.choices[{j}]", "must be an object")
                continue
            for k in ("text", "tag", "roast"):
                if not isinstance(ch.get(k), str):
                    _err(errors, f"{w}.choices[{j}]", f"missing string field {k}")
            tags.append(ch.get("tag", ""))
            texts.append((ch.get("text") or "").strip().lower())
            if ch.get("tag") != "exact" and not (ch.get("roast") or "").strip():
                _err(errors, f"{w}.choices[{j}]", "wrong option needs a non-empty roast")
        if len(texts) == 4 and len(set(texts)) != 4:
            _err(errors, w, "choice texts must be unique")
        if tags.count("exact") != 1:
            _err(errors, w, f"exactly one exact tag required (got {tags.count('exact')})")
        for required_tag in ("misheard", "chinglish", "context"):
            if tags.count(required_tag) != 1:
                _err(errors, w, f"exactly one {required_tag} tag required (got {tags.count(required_tag)})")
        exacts = [ch for ch in choices if isinstance(ch, dict) and ch.get("tag") == "exact"]
        if len(exacts) == 1 and isinstance(answer, str):
            if (exacts[0].get("text") or "") != answer:
                _err(errors, w, "exact choice text must equal answer")

        for k in ("meaningZh", "tipZh"):
            if not isinstance(item.get(k), str) or not item[k].strip():
                _err(errors, w, f"missing/empty {k}")

        # grounding: clip must overlap a real SRT line containing the answer phrase
        if _is_num(cs) and _is_num(ce) and isinstance(answer, str) and 0 <= cs < ce <= duration:
            overlaps = _overlapping_segments(segs, cs, ce)
            if not overlaps:
                _err(errors, w, "clip does not overlap any SRT segment")
            else:
                rx = flexible_regex(answer)
                if not any(rx.search(seg[2]) for seg in overlaps):
                    _err(errors, w, f"no overlapping SRT segment contains answer phrase {answer!r}")
            if not (5.0 <= ce - cs <= 14.0):
                print(f"  [warn] {slug} sniper {sid}: clip length {ce - cs:.2f}s outside ideal 5–14s")

        sniper_out.append({
            "id": sid,
            "clipStart": round(float(cs), 2) if _is_num(cs) else cs,
            "clipEnd": round(float(ce), 2) if _is_num(ce) else ce,
            "sentence": sentence,
            "fullSentence": full,
            "answer": answer,
            "choices": choices,
            "meaningZh": item.get("meaningZh"),
            "tipZh": item.get("tipZh"),
        })

    # ----- court -----
    court = cur.get("court")
    court_out = {}
    if not isinstance(court, dict):
        _err(errors, f"{slug}.court", "must be an object")
        court = {}
    for k in ("caseTitle", "caseIntro"):
        if not isinstance(court.get(k), str) or not court[k].strip():
            _err(errors, f"{slug}.court.{k}", "must be a non-empty string")
    opp = court.get("opponent")
    if not isinstance(opp, dict):
        _err(errors, f"{slug}.court.opponent", "must be an object")
        opp = {}
    for k in ("name", "role", "avatarEmoji", "openingLine"):
        if not isinstance(opp.get(k), str) or not opp[k].strip():
            _err(errors, f"{slug}.court.opponent.{k}", "must be a non-empty string")
    ranks = court.get("ranks")
    if not isinstance(ranks, dict):
        _err(errors, f"{slug}.court.ranks", "must be an object")
        ranks = {}
    for rk in ("S", "A", "B", "C"):
        rv = ranks.get(rk)
        if not isinstance(rv, dict) or not isinstance(rv.get("title"), str) or not rv["title"].strip() \
                or not isinstance(rv.get("roast"), str) or not rv["roast"].strip():
            _err(errors, f"{slug}.court.ranks.{rk}", "must have non-empty title and roast")

    rounds = court.get("rounds")
    rounds_out = []
    if not isinstance(rounds, list) or len(rounds) != 4:
        _err(errors, f"{slug}.court.rounds", f"must contain exactly 4 rounds (got {len(rounds) if isinstance(rounds, list) else type(rounds).__name__})")
        rounds = rounds if isinstance(rounds, list) else []
    rids = set()
    for i, rnd in enumerate(rounds):
        w = f"{slug}.court.rounds[{i}]"
        if not isinstance(rnd, dict):
            _err(errors, w, "must be an object")
            continue
        rid = rnd.get("id")
        if not isinstance(rid, str) or not rid:
            _err(errors, w, "missing id")
        elif rid in rids:
            _err(errors, w, f"duplicate id {rid}")
        else:
            rids.add(rid)
        for k in ("roundTitle", "sceneZh", "opponentLineEn", "opponentLineZh"):
            if not isinstance(rnd.get(k), str) or not rnd[k].strip():
                _err(errors, w, f"missing/empty {k}")
        ev = rnd.get("evidenceClip")
        if not isinstance(ev, dict):
            _err(errors, w, "missing evidenceClip")
            ev_out = {"start": ev, "end": None, "label": None}
        else:
            st, en = ev.get("start"), ev.get("end")
            if not (_is_num(st) and _is_num(en)):
                _err(errors, w, "evidenceClip start/end must be numbers")
                st, en = st, en
            else:
                if st < 0 or en > duration + 1e-6:
                    _err(errors, w, f"evidenceClip out of bounds [{st}, {en}] vs duration {duration:.2f}")
                if not st < en:
                    _err(errors, w, f"evidenceClip start must be < end ({st} >= {en})")
                elif 0 <= st < en <= duration:
                    overlaps = _overlapping_segments(segs, st, en)
                    if not overlaps:
                        _err(errors, w, "evidenceClip does not overlap any SRT segment")
                    if not (6.0 <= en - st <= 16.0):
                        print(f"  [warn] {slug} court {rid}: evidenceClip length {en - st:.2f}s outside ideal 6–16s")
            if not isinstance(ev.get("label"), str) or not ev["label"].strip():
                _err(errors, w, "evidenceClip.label must be a non-empty string")
            ev_out = {
                "start": round(float(st), 2) if _is_num(st) else st,
                "end": round(float(en), 2) if _is_num(en) else en,
                "label": ev.get("label"),
            }

        options = rnd.get("options")
        if not isinstance(options, list) or len(options) != 3:
            _err(errors, w, "options must contain exactly 3 choices")
            options = []
        verdicts: list[str] = []
        opt_ids: list[str] = []
        for j, opt in enumerate(options):
            ow = f"{w}.options[{j}]"
            if not isinstance(opt, dict):
                _err(errors, ow, "must be an object")
                continue
            for k in ("id", "phrase", "cardEn", "cardZh", "verdict", "reactionEn", "reactionZh", "explanationZh"):
                if not isinstance(opt.get(k), str) or not opt[k].strip():
                    _err(errors, ow, f"missing/empty {k}")
            opt_ids.append(opt.get("id", ""))
            verdict = opt.get("verdict")
            verdicts.append(verdict)
            if verdict not in ("hit", "cringe", "miss"):
                _err(errors, ow, f"invalid verdict {verdict!r}")
            dmg, self_dmg = opt.get("damage"), opt.get("selfDamage")
            if not (_is_num(dmg) and _is_num(self_dmg)):
                _err(errors, ow, "damage/selfDamage must be numbers")
            elif verdict == "hit":
                if dmg <= 0 or self_dmg != 0:
                    _err(errors, ow, "hit must have damage > 0 and selfDamage == 0")
            elif verdict in ("cringe", "miss"):
                if dmg != 0 or self_dmg <= 0:
                    _err(errors, ow, "cringe/miss must have damage == 0 and selfDamage > 0")
        if len(opt_ids) == 3 and len(set(opt_ids)) != 3:
            _err(errors, w, "option ids must be unique")
        if verdicts.count("hit") != 1:
            _err(errors, w, f"exactly one hit option required (got {verdicts.count('hit')})")
        if verdicts.count("cringe") != 1:
            _err(errors, w, f"exactly one cringe option required (got {verdicts.count('cringe')})")
        if verdicts.count("miss") != 1:
            _err(errors, w, f"exactly one miss option required (got {verdicts.count('miss')})")

        rounds_out.append({
            "id": rid,
            "roundTitle": rnd.get("roundTitle"),
            "sceneZh": rnd.get("sceneZh"),
            "opponentLineEn": rnd.get("opponentLineEn"),
            "opponentLineZh": rnd.get("opponentLineZh"),
            "evidenceClip": ev_out,
            "options": options,
        })

    court_out = {
        "caseTitle": court.get("caseTitle"),
        "caseIntro": court.get("caseIntro"),
        "opponent": opp,
        "rounds": rounds_out,
        "ranks": ranks,
    }

    # ----- echo -----
    echo_out = []
    echo = cur.get("echo")
    if not isinstance(echo, list) or len(echo) != 6:
        _err(errors, f"{slug}.echo", f"must be a list of exactly 6 items (got {len(echo) if isinstance(echo, list) else type(echo).__name__})")
        echo = echo if isinstance(echo, list) else []
    eids = set()
    for i, item in enumerate(echo):
        w = f"{slug}.echo[{i}]"
        if not isinstance(item, dict):
            _err(errors, w, "must be an object")
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or not eid:
            _err(errors, w, "missing id")
        elif eid in eids:
            _err(errors, w, f"duplicate id {eid}")
        else:
            eids.add(eid)
        for k in ("phrase", "meaningZh", "phoneticTip", "exampleEn"):
            if not isinstance(item.get(k), str) or not item[k].strip():
                _err(errors, w, f"missing/empty {k}")
        cs, ce = item.get("clipStart"), item.get("clipEnd")
        if not (_is_num(cs) and _is_num(ce)):
            _err(errors, w, "clipStart/clipEnd must be numbers")
        else:
            if cs < 0 or ce > duration + 1e-6:
                _err(errors, w, f"clip out of bounds [{cs}, {ce}] vs duration {duration:.2f}")
            if not cs < ce:
                _err(errors, w, f"clipStart must be < clipEnd ({cs} >= {ce})")
        tiles = item.get("tiles")
        phrase = item.get("phrase")
        if not isinstance(tiles, list) or not tiles or not all(isinstance(t, str) and t.strip() for t in tiles):
            _err(errors, w, "tiles must be a non-empty list of strings")
        elif isinstance(phrase, str):
            if " ".join(tiles).lower() != norm_phrase(phrase):
                _err(errors, w, f"tiles {tiles!r} do not reconstruct phrase {phrase!r}")
            if len(tiles) == 1 and " " in phrase.strip():
                _err(errors, w, "multi-word phrase should be split into multiple tiles")
            if len(tiles) < 2:
                print(f"  [warn] {slug} echo {eid}: single-tile puzzle for {phrase!r}")
        if _is_num(cs) and _is_num(ce) and isinstance(phrase, str) and 0 <= cs < ce <= duration:
            overlaps = _overlapping_segments(segs, cs, ce)
            if not overlaps:
                _err(errors, w, "clip does not overlap any SRT segment")
            else:
                rx = flexible_regex(phrase)
                if not any(rx.search(seg[2]) for seg in overlaps):
                    _err(errors, w, f"no overlapping SRT segment contains phrase {phrase!r}")
            if not (3.5 <= ce - cs <= 12.0):
                print(f"  [warn] {slug} echo {eid}: clip length {ce - cs:.2f}s outside ideal 3.5–12s")
        echo_out.append({
            "id": eid,
            "phrase": phrase,
            "meaningZh": item.get("meaningZh"),
            "phoneticTip": item.get("phoneticTip"),
            "exampleEn": item.get("exampleEn"),
            "clipStart": round(float(cs), 2) if _is_num(cs) else cs,
            "clipEnd": round(float(ce), 2) if _is_num(ce) else ce,
            "tiles": tiles,
        })

    pack = {
        "slug": slug,
        "number": ep["number"],
        "title": ep["title"],
        "shortTitle": cur.get("shortTitle"),
        "audio": ep["audio"],
        "notesHtml": f"notes/{slug}.html",
        "sourceLabel": ep.get("source_label") or ep.get("sourceLabel") or "",
        "sourceUrl": ep.get("source_url") or ep.get("sourceUrl") or "",
        "sniper": sniper_out,
        "court": court_out,
        "echo": echo_out,
    }
    return pack, errors


# ---------------------------------------------------------------------------
# Validation of generated packs (used by --check)
# ---------------------------------------------------------------------------


def validate_generated_pack(pack: dict, slug: str, duration: float,
                            segs: list[tuple[float, float, str]],
                            curated: bool) -> list[str]:
    errors: list[str] = []
    if pack.get("slug") != slug:
        _err(errors, slug, "pack slug mismatch")
    if not isinstance(pack.get("title"), str) or not pack["title"].strip():
        _err(errors, slug, "missing title")
    if not isinstance(pack.get("shortTitle"), str) or not pack["shortTitle"].strip():
        _err(errors, slug, "missing shortTitle")
    if not isinstance(pack.get("audio"), str) or not pack["audio"]:
        _err(errors, slug, "missing audio")
    if not isinstance(pack.get("notesHtml"), str) or not pack["notesHtml"]:
        _err(errors, slug, "missing notesHtml")

    # sniper
    sniper = pack.get("sniper")
    if not isinstance(sniper, list) or len(sniper) != 6:
        _err(errors, f"{slug}.sniper", f"must have 6 items (got {len(sniper) if isinstance(sniper, list) else '?'})")
        sniper = sniper if isinstance(sniper, list) else []
    sids = set()
    for i, it in enumerate(sniper):
        w = f"{slug}.sniper[{i}]"
        sid = it.get("id")
        if not isinstance(sid, str) or not sid or sid in sids:
            _err(errors, w, f"bad/duplicate id {sid!r}")
        sids.add(sid)
        cs, ce = it.get("clipStart"), it.get("clipEnd")
        if not (_is_num(cs) and _is_num(ce)) or not (0 <= cs < ce <= duration + 1e-6):
            _err(errors, w, f"bad clip bounds [{cs}, {ce}] for duration {duration:.2f}")
        if not isinstance(it.get("sentence"), str) or "____" not in it["sentence"]:
            _err(errors, w, "sentence must contain ____")
        answer = it.get("answer")
        full = it.get("fullSentence")
        if not isinstance(answer, str) or not answer.strip():
            _err(errors, w, "missing answer")
        if not isinstance(full, str) or not full.strip():
            _err(errors, w, "missing fullSentence")
        elif isinstance(answer, str) and isinstance(it.get("sentence"), str):
            if it["sentence"].replace("____", answer) != full:
                _err(errors, w, "fullSentence must equal sentence with ____ replaced by answer")
        choices = it.get("choices")
        if not isinstance(choices, list) or len(choices) != 4:
            _err(errors, w, "must have 4 choices")
        else:
            tags = [c.get("tag") for c in choices]
            if tags.count("exact") != 1:
                _err(errors, w, "exactly one exact choice required")
            if len(set(t.lower() for t in (c.get("text") or "" for c in choices))) != 4:
                _err(errors, w, "choice texts must be unique")
            ex = [c for c in choices if c.get("tag") == "exact"]
            if len(ex) == 1 and ex[0].get("text") != answer:
                _err(errors, w, "exact choice text must equal answer")
            for c in choices:
                if c.get("tag") != "exact" and not (c.get("roast") or "").strip():
                    _err(errors, w, "wrong choice missing roast")
        if not (isinstance(it.get("meaningZh"), str) and it["meaningZh"].strip()):
            _err(errors, w, "missing meaningZh")
        if not (isinstance(it.get("tipZh"), str) and it["tipZh"].strip()):
            _err(errors, w, "missing tipZh")
        if _is_num(cs) and _is_num(ce) and 0 <= cs < ce <= duration + 1e-6:
            overlaps = _overlapping_segments(segs, cs, ce)
            if not overlaps:
                _err(errors, w, "clip overlaps no SRT segment")
            if curated and isinstance(answer, str):
                rx = flexible_regex(answer)
                if overlaps and not any(rx.search(s[2]) for s in overlaps):
                    _err(errors, w, f"curated clip lacks real SRT phrase {answer!r}")

    # court
    court = pack.get("court")
    if not isinstance(court, dict):
        _err(errors, f"{slug}.court", "missing court")
        court = {}
    for k in ("caseTitle", "caseIntro"):
        if not (isinstance(court.get(k), str) and court[k].strip()):
            _err(errors, f"{slug}.court.{k}", "must be non-empty")
    opp = court.get("opponent") or {}
    for k in ("name", "role", "avatarEmoji", "openingLine"):
        if not (isinstance(opp.get(k), str) and opp[k].strip()):
            _err(errors, f"{slug}.court.opponent.{k}", "must be non-empty")
    ranks = court.get("ranks") or {}
    for rk in ("S", "A", "B", "C"):
        if not isinstance(ranks.get(rk), dict) or not ranks[rk].get("title") or not ranks[rk].get("roast"):
            _err(errors, f"{slug}.court.ranks.{rk}", "missing title/roast")
    rounds = court.get("rounds")
    if not isinstance(rounds, list) or len(rounds) != 4:
        _err(errors, f"{slug}.court.rounds", f"must have 4 rounds (got {len(rounds) if isinstance(rounds, list) else '?'})")
        rounds = rounds if isinstance(rounds, list) else []
    rids = set()
    for i, rnd in enumerate(rounds):
        w = f"{slug}.court.rounds[{i}]"
        rid = rnd.get("id")
        if not isinstance(rid, str) or not rid or rid in rids:
            _err(errors, w, f"bad/duplicate id {rid!r}")
        rids.add(rid)
        ev = rnd.get("evidenceClip") or {}
        st, en = ev.get("start"), ev.get("end")
        if not (_is_num(st) and _is_num(en)) or not (0 <= st < en <= duration + 1e-6):
            _err(errors, w, f"bad evidenceClip bounds [{st}, {en}] for duration {duration:.2f}")
        elif not ev.get("label"):
            _err(errors, w, "evidenceClip missing label")
        options = rnd.get("options")
        if not isinstance(options, list) or len(options) != 3:
            _err(errors, w, "must have 3 options")
            continue
        verdicts = [o.get("verdict") for o in options]
        if verdicts.count("hit") != 1:
            _err(errors, w, f"exactly one hit required (got {verdicts.count('hit')})")
        for o in options:
            if o.get("verdict") not in ("hit", "cringe", "miss"):
                _err(errors, w, f"bad verdict {o.get('verdict')!r}")
            for k in ("phrase", "cardEn", "cardZh", "reactionEn", "reactionZh", "explanationZh"):
                if not (isinstance(o.get(k), str) and o[k].strip()):
                    _err(errors, w, f"option missing {k}")
        if sorted(verdicts) != ["cringe", "hit", "miss"]:
            _err(errors, w, "options must be exactly one hit, one cringe, one miss")

    # echo
    echo = pack.get("echo")
    if not isinstance(echo, list) or len(echo) != 6:
        _err(errors, f"{slug}.echo", f"must have 6 items (got {len(echo) if isinstance(echo, list) else '?'})")
        echo = echo if isinstance(echo, list) else []
    eids = set()
    for i, it in enumerate(echo):
        w = f"{slug}.echo[{i}]"
        eid = it.get("id")
        if not isinstance(eid, str) or not eid or eid in eids:
            _err(errors, w, f"bad/duplicate id {eid!r}")
        eids.add(eid)
        cs, ce = it.get("clipStart"), it.get("clipEnd")
        if not (_is_num(cs) and _is_num(ce)) or not (0 <= cs < ce <= duration + 1e-6):
            _err(errors, w, f"bad clip bounds [{cs}, {ce}] for duration {duration:.2f}")
        for k in ("phrase", "meaningZh", "phoneticTip", "exampleEn"):
            if not (isinstance(it.get(k), str) and it[k].strip()):
                _err(errors, w, f"missing {k}")
        tiles = it.get("tiles")
        if not isinstance(tiles, list) or not tiles or not all(isinstance(t, str) and t.strip() for t in tiles):
            _err(errors, w, "tiles must be non-empty list of strings")
        elif isinstance(it.get("phrase"), str):
            if " ".join(tiles).lower() != norm_phrase(it["phrase"]):
                _err(errors, w, "tiles do not reconstruct phrase")
        if _is_num(cs) and _is_num(ce) and 0 <= cs < ce <= duration + 1e-6:
            overlaps = _overlapping_segments(segs, cs, ce)
            if not overlaps:
                _err(errors, w, "clip overlaps no SRT segment")
            if curated and isinstance(it.get("phrase"), str):
                rx = flexible_regex(it["phrase"])
                if overlaps and not any(rx.search(s[2]) for s in overlaps):
                    _err(errors, w, f"curated clip lacks real SRT phrase {it['phrase']!r}")
    return errors


def validate_curated_schema(ep: dict, cur: dict, duration: float,
                            segs: list[tuple[float, float, str]]) -> list[str]:
    """Full strict schema validation for curated source before writing."""
    pack, errors = merge_and_validate_curated(ep, cur, duration, segs)
    if not errors:
        errors.extend(validate_generated_pack(pack, ep["slug"], duration, segs, curated=True))
    return errors


# ---------------------------------------------------------------------------
# Build orchestration
# ---------------------------------------------------------------------------


def load_curated() -> dict:
    if not CURATED_PATH.exists():
        return {"version": "1.0", "episodes": {}}
    data = json.loads(CURATED_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("episodes"), dict):
        raise ValueError(f"{CURATED_PATH} must be an object with an 'episodes' object")
    return data


def build_all(write: bool = True, verbose: bool = True) -> dict:
    raw_eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    curated = load_curated()
    curated_eps = curated.get("episodes", {})
    generated_at = dt.datetime.now(TZ_CN).isoformat(timespec="seconds")

    packs: dict[str, dict] = {}
    manifest_entries: list[dict] = []
    all_errors: list[str] = []

    for ep in raw_eps:
        slug = ep["slug"]
        audio_path = ROOT / ep["audio"]
        if not audio_path.exists():
            raise FileNotFoundError(f"Missing audio file for {slug}: {audio_path}")
        duration = round(audio_duration(audio_path), 2)
        segs = parse_srt(ROOT / ep["srt"])
        notes_path = ROOT / ep["notes"]
        notes = parse_notes(notes_path.read_text(encoding="utf-8")) if notes_path.exists() else {"echo": [], "idioms": []}

        is_curated = slug in curated_eps
        if is_curated:
            pack, errors = merge_and_validate_curated(ep, curated_eps[slug], duration, segs)
            all_errors.extend(errors)
            if not errors:
                pack_errors = validate_generated_pack(pack, slug, duration, segs, curated=True)
                all_errors.extend(pack_errors)
        else:
            pack = generate_fallback_pack(ep, duration, segs, notes)
            pack_errors = validate_generated_pack(pack, slug, duration, segs, curated=False)
            all_errors.extend(pack_errors)

        echo_start = find_echo_start_s(ep, segs)
        packs[slug] = pack
        manifest_entries.append({
            "number": ep["number"],
            "slug": slug,
            "title": ep["title"],
            "shortTitle": pack.get("shortTitle"),
            "themeTag": curated_eps.get(slug, {}).get("themeTag") or "热点深聊",
            "difficulty": curated_eps.get(slug, {}).get("difficulty") or "B1",
            "audio": ep["audio"],
            "notesHtml": f"notes/{slug}.html",
            "duration_s": duration,
            "echo_start_s": echo_start,
            "phrases": ep.get("phrases", []),
            "dataFile": f"play-data/{slug}.json",
            "curated": is_curated,
            "counts": {
                "sniper": len(pack.get("sniper", [])),
                "court": len(pack.get("court", {}).get("rounds", [])),
                "echo": len(pack.get("echo", [])),
            },
        })

    if all_errors:
        msg = "Validation failed:\n  - " + "\n  - ".join(all_errors)
        raise ValueError(msg)

    manifest_entries.sort(key=lambda x: x["number"], reverse=True)
    manifest = {
        "version": "1.0",
        "generatedAt": generated_at,
        "episodes": manifest_entries,
    }

    if write:
        PLAY_DIR.mkdir(exist_ok=True)
        for slug, pack in packs.items():
            path = PLAY_DIR / f"{slug}.json"
            path.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if verbose:
            print(f"[games] Built {len(packs)} episode packs -> {PLAY_DIR.relative_to(ROOT)}/")
            for m in manifest_entries:
                tag = "curated" if m["curated"] else "auto"
                print(f"  {m['slug']}: {m['shortTitle']} | {m['themeTag']} | {m['difficulty']} | "
                      f"sniper={m['counts']['sniper']} court={m['counts']['court']} echo={m['counts']['echo']} [{tag}]")

    return {"manifest": manifest, "packs": packs, "episodes": raw_eps, "manifest_entries": manifest_entries}


def anti_cheat_stats(packs: dict[str, dict], manifest_entries: list[dict]) -> dict:
    """Compute permanent anti-cheat metrics over curated packs.

    Gate A: court cardZh must never contain the spoiler label 中式直译.
    Gate B: hit cardEn may be strictly longest in at most 50% of court rounds.
    Gate C: sniper context distractors must not reuse a sibling answer.
    """
    total_rounds = hit_longest = spoiler_zh = 0
    total_sniper = ctx_reuse = 0
    curated_slugs = {m["slug"] for m in manifest_entries if m.get("curated")}
    for slug, pack in packs.items():
        answers = {
            str(s.get("answer", "")).strip().lower()
            for s in pack.get("sniper", [])
        }
        for s in pack.get("sniper", []):
            ans = str(s.get("answer", "")).strip().lower()
            for c in s.get("choices", []):
                if c.get("tag") == "context":
                    if slug in curated_slugs:
                        total_sniper += 1
                        txt = str(c.get("text", "")).strip().lower()
                        if txt in answers and txt != ans:
                            ctx_reuse += 1
        for r in pack.get("court", {}).get("rounds", []):
            opts = r.get("options", [])
            # Gate A applies to every court option, curated or fallback.
            for o in opts:
                if "中式直译" in str(o.get("cardZh", "")):
                    spoiler_zh += 1
            if slug not in curated_slugs:
                continue
            total_rounds += 1
            lens = {o.get("verdict"): len(str(o.get("cardEn", ""))) for o in opts}
            hit_len = lens.get("hit", 0)
            other_max = max([v for k, v in lens.items() if k != "hit"] or [0])
            if hit_len > other_max:
                hit_longest += 1
    return {
        "total_rounds": total_rounds,
        "hit_longest": hit_longest,
        "hit_longest_ratio": (hit_longest / total_rounds) if total_rounds else 0.0,
        "spoiler_zh": spoiler_zh,
        "total_sniper": total_sniper,
        "ctx_reuse": ctx_reuse,
        "ctx_reuse_ratio": (ctx_reuse / total_sniper) if total_sniper else 0.0,
    }


def check_all(verbose: bool = True) -> list[str]:
    """Strict --check: validate curated + generated packs + on-disk outputs."""
    errors: list[str] = []
    raw_eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    curated = load_curated()
    curated_eps = curated.get("episodes", {})

    # Hard requirement for the shipped catalog: EP01–EP08 must be handcrafted.
    for ep in raw_eps:
        if ep["number"] <= 8 and ep["slug"] not in curated_eps:
            _err(errors, ep["slug"], "EP01–EP08 must be handcrafted in play-data/curated.json (curated=true)")

    if not MANIFEST_PATH.exists():
        errors.append(f"Missing {MANIFEST_PATH.relative_to(ROOT)}; run build_game_data.py first")
        return errors

    built = build_all(write=False, verbose=False)
    manifest = built["manifest"]

    disk_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    for key in ("version", "generatedAt", "episodes"):
        if key not in disk_manifest:
            errors.append(f"manifest missing key {key}")
    disk_by_slug = {m.get("slug"): m for m in disk_manifest.get("episodes", [])}

    numbers = [m["number"] for m in manifest["episodes"]]
    if numbers != sorted(numbers, reverse=True):
        errors.append("manifest episodes must be sorted newest first (number descending)")

    for m in manifest["episodes"]:
        slug = m["slug"]
        data_path = ROOT / m["dataFile"]
        if not data_path.exists():
            errors.append(f"{slug}: missing data file {m['dataFile']}")
            continue
        disk_pack = json.loads(data_path.read_text(encoding="utf-8"))
        if disk_pack != built["packs"][slug]:
            errors.append(f"{slug}: on-disk {m['dataFile']} is stale; rebuild with build_game_data.py")
        dm = disk_by_slug.get(slug)
        if not dm:
            errors.append(f"{slug}: missing from manifest.json")
        else:
            for k in ("number", "slug", "title", "shortTitle", "themeTag", "difficulty", "audio",
                      "notesHtml", "duration_s", "echo_start_s", "phrases", "dataFile", "curated", "counts"):
                if k not in dm:
                    errors.append(f"{slug}: manifest entry missing {k}")
            if dm.get("counts") != m["counts"]:
                errors.append(f"{slug}: manifest counts mismatch {dm.get('counts')} vs {m['counts']}")
            if dm.get("curated") != m["curated"]:
                errors.append(f"{slug}: manifest curated flag mismatch")
        if m["curated"]:
            if not isinstance(m.get("themeTag"), str) or not m["themeTag"]:
                errors.append(f"{slug}: curated episode missing themeTag")
            if not isinstance(m.get("difficulty"), str) or not m["difficulty"]:
                errors.append(f"{slug}: curated episode missing difficulty")

    # Permanent 100x anti-cheat gates (curated episodes).
    gates = anti_cheat_stats(built["packs"], manifest["episodes"])
    if gates["spoiler_zh"] > 0:
        errors.append(
            f"Anti-cheat Gate A failed: {gates['spoiler_zh']} court cardZh still contain '中式直译'"
        )
    if gates["hit_longest_ratio"] > 0.50:
        errors.append(
            f"Anti-cheat Gate B failed: hit cardEn is strictly longest in "
            f"{gates['hit_longest']}/{gates['total_rounds']} court rounds "
            f"({gates['hit_longest_ratio']:.1%}), limit 50%"
        )
    if gates["ctx_reuse_ratio"] > 0.10:
        errors.append(
            f"Anti-cheat Gate C failed: {gates['ctx_reuse']}/{gates['total_sniper']} "
            f"sniper context distractors reuse a sibling answer "
            f"({gates['ctx_reuse_ratio']:.1%}), limit 10%"
        )
    elif gates["ctx_reuse"] > 0:
        print(
            f"[WARN] Anti-cheat Gate C: {gates['ctx_reuse']}/{gates['total_sniper']} "
            f"sniper context distractors reuse a sibling answer "
            f"({gates['ctx_reuse_ratio']:.1%})"
        )

    if errors:
        return errors

    if verbose:
        curated_n = sum(1 for m in manifest["episodes"] if m["curated"])
        auto_n = len(manifest["episodes"]) - curated_n
        print(f"[OK] --check passed: {len(manifest['episodes'])} episodes "
              f"({curated_n} curated, {auto_n} auto-fallback).")
        print(f"[gates] hit-strictly-longest={gates['hit_longest']}/{gates['total_rounds']} "
              f"({gates['hit_longest_ratio']:.1%}) | cardZh-中式直译={gates['spoiler_zh']}/{gates['total_rounds']} "
              f"| sniper-context-reuse={gates['ctx_reuse']}/{gates['total_sniper']}")
        for m in manifest["episodes"]:
            e = m["echo_start_s"]
            echo_txt = f"{e:.2f}s" if isinstance(e, (int, float)) else "n/a"
            print(f"  {m['slug']}: curated={m['curated']} | {m['counts']['sniper']}/{m['counts']['court']}/{m['counts']['echo']} "
                  f"| dur={m['duration_s']:.2f}s | echo_start={echo_txt} | {m['themeTag']} {m['difficulty']}")
    return []


def self_test_fallback(verbose: bool = True) -> list[str]:
    """Simulate an uncurated EP09+ in memory using real EP08 material (writes nothing)."""
    raw_eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    src = next(e for e in raw_eps if e["slug"] == "ep08")
    fake = dict(src)
    fake.update({
        "number": 99,
        "slug": "ep99",
        "title": "EP99｜模拟未策展新单集",
        "shortTitle": "模拟新单集",
    })
    duration = round(audio_duration(ROOT / src["audio"]), 2)
    segs = parse_srt(ROOT / src["srt"])
    notes = parse_notes((ROOT / src["notes"]).read_text(encoding="utf-8"))
    pack = generate_fallback_pack(fake, duration, segs, notes)
    errors = validate_generated_pack(pack, "ep99", duration, segs, curated=False)
    if errors:
        return errors
    assert len(pack["sniper"]) == 6 and len(pack["court"]["rounds"]) == 4 and len(pack["echo"]) == 6
    for s in pack["sniper"]:
        assert s["sentence"].count("____") == 1
        assert s["sentence"].replace("____", s["answer"]) == s["fullSentence"]
        assert sum(1 for c in s["choices"] if c["tag"] == "exact") == 1
    for r in pack["court"]["rounds"]:
        assert sum(1 for o in r["options"] if o["verdict"] == "hit") == 1
    for e in pack["echo"]:
        assert " ".join(e["tiles"]).lower() == norm_phrase(e["phrase"])
    if verbose:
        print("[OK] --self-test-fallback passed: simulated uncurated ep99 generated "
              f"6 sniper / 4 court / 6 echo with valid timestamps (no files written).")
        for s in pack["sniper"][:3]:
            print(f"  sniper {s['id']}: {s['answer']!r} @ {s['clipStart']}-{s['clipEnd']} "
                  f"choices={[c['tag'] for c in s['choices']]}")
        for e in pack["echo"][:3]:
            print(f"  echo   {e['id']}: {e['phrase']!r} @ {e['clipStart']}-{e['clipEnd']} tiles={e['tiles']}")
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build 《海鸥英语游乐场》 game data packs")
    parser.add_argument("--check", action="store_true", help="Strictly validate curated content and generated outputs")
    parser.add_argument("--self-test-fallback", action="store_true",
                        help="Simulate an uncurated EP09+ pack in memory and validate it")
    args = parser.parse_args(argv)

    if args.self_test_fallback:
        errors = self_test_fallback()
        if errors:
            print("[FAIL] --self-test-fallback failed:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        return 0

    if args.check:
        # First run the in-memory EP09+ fallback self-test so --check covers it too.
        fb_errors = self_test_fallback(verbose=False)
        if fb_errors:
            print("[FAIL] fallback self-test failed:", file=sys.stderr)
            for e in fb_errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        errors = check_all(verbose=True)
        if errors:
            print("[FAIL] --check failed:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        return 0

    try:
        build_all(write=True, verbose=True)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
