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
import hashlib
import itertools
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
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
    "accountable": "a countable", "personhood": "person head",
    "empathy": "sympathy", "liability": "lie ability",
    "spectrum": "spectacular", "patchwork": "patch work",
    "rules": "ruler", "edge": "egg", "wallet": "wall it",
    "forth": "fourth", "shield": "shell", "brace": "brace it",
}


def _respell_misheard_word(word: str) -> str:
    """Deterministic awkward phonetic respelling; never a Spoonerism."""
    original = word
    s = word.lower()
    s = s.replace("ph", "f")
    s = s.replace("tion", "shun")
    s = re.sub(r"c(?=[eiy])", "s", s)
    s = re.sub(r"c(?!h)", "k", s)
    s = s.replace("qu", "kw").replace("ck", "k").replace("dge", "j")
    if s == original.lower():
        for a, b in (("a", "ah"), ("e", "eh"), ("i", "ih"), ("o", "oh"), ("u", "uh")):
            if a in s:
                s = s.replace(a, b, 1)
                break
    if s == original.lower():
        s = original.lower() + "eh"
    return s


def soundalike_variant(phrase: str) -> str:
    """Near-homophone distractor without goofy Spoonerisms."""
    words = phrase.split()
    for idx in range(len(words) - 1, -1, -1):
        core = re.sub(r"[^A-Za-z]", "", words[idx]).lower()
        if core in SOUND_MAP:
            repl = SOUND_MAP[core]
            words[idx] = words[idx][: len(words[idx]) - len(core)] + repl if len(words[idx]) >= len(core) else repl
            result = " ".join(words)
            if result.lower() != phrase.lower():
                return result
    # Fallback: awkward phonetic respelling of the longest content word.
    candidates = [
        (len(re.sub(r"[^A-Za-z]", "", w)), i)
        for i, w in enumerate(words)
        if len(re.sub(r"[^A-Za-z]", "", w)) >= 4
    ]
    if candidates:
        candidates.sort(key=lambda x: (-x[0], x[1]))
        idx = candidates[0][1]
        core = re.sub(r"[^A-Za-z]", "", words[idx])
        miss = _respell_misheard_word(core)
        if miss.lower() != core.lower():
            words[idx] = words[idx].replace(core, miss)
            result = " ".join(words)
            if result.lower() != phrase.lower() and phrase.lower() not in result.lower():
                return result
    # Last resort: add a wrong schwa-like tail to one word without Spoonerism.
    if words:
        words[-1] = words[-1] + "uh"
        result = " ".join(words)
        if result.lower() != phrase.lower():
            return result
    return "mumble " + phrase


CHINGLISH_WORDS = {
    "privacy": "private", "safeguards": "safe guards", "open": "public open",
    "letter": "speak letter", "twice": "two times", "rate": "speed",
    "inflation": "money up", "sticker": "paper sticker", "shock": "surprise",
    "price": "price", "transparency": "open clear", "marital": "marriage",
    "assets": "money things", "corporate": "company", "ownership": "belong to who",
    "legal": "law", "saga": "long story", "pull": "use", "stops": "all power",
    "expense": "cost", "break": "open", "bank": "money bag", "loss": "lose money",
    "leader": "goods", "knock": "one thing after one thing", "effect": "effect",
    "hold": "make", "accountable": "take the account",
    "back": "go and come", "forth": "talking", "clog": "block", "lines": "phone road",
    "on": "for", "our": "we", "behalf": "body", "at": "in", "stake": "risk line",
    "cutting": "front knife", "edge": "line", "solicit": "ask people feel sorry",
    "empathy": "sympathy", "somebody": "someone body", "from": "come from",
    "personhood": "person status", "shield": "block board",
    "liability": "pay responsibility", "across": "cross over",
    "political": "politic talk", "spectrum": "light range",
    "patchwork": "patch cloth", "rules": "rule papers",
    "wallet": "money bag", "brace": "prepare for", "impact": "hit",
}


def chinglish_variant(phrase: str) -> str:
    words = phrase.split()
    mapped = []
    for w in words:
        lw = re.sub(r"[^a-zA-Z]", "", w).lower()
        mapped.append(CHINGLISH_WORDS.get(lw, w))
    result = " ".join(mapped).strip()
    # Never emit a "say ..." spoiler or an option containing the exact answer.
    if not re.search(r"[A-Za-z]", result) or result.lower() == phrase.lower() or phrase.lower() in result.lower():
        rev = " ".join(reversed(words))
        if rev.lower() != phrase.lower() and phrase.lower() not in rev.lower():
            result = rev
        else:
            result = "the " + " the ".join(words) + " thing"
            if phrase.lower() in result.lower():
                result = " ".join(w[::-1] if len(w) > 3 else w for w in words)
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


def _is_multiword_phrase(phrase: str) -> bool:
    return len(tokenize_phrase(phrase)) >= 2


def _srt_multiword_candidates(segs, exclude_keys: set[str]):
    """Find real repeated 2–3 word spoken phrases in the SRT body."""
    counts: Counter[str] = Counter()
    first_idx: dict[str, int] = {}
    for i, (_a, _b, txt) in enumerate(segs):
        words = [w.lower() for w in re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", txt)]
        for n in (2, 3):
            for j in range(len(words) - n + 1):
                seq = words[j:j + n]
                if any(w in STOPWORDS or len(w) < 3 for w in seq):
                    continue
                if len(set(seq)) < 2:
                    continue
                phrase = " ".join(seq)
                if norm_phrase(phrase) in exclude_keys:
                    continue
                counts[phrase] += 1
                if phrase not in first_idx:
                    first_idx[phrase] = i
    ranked = [(cnt, phrase, first_idx[phrase]) for phrase, cnt in counts.items() if cnt >= 2]
    ranked.sort(key=lambda x: (-x[0], x[1]))
    return ranked


def generate_fallback_pack(ep: dict, duration: float, segs: list[tuple[float, float, str]],
                           notes: dict) -> dict:
    slug = ep["slug"]

    # Real multi-word phrases available for context distractors.
    context_pool: list[dict] = []
    context_seen: set[str] = set()
    for item in list(notes.get("echo", [])) + list(notes.get("idioms", [])):
        phrase, _seg_i, _method = pick_phrase_variant(item["phrase"], segs)
        key = norm_phrase(phrase)
        if not _is_multiword_phrase(phrase) or key in context_seen:
            continue
        context_seen.add(key)
        context_pool.append({
            "phrase": phrase,
            "meaningZh": item.get("meaningZh") or "本期表达",
        })
    for item in ep.get("phrases", []):
        phrase, _seg_i, _method = pick_phrase_variant(item, segs)
        key = norm_phrase(phrase)
        if not _is_multiword_phrase(phrase) or key in context_seen:
            continue
        context_seen.add(key)
        context_pool.append({"phrase": phrase, "meaningZh": "本期重点表达"})

    # Build the 6 target phrases (all multi-word): 3 echo + 3 idioms from notes.
    targets: list[dict] = []
    seen: set[str] = set()

    def _add_target(phrase: str, seg_i: int, method: str, meaning: str,
                    tip: str, example: str, is_echo: bool) -> None:
        if len(targets) >= 6 or not _is_multiword_phrase(phrase):
            return
        key = norm_phrase(phrase)
        if key in seen:
            return
        seen.add(key)
        targets.append({
            "phrase": phrase, "meaningZh": meaning, "phoneticTip": tip,
            "exampleEn": example, "segIdx": seg_i, "match": method, "isEcho": is_echo,
        })

    echo_meaning = (notes.get("echo") or [{}])[0].get("meaningZh", "本期高频表达")
    for item in notes.get("echo", [])[:3]:
        phrase, seg_i, method = pick_phrase_variant(item["phrase"], segs)
        _add_target(
            phrase, seg_i, method,
            item.get("meaningZh") or "本期重点表达",
            item.get("phoneticTip") or "注意关键词重音与连读，跟读时放慢半拍。",
            item.get("exampleEn") or "", True,
        )

    for item in ep.get("phrases", []):
        if len(targets) >= 3:
            break
        phrase, seg_i, method = pick_phrase_variant(item, segs)
        _add_target(phrase, seg_i, method, echo_meaning,
                    "注意关键词重音与连读，跟读时放慢半拍。", "", True)

    for item in notes.get("idioms", []):
        if len(targets) >= 6:
            break
        phrase, seg_i, method = pick_phrase_variant(item["phrase"], segs)
        _add_target(
            phrase, seg_i, method,
            item.get("meaningZh") or "本期高频地道表达",
            "重音落在核心实词上，虚词轻读，跟读时注意节奏。", "", False,
        )

    # Last-resort fill from episode phrases if notes were incomplete.
    for item in ep.get("phrases", []):
        if len(targets) >= 6:
            break
        phrase, seg_i, method = pick_phrase_variant(item, segs)
        _add_target(phrase, seg_i, method, "本期重点表达",
                    "注意关键词重音与连读。", "", False)

    # If still short, pick real distinct multi-word spoken phrases from the SRT.
    if len(targets) < 6:
        used_keys = {norm_phrase(t["phrase"]) for t in targets}
        for _cnt, phrase, seg_i in _srt_multiword_candidates(segs, used_keys):
            if len(targets) >= 6:
                break
            _add_target(phrase, seg_i, "srt_ngram", "本期原声高频搭配",
                        "注意关键词重音与连读，跟读时放慢半拍。", "", False)

    if len(targets) < 6:
        raise RuntimeError(
            f"[{slug}] auto-fallback needs 6 multi-word phrases, found {len(targets)}; "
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
    target_keys = {norm_phrase(t["phrase"]) for t in targets}
    for i, t in enumerate(targets):
        phrase = t["phrase"]
        mis = soundalike_variant(phrase)
        if mis.lower() == phrase.lower() or phrase.lower() in mis.lower():
            mis = phrase + "-ish"
        ching = chinglish_variant(phrase)
        if ching.lower() in {phrase.lower(), mis.lower()} or phrase.lower() in ching.lower():
            ching = "the " + " the ".join(phrase.split()) + " thing"
        # Prefer a real note phrase that is NOT one of the 6 sibling answers.
        ctx_pool = [c for c in context_pool
                    if norm_phrase(c["phrase"]) not in target_keys
                    and norm_phrase(c["phrase"]) != norm_phrase(phrase)]
        if not ctx_pool:
            ctx_pool = [c for c in context_pool if norm_phrase(c["phrase"]) != norm_phrase(phrase)]
        if ctx_pool:
            other = ctx_pool[i % len(ctx_pool)]
        else:
            other = {"phrase": "another episode topic", "meaningZh": "另一个话题"}
        texts = {phrase.lower(), mis.lower(), ching.lower(), other["phrase"].lower()}
        if len(texts) < 4:
            other = {"phrase": "another episode topic", "meaningZh": "另一个话题"}
            texts = {phrase.lower(), mis.lower(), ching.lower(), other["phrase"].lower()}
        if len(texts) < 4:
            ching = "the " + " the ".join(phrase.split()) + " thing"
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
        if ching.lower() == cringe_t["phrase"].lower() or cringe_t["phrase"].lower() in ching.lower():
            ching = "the " + " the ".join(cringe_t["phrase"].split()) + " thing"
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
                    "cardEn": f"{ching} — is that the right wording?",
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
        "gameAudio": f"audio-game/{slug}.mp3",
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
        "gameAudio": f"audio-game/{slug}.mp3",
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
    if not isinstance(pack.get("gameAudio"), str) or not pack["gameAudio"]:
        _err(errors, slug, "missing gameAudio")
    elif pack["gameAudio"] != f"audio-game/{slug}.mp3":
        _err(errors, slug, f"gameAudio must be audio-game/{slug}.mp3 (got {pack['gameAudio']!r})")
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
# v2 deterministic SRT anchor-pair engine
# ---------------------------------------------------------------------------

DISCOURSE_FILLERS = {"and", "so", "right", "yeah", "well", "okay", "but"}
TRAILING_DANGLE = {
    "a", "an", "the", "of", "for", "to", "in", "on", "at", "by", "with",
    "from", "and", "or", "but", "as", "is", "are", "was", "were", "that",
    "this", "their", "your", "our", "my", "his", "her", "its", "if", "so",
    "into", "about", "know", "you", "do",
}
LEADING_DANGLE = {
    "and", "or", "but", "so", "yeah", "right", "okay", "ok", "oh", "well",
    "um", "uh", "actually", "furthermore", "because", "of", "to", "for", "like",
    "mean",
}
PAREN_EXTRA_FORBIDDEN_FIRST = {
    "for", "of", "to", "in", "on", "at", "with", "from", "by", "as",
    "sth", "sb", "someone", "something",
}
STOPWORDS_V2 = STOPWORDS | {
    "and", "so", "right", "yeah", "well", "okay", "but", "that", "this",
    "these", "those", "there", "here", "they", "them", "their", "theirs",
    "have", "has", "had", "having", "will", "would", "could", "should",
    "can", "may", "might", "must", "about", "because", "what", "when",
    "where", "which", "who", "whom", "whose", "why", "how", "then",
    "than", "also", "even", "still", "only", "much", "many", "more",
    "most", "some", "any", "all", "each", "every", "other", "another",
    "such", "very", "really", "just", "like", "know", "think", "mean",
    "going", "gonna", "wanna", "want", "said", "says", "say", "saying",
    "make", "makes", "made", "does", "did", "done", "doing", "been",
    "being", "were", "was", "are", "is", "am", "be", "not", "no",
    "yes", "from", "into", "over", "under", "again", "once", "out",
    "off", "down", "upon", "with", "within", "without", "through",
    "during", "before", "after", "above", "below", "between", "among",
    "against", "across", "behind", "beyond", "around", "along", "while",
    "although", "though", "however", "actually", "basically", "literally",
    "totally", "pretty", "quite", "maybe", "perhaps", "probably", "sure",
    "course", "thing", "things", "stuff", "people", "person", "way",
    "ways", "time", "times", "good", "great", "little", "big", "long",
    "new", "old", "first", "second", "third", "last", "next", "back",
    "forth", "something", "somebody", "someone", "anything", "everything",
}
ONE_WORD_FORBIDDEN = STOPWORDS_V2 | {
    "a", "an", "the", "of", "for", "to", "in", "on", "at", "by", "with",
    "from", "and", "or", "but", "as", "is", "are", "was", "were", "that",
    "this", "their", "your", "our", "my", "his", "her", "its", "if", "so",
    "into", "about", "sth", "sb", "someone", "something", "know", "you", "do",
}
NEGATION_TOKENS = {
    "not", "no", "never", "hardly", "without", "none", "nothing", "nobody",
    "neither", "nor", "cannot", "cant", "dont", "doesnt", "didnt", "isnt",
    "arent", "wasnt", "werent", "wont", "wouldnt", "couldnt", "shouldnt",
    "hasnt", "havent", "hadnt", "aint",
}
WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*")
ANCHOR_RE = re.compile(r"^[a-z]{5,}$")
SMART_PUNCT = set("’‘“”…—–")
_IRREGULAR_FORMS = {
    "run": ["ran"], "take": ["took", "taken"], "hold": ["held"],
    "break": ["broke", "broken"], "get": ["got", "gotten"],
    "give": ["gave", "given"], "make": ["made"], "say": ["said"],
    "find": ["found"], "buy": ["bought"], "bring": ["brought"],
    "think": ["thought"], "keep": ["kept"], "stand": ["stood"],
    "understand": ["understood"], "lose": ["lost"], "pay": ["paid"],
    "sell": ["sold"], "tell": ["told"], "meet": ["met"], "leave": ["left"],
    "feel": ["felt"], "build": ["built"], "send": ["sent"],
    "spend": ["spent"], "begin": ["began", "begun"], "drive": ["drove", "driven"],
}
_WORD_FORMS_CACHE: dict[str, frozenset[str]] = {}


def _match_tokens(text: str) -> list[str]:
    s = unicodedata.normalize("NFKC", text).lower()
    s = s.replace("’", "'").replace("‘", "'")
    s = re.sub(r"[–—−]", "-", s)
    s = s.replace("'", "")
    s = re.sub(r"[-_/]+", " ", s)
    return re.findall(r"[a-z0-9]+", s)


def _word_forms(word: str) -> frozenset[str]:
    cached = _WORD_FORMS_CACHE.get(word)
    if cached is not None:
        return cached
    if not word.isalpha():
        forms = frozenset({word})
        _WORD_FORMS_CACHE[word] = forms
        return forms
    bases = {word}
    if word.endswith("ies") and len(word) > 3:
        bases.add(word[:-3] + "y")
    if word.endswith("ied") and len(word) > 3:
        bases.add(word[:-3] + "y")
    if word.endswith("es") and len(word) > 2:
        bases.add(word[:-2])
        bases.add(word[:-1])
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 2:
        bases.add(word[:-1])
    if word.endswith("ed") and len(word) > 2:
        bases.add(word[:-2])
        bases.add(word[:-1])
    if word.endswith("ing") and len(word) > 3:
        bases.add(word[:-3])
        bases.add(word[:-3] + "e")
    forms = {word}
    for b in list(bases):
        if not b:
            continue
        forms.add(b)
        forms.update(_IRREGULAR_FORMS.get(b, []))
        forms.add(b + "s")
        forms.add(b + "es")
        if b.endswith("e"):
            forms.add(b + "d")
            forms.add(b[:-1] + "ing")
        else:
            forms.add(b + "ed")
            forms.add(b + "ing")
        if b.endswith("y") and len(b) > 1 and b[-2] not in "aeiou":
            forms.add(b[:-1] + "ies")
            forms.add(b[:-1] + "ied")
        if b.endswith(("s", "x", "z", "ch", "sh")):
            forms.add(b + "es")
        if b.endswith("fe") and len(b) > 2:
            forms.add(b[:-2] + "ves")
        elif b.endswith("f") and len(b) > 2:
            forms.add(b[:-1] + "ves")
        if (len(b) >= 3 and b[-1] not in "aeiouwxy" and b[-2] in "aeiou"
                and b[-3] not in "aeiou"):
            forms.add(b + b[-1] + "ed")
            forms.add(b + b[-1] + "ing")
    result = frozenset(forms)
    _WORD_FORMS_CACHE[word] = result
    return result


def _note_entry_match(text_tokens: list[str], entry: dict) -> str:
    best: tuple[int, int] | None = None
    for vtoks in entry["variants"]:
        n = len(vtoks)
        if n == 0 or n > len(text_tokens):
            continue
        forms_list = [_word_forms(w) for w in vtoks]
        neg_in_phrase = any(w in NEGATION_TOKENS for w in vtoks)
        for i in range(len(text_tokens) - n + 1):
            if not neg_in_phrase and i > 0:
                prev = text_tokens[max(0, i - 2):i]
                if any(t in NEGATION_TOKENS for t in prev):
                    continue
            ok = True
            for j, w in enumerate(vtoks):
                if text_tokens[i + j] not in forms_list[j]:
                    ok = False
                    break
            if not ok:
                continue
            exact = tuple(text_tokens[i:i + n]) == vtoks
            cand = (2 if exact else 1, n)
            if best is None or cand > best:
                best = cand
    if best is None:
        return "none"
    return "exact" if best[0] == 2 else "inflected"


def _match_note_tokens(text_tokens: list[str], catalog: dict) -> tuple[str | None, str]:
    best: tuple[tuple[int, int], str, str] | None = None
    for nid in sorted(catalog):
        entry = catalog[nid]
        m = _note_entry_match(text_tokens, entry)
        if m == "none":
            continue
        max_len = max(len(v) for v in entry["variants"])
        score = (2 if m == "exact" else 1, max_len)
        if best is None or score > best[0]:
            best = (score, nid, m)
    if best is None:
        return None, "none"
    return best[1], best[2]


def _note_variants_from_raw(raw_phrase: str, curated_seed: bool) -> tuple[list[tuple[str, ...]], set[tuple[str, ...]], list[str], str]:
    """Extract note variants, rejecting bogus 1-word preposition fragments."""
    abbreviations: list[str] = []
    if curated_seed:
        toks = tuple(_match_tokens(raw_phrase))
        variants = [] if (not toks or (len(toks) == 1 and toks[0] in ONE_WORD_FORBIDDEN)) else [toks]
        if variants:
            parts = [raw_phrase.strip()]
        else:
            parts = []
        return variants, set(), parts, raw_phrase.strip()

    parens = re.findall(r"\(([^)]+)\)", raw_phrase)
    base = re.sub(r"\s*\([^)]*\)", "", raw_phrase).strip()
    parts = [p.strip() for p in base.split("/") if p.strip()]
    variants_raw: list[str] = list(parts)
    acronym_variants: set[tuple[str, ...]] = set()
    for ab in parens:
        ab_s = ab.strip()
        ab_toks = tuple(_match_tokens(ab_s))
        if not ab_toks:
            continue
        if re.fullmatch(r"[A-Z]{2,6}", ab_s):
            variants_raw.append(ab_s)
            acronym_variants.add(ab_toks)
            abbreviations.append(ab_s)
        elif len(ab_toks) >= 2 and ab_toks[0] not in PAREN_EXTRA_FORBIDDEN_FIRST:
            variants_raw.append(ab_s)
            abbreviations.append(ab_s)
    if base:
        variants_raw.append(base)
    variants_raw.append(re.sub(r"[()（）]", " ", raw_phrase))
    seen_v: set[tuple[str, ...]] = set()
    variants: list[tuple[str, ...]] = []
    for v in variants_raw:
        toks = tuple(_match_tokens(v))
        if not toks or toks in seen_v:
            continue
        if len(toks) == 1 and toks[0] in ONE_WORD_FORBIDDEN and toks not in acronym_variants:
            continue
        seen_v.add(toks)
        variants.append(toks)
    return variants, acronym_variants, parts, base


def _build_note_catalog(notes: dict, segs: list[tuple[float, float, str]],
                        source: dict | None = None) -> dict:
    catalog: dict[str, dict] = {}
    raw_items: list[tuple[str, str, str, str, bool, bool]] = []
    for item in notes.get("echo", []):
        raw_items.append((
            str(item.get("phrase", "")), str(item.get("meaningZh") or ""),
            str(item.get("phoneticTip") or ""), str(item.get("exampleEn") or ""), True, False,
        ))
    for item in notes.get("idioms", []):
        raw_items.append((
            str(item.get("phrase", "")), str(item.get("meaningZh") or ""), "", "", False, False,
        ))
    # Seed with curated v1 sniper/echo phrases so real idioms earn noteIds + zh meanings.
    if isinstance(source, dict):
        for s in source.get("sniper", []):
            if not isinstance(s, dict):
                continue
            raw_items.append((
                str(s.get("answer", "")), str(s.get("meaningZh") or ""),
                str(s.get("tipZh") or ""), str(s.get("exampleEn") or s.get("fullSentence") or ""),
                False, True,
            ))
        for e in source.get("echo", []):
            if not isinstance(e, dict):
                continue
            raw_items.append((
                str(e.get("phrase", "")), str(e.get("meaningZh") or ""),
                str(e.get("phoneticTip") or ""), str(e.get("exampleEn") or ""),
                True, True,
            ))
    for raw_phrase, meaning, tip, example, is_echo, curated_seed in raw_items:
        raw_phrase = raw_phrase.strip()
        if not raw_phrase:
            continue
        variants, acronym_variants, parts, base = _note_variants_from_raw(raw_phrase, curated_seed)
        if not variants:
            continue
        id_toks = _match_tokens(parts[0] if parts else base or raw_phrase)
        if not id_toks:
            continue
        note_id = "_".join(id_toks)
        if curated_seed:
            en = raw_phrase
        else:
            en = base if (is_echo and base and "/" not in base) else raw_phrase
        entry = catalog.get(note_id)
        if entry is None:
            catalog[note_id] = {
                "id": note_id, "en": en, "zh": meaning.strip(), "tip": tip.strip(),
                "example": example.strip(), "variants": variants,
                "_acronym_variants": set(acronym_variants), "_isEcho": is_echo,
            }
        else:
            for v in variants:
                if v not in entry["variants"]:
                    entry["variants"].append(v)
            entry["_acronym_variants"].update(acronym_variants)
            if not entry["zh"] and meaning.strip():
                entry["zh"] = meaning.strip()
            if not entry["tip"] and tip.strip():
                entry["tip"] = tip.strip()
            if not entry["example"] and example.strip():
                entry["example"] = example.strip()
            if is_echo and not entry.get("_isEcho"):
                entry["en"] = en
                entry["_isEcho"] = True
            if curated_seed and "(" in entry.get("en", "") and "(" not in en:
                entry["en"] = en
    for entry in catalog.values():
        if not entry["zh"]:
            entry["zh"] = "本期重点表达"
        if not entry["tip"]:
            entry["tip"] = ("注意关键词重音与连读，跟读时放慢半拍。"
                            if entry.get("_isEcho") else
                            "重音落在核心实词上，虚词轻读，跟读时注意节奏。")
        if not entry["example"]:
            for _a, _b, txt in segs:
                toks = _match_tokens(txt)
                if _note_entry_match(toks, entry) != "none":
                    ex = re.sub(r"\s+", " ", txt).strip()
                    ex = ex.replace("Metta", "Meta").replace("metta", "meta")
                    entry["example"] = ex
                    break
    return catalog


def _is_ascii_clean(text: str) -> bool:
    return all(ord(ch) < 128 or ch in SMART_PUNCT for ch in text)


def parse_srt_numbered(path: Path) -> list[tuple[int, float, float, str]]:
    raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    out: list[tuple[int, float, float, str]] = []
    block_no = 0
    for block in re.split(r"\r?\n\r?\n", raw):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        block_no += 1
        t0, t1 = lines[1].split("-->", 1)

        def ts(x: str) -> float:
            h, m, rest = x.strip().split(":")
            s, ms = rest.replace(".", ",").split(",")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

        try:
            out.append((block_no, ts(t0), ts(t1), " ".join(lines[2:])))
        except Exception:
            block_no -= 1
            continue
    return out


def _clean_srt_cues(numbered: list[tuple[int, float, float, str]],
                    echo_start: float) -> list[dict]:
    cues: list[dict] = []
    for idx, a, b, txt in numbered:
        a = round(float(a), 2)
        b = round(float(b), 2)
        if a <= 10.0:
            continue
        if not _is_ascii_clean(txt):
            continue
        if b > echo_start + 1e-6:
            continue
        if a >= echo_start - 1e-6 or b <= a:
            continue
        text = re.sub(r"\s+", " ", txt).strip()
        toks = [m.group(0).lower() for m in WORD_TOKEN_RE.finditer(text)]
        if not toks:
            continue
        cues.append({
            "idx": idx, "start": a, "end": b, "text": text,
            "tokens": toks, "cueIds": [idx],
        })
    return cues


def _build_clip_pools(clean_cues: list[dict]) -> tuple[list[dict], list[dict]]:
    short: list[dict] = []
    extended: list[dict] = []
    for c in clean_cues:
        dur = round(c["end"] - c["start"], 2)
        if 2.0 <= dur <= 5.0 and len(c["tokens"]) >= 7:
            cid = f"c{c['idx']}_{c['idx']}"
            short.append({**c, "id": cid, "start": round(c["start"], 2), "end": round(c["end"], 2)})
    for i in range(len(clean_cues)):
        for j in range(i + 1, len(clean_cues)):
            prev = clean_cues[j - 1]
            cur = clean_cues[j]
            if cur["start"] - prev["end"] > 0.45 + 1e-9:
                break
            start = clean_cues[i]["start"]
            end = clean_cues[j]["end"]
            if end - start > 8.0 + 1e-9:
                break
            tokens: list[str] = []
            texts: list[str] = []
            cue_ids: list[int] = []
            for k in range(i, j + 1):
                tokens.extend(clean_cues[k]["tokens"])
                texts.append(clean_cues[k]["text"])
                cue_ids.append(clean_cues[k]["idx"])
            if len(tokens) < 7:
                continue
            cid = f"c{cue_ids[0]}_{cue_ids[-1]}"
            extended.append({
                "idx": cue_ids[0], "end_idx": cue_ids[-1],
                "start": round(float(start), 2), "end": round(float(end), 2),
                "text": " ".join(texts), "tokens": tokens,
                "cueIds": cue_ids, "id": cid,
            })
    return short, extended


def _contains_subseq(hay: list[str], needle: list[str]) -> bool:
    n = len(needle)
    if n == 0:
        return True
    if n > len(hay):
        return False
    for i in range(len(hay) - n + 1):
        if hay[i:i + n] == needle:
            return True
    return False


def _window_candidates(clip: dict, anchor: str, catalog: dict) -> list[dict]:
    toks = clip["tokens"]
    idx = toks.index(anchor)
    n = len(toks)
    cands: dict[tuple[str, ...], dict] = {}
    for length in (3, 4, 5):
        if length > n:
            continue
        lo = max(0, idx - length + 1)
        hi = min(idx, n - length)
        for s in range(lo, hi + 1):
            w = list(toks[s:s + length])
            while len(w) > 3 and w[0] in DISCOURSE_FILLERS and anchor in w[1:]:
                w = w[1:]
                s += 1
            if not (3 <= len(w) <= 5) or anchor not in w or w.count(anchor) != 1:
                continue
            if not any(x != anchor and len(x) >= 3 for x in w):
                continue
            dangle_pen = (1 if w[-1] in TRAILING_DANGLE else 0) + (1 if w[0] in LEADING_DANGLE else 0)
            if dangle_pen >= 2:
                continue
            key = tuple(w)
            if key in cands:
                continue
            nid, m = _match_note_tokens(_match_tokens(" ".join(w)), catalog)
            cands[key] = {
                "tokens": list(key), "text": " ".join(key), "start": s,
                "noteId": nid, "match": m, "danglePen": dangle_pen,
            }
    return list(cands.values())


def _clip_short_id(clip: dict) -> str:
    first = clip["cueIds"][0]
    last = clip["cueIds"][-1]
    return f"c{first}" if first == last else f"c{first}_{last}"


def _pair_both_short(c: dict, max_dur: float) -> bool:
    c1, c2 = c["_clips"]
    d1 = round(c1["end"] - c1["start"], 2)
    d2 = round(c2["end"] - c2["start"], 2)
    return d1 <= max_dur + 1e-9 and d2 <= max_dur + 1e-9


def _build_pair_candidates(clips: list[dict], catalog: dict) -> list[dict]:
    anchor_to_clips: dict[str, list[dict]] = defaultdict(list)
    for clip in clips:
        counts = Counter(clip["tokens"])
        for tok in sorted(counts):
            if not ANCHOR_RE.match(tok):
                continue
            if tok in STOPWORDS_V2 or tok in DISCOURSE_FILLERS:
                continue
            if counts[tok] != 1:
                continue
            anchor_to_clips[tok].append(clip)
    candidates: list[dict] = []
    for anchor in sorted(anchor_to_clips):
        clips_for = anchor_to_clips[anchor]
        if len(clips_for) < 2:
            continue
        entries = []
        for clip in clips_for:
            wins = _window_candidates(clip, anchor, catalog)
            if wins:
                entries.append((clip, wins))
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                clipA, winsA = entries[i]
                clipB, winsB = entries[j]
                if clipA["id"] == clipB["id"]:
                    continue
                if abs(clipA["start"] - clipB["start"]) < 8.0 - 1e-9:
                    continue
                durA = round(clipA["end"] - clipA["start"], 2)
                durB = round(clipB["end"] - clipB["start"], 2)
                best = None
                for wa in winsA:
                    if _contains_subseq(clipB["tokens"], wa["tokens"]):
                        continue
                    for wb in winsB:
                        if _contains_subseq(clipA["tokens"], wb["tokens"]):
                            continue
                        note_count = (1 if wa["noteId"] else 0) + (1 if wb["noteId"] else 0)
                        dangle_pen = wa["danglePen"] + wb["danglePen"]
                        wc_diff = abs(len(wa["tokens"]) - len(wb["tokens"]))
                        dur_diff = round(abs(durA - durB), 3)
                        len_score = abs(len(wa["tokens"]) - 4) + abs(len(wb["tokens"]) - 4)
                        key = (-note_count, dangle_pen, wc_diff, dur_diff, len_score,
                               -(len(wa["tokens"]) + len(wb["tokens"])),
                               wa["start"], wb["start"], wa["text"], wb["text"])
                        if best is None or key < best[0]:
                            best = (key, wa, wb)
                if best is None:
                    continue
                _k, wa, wb = best
                if clipA["start"] <= clipB["start"]:
                    c1, w1, c2, w2 = clipA, wa, clipB, wb
                else:
                    c1, w1, c2, w2 = clipB, wb, clipA, wa
                pair_id = f"p_{_clip_short_id(c1)}_{_clip_short_id(c2)}_{anchor}"
                wc_diff = abs(len(w1["tokens"]) - len(w2["tokens"]))
                dur_diff = round(abs((c1["end"] - c1["start"]) - (c2["end"] - c2["start"])), 3)
                note_count = (1 if w1["noteId"] else 0) + (1 if w2["noteId"] else 0)
                dangle_pen = w1["danglePen"] + w2["danglePen"]
                len_score = abs(len(w1["tokens"]) - 4) + abs(len(w2["tokens"]) - 4)
                candidates.append({
                    "anchor": anchor,
                    "clipIds": [c1["id"], c2["id"]],
                    "windows": [w1["text"], w2["text"]],
                    "noteIds": [w1["noteId"], w2["noteId"]],
                    "match": [w1["match"], w2["match"]],
                    "_pairId": pair_id,
                    "_noteCount": note_count,
                    "_danglePen": dangle_pen,
                    "_wcDiff": wc_diff,
                    "_durDiff": dur_diff,
                    "_lenScore": len_score,
                    "_totalWords": len(w1["tokens"]) + len(w2["tokens"]),
                    "_cueSet": frozenset(c1["cueIds"] + c2["cueIds"]),
                    "_clips": [c1, c2],
                })
    return candidates


def _pair_pref(c: dict):
    return (-c["_noteCount"], c["_danglePen"], c["_wcDiff"], c["_durDiff"],
            c["_lenScore"], -c["_totalWords"], c["anchor"], c["clipIds"][0],
            c["clipIds"][1], c["windows"][0], c["windows"][1])


def _select_scene_pairs(pool: list[dict], target: int, min_count: int) -> list[dict]:
    if len(pool) < min_count:
        return []
    ordered = sorted(pool, key=_pair_pref)
    target = min(target, len(ordered))
    selected: list[dict] = []
    used_cues: set[int] = set()
    seen: set[str] = set()
    for c in ordered:
        if len(selected) >= target:
            break
        if c["_pairId"] in seen:
            continue
        if c["_cueSet"] & used_cues:
            continue
        selected.append(c)
        seen.add(c["_pairId"])
        used_cues |= set(c["_cueSet"])
    for c in ordered:
        if len(selected) >= target:
            break
        if c["_pairId"] in seen:
            continue
        selected.append(c)
        seen.add(c["_pairId"])
    return selected


def _greedy_disjoint_count(candidates: list[dict]) -> int:
    ordered = sorted(candidates, key=lambda c: (len(c["_cueSet"]), _pair_pref(c)))
    used: set[int] = set()
    count = 0
    for c in ordered:
        if c["_cueSet"] & used:
            continue
        used |= set(c["_cueSet"])
        count += 1
    return count


def _exact_max_disjoint_cue_sets(cue_sets: list[frozenset[int]]) -> int:
    n = len(cue_sets)
    best = 0
    memo: dict[tuple[int, frozenset[int]], int] = {}

    def bt(i: int, used: frozenset[int]) -> int:
        nonlocal best
        if i == n:
            return 0
        key = (i, used)
        if key in memo:
            return memo[key]
        skip = bt(i + 1, used)
        take = 0
        if not (cue_sets[i] & used):
            take = 1 + bt(i + 1, used | cue_sets[i])
        res = max(skip, take)
        memo[key] = res
        return res

    best = bt(0, frozenset())
    return best


def build_v2(ep: dict, duration: float, notes: dict, echo_start: float | None,
             source: dict | None = None) -> tuple[dict, dict]:
    slug = ep["slug"]
    srt_path = ROOT / ep["srt"]
    numbered = parse_srt_numbered(srt_path)
    raw_segs = [(a, b, txt) for _i, a, b, txt in numbered]
    if source is None:
        try:
            source = load_curated().get("episodes", {}).get(slug)
        except Exception:
            source = None
    catalog = _build_note_catalog(notes, raw_segs, source)
    echo_limit = float(echo_start) if echo_start is not None else round(duration - 140.0, 2)
    clean = _clean_srt_cues(numbered, echo_limit)
    clean_no_metta = [
        c for c in clean
        if not re.search(r"\bmetta\b", c["text"], re.IGNORECASE)
    ]
    if clean_no_metta and len(clean_no_metta) >= max(20, len(clean) // 2):
        clean = clean_no_metta
    short_clips, ext_clips = _build_clip_pools(clean)
    candidates = _build_pair_candidates(short_clips, catalog)
    used_ext = False

    def _needs_extended() -> bool:
        if len(candidates) < 16:
            return True
        if len([c for c in candidates if _pair_both_short(c, 5.0)]) < 6:
            return True
        if _greedy_disjoint_count(candidates) < 10:
            return True
        return False

    if _needs_extended() and ext_clips:
        used_ext = True
        all_clips = short_clips + ext_clips
        candidates = _build_pair_candidates(all_clips, catalog)

    switch_sel = _select_scene_pairs(candidates, target=14, min_count=8)
    court_sel = _select_scene_pairs(candidates, target=14, min_count=8)

    stealth_pool = [c for c in candidates if _pair_both_short(c, 5.0)]
    stealth_relaxed = False
    if len(stealth_pool) < 3:
        stealth_relaxed = True
        stealth_pool = [c for c in candidates if _pair_both_short(c, 6.0)]
    stealth_sel = _select_scene_pairs(stealth_pool, target=8, min_count=3)

    starter_pool = [c for c in candidates if _pair_both_short(c, 5.0)]
    starter_sel = None
    if starter_pool:
        switch_ids_pre = {c["_pairId"] for c in switch_sel}
        starter_sel = sorted(
            starter_pool,
            key=lambda c: (
                -c["_noteCount"], c["_danglePen"],
                0 if c["_pairId"] in switch_ids_pre else 1,
                c["_wcDiff"], c["_durDiff"], c["_lenScore"], c["_pairId"],
            ),
        )[0]
    elif candidates:
        starter_sel = sorted(candidates, key=_pair_pref)[0]

    selected: dict[str, dict] = {}
    for sel in (switch_sel, court_sel, stealth_sel,
                [starter_sel] if starter_sel is not None else []):
        for c in sel:
            selected[c["_pairId"]] = c

    used_clips: dict[str, dict] = {}
    for c in selected.values():
        for clip in c["_clips"]:
            used_clips[clip["id"]] = clip

    clips_out: dict[str, dict] = {}
    for cid in sorted(used_clips):
        cl = used_clips[cid]
        clips_out[cid] = {
            "startSec": round(float(cl["start"]), 2),
            "endSec": round(float(cl["end"]), 2),
            "cueIds": list(cl["cueIds"]),
            "text": cl["text"],
        }
    pairs_out: dict[str, dict] = {}
    for pid in sorted(selected):
        c = selected[pid]
        pairs_out[pid] = {
            "anchor": c["anchor"],
            "clipIds": list(c["clipIds"]),
            "windows": list(c["windows"]),
            "noteIds": list(c["noteIds"]),
            "match": list(c["match"]),
        }
    referenced_notes = sorted({
        nid for c in selected.values() for nid in c["noteIds"] if nid
    })
    notes_out: dict[str, dict] = {}
    for nid in referenced_notes:
        entry = catalog[nid]
        notes_out[nid] = {
            "en": entry["en"], "zh": entry["zh"],
            "tip": entry["tip"], "example": entry["example"],
        }
    switch_ids = [c["_pairId"] for c in switch_sel]
    court_ids = [c["_pairId"] for c in court_sel]
    stealth_ids = [c["_pairId"] for c in stealth_sel]
    starter_id = starter_sel["_pairId"] if starter_sel is not None else None
    v2_no_rev = {
        "version": 2, "clips": clips_out, "notes": notes_out,
        "pairs": pairs_out, "switch": switch_ids, "court": court_ids,
        "stealth": stealth_ids, "starter": starter_id,
    }
    rev = hashlib.sha256(
        json.dumps(v2_no_rev, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:8]
    v2 = {
        "version": 2, "rev": rev, "clips": clips_out, "notes": notes_out,
        "pairs": pairs_out, "switch": switch_ids, "court": court_ids,
        "stealth": stealth_ids, "starter": starter_id,
    }
    stealth_durations = [
        round(used_clips[cid]["end"] - used_clips[cid]["start"], 2)
        for c in stealth_sel for cid in c["clipIds"] if cid in used_clips
    ]
    stats = {
        "rev": rev,
        "switch": len(switch_ids),
        "court": len(court_ids),
        "stealth": len(stealth_ids),
        "noteHits": len(referenced_notes),
        "starter": starter_id,
        "stealthMaxDuration": max(stealth_durations) if stealth_durations else 0.0,
        "stealthRelaxed": stealth_relaxed or any(d > 5.0 + 1e-9 for d in stealth_durations),
        "candidates": len(candidates),
        "usedExtended": used_ext,
        "slug": slug,
    }
    return v2, stats


def validate_v2(v2: dict, slug: str, duration: float, echo_start: float | None,
                catalog: dict | None = None) -> list[str]:
    errors: list[str] = []
    where = f"{slug}.v2"
    if not isinstance(v2, dict):
        return [f"{where}: missing v2 object"]
    if v2.get("version") != 2:
        _err(errors, where, f"version must be 2 (got {v2.get('version')!r})")
    for key in ("clips", "notes", "pairs", "switch", "court", "stealth", "starter"):
        if key not in v2:
            _err(errors, where, f"missing key {key}")
    clips = v2.get("clips") if isinstance(v2.get("clips"), dict) else {}
    notes = v2.get("notes") if isinstance(v2.get("notes"), dict) else {}
    pairs = v2.get("pairs") if isinstance(v2.get("pairs"), dict) else {}
    if not isinstance(v2.get("clips"), dict):
        _err(errors, where, "clips must be an object")
    if not isinstance(v2.get("notes"), dict):
        _err(errors, where, "notes must be an object")
    if not isinstance(v2.get("pairs"), dict):
        _err(errors, where, "pairs must be an object")

    # rev determinism / canonical hash
    expected_rev = hashlib.sha256(
        json.dumps({k: v for k, v in v2.items() if k != "rev"},
                   sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:8]
    if v2.get("rev") != expected_rev:
        _err(errors, where, f"rev mismatch: {v2.get('rev')!r} != {expected_rev!r}")

    for cid, clip in clips.items():
        cw = f"{where}.clips.{cid}"
        if not isinstance(clip, dict):
            _err(errors, cw, "must be an object")
            continue
        st, en = clip.get("startSec"), clip.get("endSec")
        if not (_is_num(st) and _is_num(en)):
            _err(errors, cw, "startSec/endSec must be numbers")
        else:
            if st < 10.0 - 1e-9:
                _err(errors, cw, f"startSec {st} must be >= 10.0")
            if st < 0 or not st < en or en > duration + 1e-6:
                _err(errors, cw, f"bad bounds [{st}, {en}] vs duration {duration:.2f}")
            if echo_start is not None and en > float(echo_start) + 1e-6:
                _err(errors, cw, f"endSec {en} exceeds echo_start_s {echo_start}")
        cue_ids = clip.get("cueIds")
        if not isinstance(cue_ids, list) or not cue_ids or not all(isinstance(x, int) and not isinstance(x, bool) for x in cue_ids):
            _err(errors, cw, "cueIds must be a non-empty list of integers")
        text = clip.get("text")
        if not isinstance(text, str) or not text.strip():
            _err(errors, cw, "missing text")

    for nid, note in notes.items():
        nw = f"{where}.notes.{nid}"
        if not isinstance(note, dict):
            _err(errors, nw, "must be an object")
            continue
        for k in ("en", "zh", "tip", "example"):
            if not isinstance(note.get(k), str):
                _err(errors, nw, f"missing string field {k}")
        if not (isinstance(note.get("en"), str) and note.get("en").strip()):
            _err(errors, nw, "en must be non-empty")
        if not (isinstance(note.get("zh"), str) and note.get("zh").strip()):
            _err(errors, nw, "zh must be non-empty")

    clip_tokens_cache: dict[str, list[str]] = {}

    def _tokens_for(cid: str) -> list[str]:
        if cid not in clip_tokens_cache:
            clip = clips.get(cid, {})
            txt = clip.get("text", "") if isinstance(clip, dict) else ""
            clip_tokens_cache[cid] = [m.group(0).lower() for m in WORD_TOKEN_RE.finditer(txt)]
        return clip_tokens_cache[cid]

    for pid, pair in pairs.items():
        pw = f"{where}.pairs.{pid}"
        if not isinstance(pair, dict):
            _err(errors, pw, "must be an object")
            continue
        anchor = pair.get("anchor")
        if not isinstance(anchor, str) or not ANCHOR_RE.match(anchor):
            _err(errors, pw, f"anchor must be >=5 lowercase alpha chars ({anchor!r})")
        elif anchor in STOPWORDS_V2 or anchor in DISCOURSE_FILLERS:
            _err(errors, pw, f"anchor {anchor!r} is a stopword/discourse filler")
        clip_ids = pair.get("clipIds")
        windows = pair.get("windows")
        note_ids = pair.get("noteIds")
        matches = pair.get("match")
        for name, arr in (("clipIds", clip_ids), ("windows", windows),
                          ("noteIds", note_ids), ("match", matches)):
            if not isinstance(arr, list) or len(arr) != 2:
                _err(errors, pw, f"{name} must be a length-2 array")
        if not (isinstance(clip_ids, list) and len(clip_ids) == 2 and
                isinstance(windows, list) and len(windows) == 2 and
                isinstance(note_ids, list) and len(note_ids) == 2 and
                isinstance(matches, list) and len(matches) == 2):
            continue
        if clip_ids[0] == clip_ids[1]:
            _err(errors, pw, "clipIds must be distinct")
        if any(cid not in clips for cid in clip_ids):
            _err(errors, pw, f"unknown clipId in {clip_ids!r}")
            continue
        c_st = [clips[cid].get("startSec") for cid in clip_ids]
        if all(_is_num(x) for x in c_st) and abs(c_st[0] - c_st[1]) < 8.0 - 1e-9:
            _err(errors, pw, f"|startA - startB| < 8.0 ({c_st[0]} vs {c_st[1]})")
        toks_a = _tokens_for(clip_ids[0])
        toks_b = _tokens_for(clip_ids[1])
        if isinstance(anchor, str):
            if toks_a.count(anchor.lower()) != 1:
                _err(errors, pw, f"anchor {anchor!r} must appear exactly once in clipA")
            if toks_b.count(anchor.lower()) != 1:
                _err(errors, pw, f"anchor {anchor!r} must appear exactly once in clipB")
        win_toks: list[list[str]] = []
        for side, w in enumerate(windows):
            if not isinstance(w, str) or not w.strip():
                _err(errors, pw, f"window[{side}] must be a non-empty string")
                win_toks.append([])
                continue
            wt = [m.group(0).lower() for m in WORD_TOKEN_RE.finditer(w)]
            win_toks.append(wt)
            if not (3 <= len(wt) <= 5):
                _err(errors, pw, f"window[{side}] must be 3–5 words (got {len(wt)}: {w!r})")
            if isinstance(anchor, str) and wt.count(anchor.lower()) != 1:
                _err(errors, pw, f"window[{side}] must contain anchor {anchor!r} once")
            if isinstance(anchor, str) and len(wt) > 3 and wt and wt[0] in DISCOURSE_FILLERS:
                _err(errors, pw, f"window[{side}] has untrimmed leading filler {wt[0]!r}")
            if isinstance(anchor, str) and not any(t != anchor.lower() and len(t) >= 3 for t in wt):
                _err(errors, pw, f"window[{side}] needs a distinct non-anchor word (len>=3)")
        if len(win_toks) == 2 and win_toks[0] and win_toks[1]:
            if _contains_subseq(toks_b, win_toks[0]):
                _err(errors, pw, f"window[0] appears in clipB text: {windows[0]!r}")
            if _contains_subseq(toks_a, win_toks[1]):
                _err(errors, pw, f"window[1] appears in clipA text: {windows[1]!r}")
        for side in range(2):
            nid = note_ids[side]
            m = matches[side]
            if m not in ("exact", "inflected", "none"):
                _err(errors, pw, f"match[{side}] invalid enum {m!r}")
            if nid is None:
                if m != "none":
                    _err(errors, pw, f"noteIds[{side}] is null but match[{side}] is {m!r}")
            else:
                if not isinstance(nid, str) or nid not in notes:
                    _err(errors, pw, f"noteIds[{side}] unknown note ref {nid!r}")
                if m == "none":
                    _err(errors, pw, f"noteIds[{side}] set but match[{side}] is none")
                if catalog is not None and isinstance(nid, str):
                    entry = catalog.get(nid)
                    if entry is None:
                        _err(errors, pw, f"noteIds[{side}] {nid!r} missing from note catalog")
                    elif side < len(windows) and isinstance(windows[side], str):
                        wt_norm = _match_tokens(windows[side])
                        got = _note_entry_match(wt_norm, entry)
                        if got == "none":
                            _err(errors, pw, f"noteIds[{side}] {nid!r} does not match window[{side}] {windows[side]!r} via _note_entry_match")
                        elif m != got:
                            _err(errors, pw, f"match[{side}] {m!r} disagrees with _note_entry_match {got!r} for {nid!r}")

    switch = v2.get("switch")
    court = v2.get("court")
    stealth = v2.get("stealth")
    starter = v2.get("starter")
    for name, arr, min_n in (("switch", switch, 8), ("court", court, 8), ("stealth", stealth, 3)):
        if not isinstance(arr, list):
            _err(errors, where, f"{name} must be an array")
            continue
        if len(arr) < min_n:
            _err(errors, where, f"{name} needs >= {min_n} pairs (got {len(arr)})")
        if len(set(arr)) != len(arr):
            _err(errors, where, f"{name} contains duplicate pairIds")
        for pid in arr:
            if pid not in pairs:
                _err(errors, where, f"{name} references unknown pairId {pid!r}")
    if starter not in pairs:
        _err(errors, where, f"starter {starter!r} must be in pairs")
    else:
        sp = pairs[starter]
        for cid in sp.get("clipIds", []):
            clip = clips.get(cid)
            if isinstance(clip, dict) and _is_num(clip.get("startSec")) and _is_num(clip.get("endSec")):
                if round(clip["endSec"] - clip["startSec"], 4) > 5.0 + 1e-6:
                    _err(errors, where, f"starter clip {cid} exceeds 5.0s")
    if isinstance(stealth, list):
        for pid in stealth:
            pair = pairs.get(pid)
            if not isinstance(pair, dict):
                continue
            for cid in pair.get("clipIds", []):
                clip = clips.get(cid)
                if isinstance(clip, dict) and _is_num(clip.get("startSec")) and _is_num(clip.get("endSec")):
                    dur = round(clip["endSec"] - clip["startSec"], 4)
                    if dur > 6.0 + 1e-6:
                        _err(errors, where, f"stealth clip {cid} exceeds 6.0s ({dur:.2f}s)")
    return errors


def validate_note_catalog_variants(catalog: dict, slug: str) -> list[str]:
    errors: list[str] = []
    for nid, entry in catalog.items():
        acronyms = entry.get("_acronym_variants", set())
        for vtoks in entry.get("variants", []):
            if len(vtoks) != 1:
                continue
            tok = vtoks[0]
            if vtoks in acronyms:
                continue
            if tok in ONE_WORD_FORBIDDEN or len(tok) < 4:
                errors.append(
                    f"{slug}.v2.notes.{nid}: bogus 1-word stopword/preposition variant {tok!r}"
                )
    return errors


# ---------------------------------------------------------------------------
# v3 deterministic Press Deck + Closing Bell engine
# ---------------------------------------------------------------------------

V3_PRESS_GLUE = {
    "that", "this", "they", "what", "when", "where", "which", "with",
    "into", "from", "very", "just", "like", "have", "your", "these",
    "those", "their", "there", "they're",
}
V3_CONTENT_STOP = STOPWORDS_V2 | DISCOURSE_FILLERS | V3_PRESS_GLUE
V3_STARTER_BUCKETS = {"well", "yeah", "right", "and", "but", "so", "oh"}
V3_BRIDGE_STARTERS = {"well", "yeah", "right", "and", "but", "so", "oh", "exactly"}
V3_ANAPHORA = {"it", "they", "this", "that", "these", "those"}
V3_SENT_TRAIL = {
    "and", "or", "but", "so", "because", "of", "to", "for", "in", "on",
    "at", "with", "from", "as", "than", "the", "a", "an", "into", "if",
    "while", "although", "though", "whether",
}
V3_ABBR_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|vs|etc|Inc|Ltd|Co|No|U\.S|U\.K|a\.m|p\.m|e\.g|i\.e)\.",
    re.IGNORECASE,
)
V3_NUMDEC_RE = re.compile(r"(?<=\d)\.(?=\d)")
V3_QUOTE_CHARS = "\"'\u201c\u201d\u2018\u2019"
V3_PRESS_KEYS = {
    "id", "startSec", "endSec", "cueIds", "text", "tiles", "targets", "noteIds",
}
V3_BELL_KEYS = {
    "id", "tier", "topicHard", "promptCueId", "answerCueId",
    "promptStartSec", "promptEndSec", "promptText",
    "answerStartSec", "answerEndSec", "answerText",
    "choices", "answer", "noteIds",
}


def _v3_tokens(text: str) -> list[str]:
    return [m.group(0).lower().replace("\u2019", "'") for m in WORD_TOKEN_RE.finditer(text)]


def _v3_stem_key(word: str) -> str:
    return min(_word_forms(word.lower()))


def _v3_content_stems(tokens: list[str]) -> set[str]:
    return {
        _v3_stem_key(w) for w in tokens
        if 4 <= len(w) <= 14 and w.isalpha() and w not in V3_CONTENT_STOP
    }


def _v3_clean_cues(numbered: list[tuple[int, float, float, str]],
                   echo_start: float | None) -> list[dict]:
    """Strict single-cue clean pool for v3 (start>10s, end<=echo_start, ASCII, no Metta)."""
    cues: list[dict] = []
    for idx, a, b, txt in numbered:
        a = round(float(a), 2)
        b = round(float(b), 2)
        if a <= 10.0:
            continue
        if not _is_ascii_clean(txt):
            continue
        if echo_start is not None and b > float(echo_start) + 1e-6:
            continue
        if echo_start is not None and a >= float(echo_start) - 1e-6:
            continue
        if b <= a:
            continue
        if re.search(r"\bmetta\b", txt, re.IGNORECASE):
            continue
        text = re.sub(r"\s+", " ", txt).strip()
        tokens = _v3_tokens(text)
        if not tokens:
            continue
        cues.append({
            "idx": idx,
            "start": a,
            "end": b,
            "dur": round(b - a, 2),
            "text": text,
            "tokens": tokens,
        })
    return cues


def _v3_det_shuffle(items: list[str], seed: str) -> list[str]:
    """Deterministic shuffle: order by sha256(seed|item)."""
    return sorted(
        items,
        key=lambda it: hashlib.sha256(f"{seed}|{it}".encode("utf-8")).hexdigest(),
    )


def _v3_note_ids_for_tokens(tokens: list[str], catalog: dict | None) -> list[str]:
    if not catalog:
        return []
    out: list[str] = []
    for nid in sorted(catalog):
        entry = catalog.get(nid)
        if not isinstance(entry, dict):
            continue
        if _note_entry_match(list(tokens), entry) != "none":
            out.append(nid)
    return out


def _v3_mask_safe(text: str) -> str:
    masked = V3_NUMDEC_RE.sub("\u00a7", text)
    return V3_ABBR_RE.sub(lambda m: m.group(0).replace(".", "\u00a7"), masked)


def _v3_strip_edges(text: str) -> str:
    return text.strip().lstrip(V3_QUOTE_CHARS).strip()


def _v3_ends_terminal(text: str) -> bool:
    core = text.rstrip().rstrip(V3_QUOTE_CHARS).rstrip()
    if core.endswith("...") or core.endswith("\u2026"):
        return False
    return core.endswith((".", "?", "!"))


def _v3_has_internal_sentence(text: str) -> bool:
    masked = _v3_mask_safe(text)
    core = masked.rstrip().rstrip(V3_QUOTE_CHARS).rstrip()
    if core and core[-1] in ".?!":
        core = core[:-1]
    return bool(re.search(r"[.?!]\s+[\"\u201c\u2018]?[A-Z]", core))


def _v3_is_complete_sentence(cue: dict) -> bool:
    text = cue["text"].strip()
    dur = float(cue["dur"])
    if dur < 2.0 - 1e-9 or dur > 6.5 + 1e-9:
        return False
    wc = len(cue["tokens"])
    if not (5 <= wc <= 16):
        return False
    if len(text) > 95:
        return False
    if "\u2014" in text or "\u2013" in text or "--" in text:
        return False
    core = _v3_strip_edges(text)
    if not core or not ("A" <= core[0] <= "Z"):
        return False
    if not _v3_ends_terminal(text):
        return False
    if cue["tokens"][-1] in V3_SENT_TRAIL:
        return False
    if _v3_has_internal_sentence(text):
        return False
    return True


def _v3_ends_question(text: str) -> bool:
    core = text.strip().rstrip(V3_QUOTE_CHARS).rstrip()
    return core.endswith("?")


def _v3_starter_bucket(tokens: list[str]) -> str:
    if tokens and tokens[0] in V3_STARTER_BUCKETS:
        return tokens[0]
    return "other"


def _v3_bell_bridge_ok(a: dict, b: dict) -> bool:
    sa = _v3_content_stems(a["tokens"])
    sb = _v3_content_stems(b["tokens"])
    if sa & sb:
        return True
    if b["tokens"] and b["tokens"][0] in V3_BRIDGE_STARTERS:
        return True
    return any(w in V3_ANAPHORA for w in b["tokens"])


def _v3_press_sweep_ok(target_words: list[str], decoy_words: list[str]) -> bool:
    vals = [(len(w), 1) for w in target_words] + [(len(w), 0) for w in decoy_words]
    valid = fav = 0
    for sub in itertools.combinations(range(6), 3):
        chosen = [vals[i][0] for i in sub]
        rest = [vals[i][0] for i in range(6) if i not in sub]
        if min(chosen) >= max(rest):
            valid += 1
            if all(vals[i][1] == 1 for i in sub):
                fav += 1
    return (fav / valid if valid else 0.0) <= 0.05 + 1e-9


def _v3_press_entries(slug: str, cues: list[dict], catalog: dict | None) -> list[dict]:
    cue_forms: dict[int, set[str]] = {}
    word_sources: dict[str, set[int]] = defaultdict(set)
    for c in cues:
        forms: set[str] = set()
        for w in c["tokens"]:
            forms |= set(_word_forms(w))
            word_sources[w].add(c["idx"])
        cue_forms[c["idx"]] = forms

    entries: list[dict] = []
    decoy_usage: Counter = Counter()
    for cue in cues:
        dur = round(cue["end"] - cue["start"], 2)
        if not (3.0 - 1e-9 <= dur <= 5.8 + 1e-9):
            continue
        toks = cue["tokens"]
        if not (8 <= len(toks) <= 18):
            continue
        clip_forms = cue_forms[cue["idx"]]
        targets: list[tuple[int, str]] = []
        seen_forms: set[str] = set()
        for pos, w in enumerate(toks):
            if not (4 <= len(w) <= 14) or not w.isalpha():
                continue
            if w in V3_CONTENT_STOP:
                continue
            wf = set(_word_forms(w))
            if wf & seen_forms:
                continue
            seen_forms |= wf
            targets.append((pos, w))
        if len(targets) < 3:
            continue
        picked = targets[:3]

        pool_words: list[str] = []
        for other in cues:
            if other["idx"] == cue["idx"]:
                continue
            for w in other["tokens"]:
                if not (4 <= len(w) <= 14) or not w.isalpha():
                    continue
                if w in V3_CONTENT_STOP:
                    continue
                if set(_word_forms(w)) & clip_forms:
                    continue
                pool_words.append(w)
        pool_words = list(dict.fromkeys(pool_words))

        alts: list[list[str]] = []
        ok = True
        for _pos, tw in picked:
            cand = sorted(
                [d for d in pool_words if abs(len(d) - len(tw)) <= 2],
                key=lambda d: (
                    decoy_usage[d],
                    hashlib.sha256(f"{slug}:{cue['idx']}:{d}".encode("utf-8")).hexdigest(),
                ),
            )
            if not cand:
                ok = False
                break
            alts.append(cand)
        if not ok:
            continue

        combos = 0

        def _count_combos(i: int, chosen: list[str]) -> None:
            nonlocal combos
            if combos >= 2:
                return
            if i == 3:
                combos += 1
                return
            for d in alts[i]:
                if d in chosen:
                    continue
                _count_combos(i + 1, chosen + [d])

        _count_combos(0, [])
        if combos < 2:
            continue

        cand_pairs: list[list[tuple[str, int]]] = []
        for i, (_pos, tw) in enumerate(picked):
            opts: list[tuple[str, int]] = []
            for d in alts[i]:
                for src in sorted(word_sources.get(d, ())):
                    if src != cue["idx"]:
                        opts.append((d, src))
            opts.sort(key=lambda x: (
                decoy_usage[x[0]],
                hashlib.sha256(f"{slug}:{cue['idx']}:{x[0]}".encode("utf-8")).hexdigest(),
                x[1],
            ))
            cand_pairs.append(opts)

        target_words = [w for _pos, w in picked]
        chosen_dec: list[str] | None = None

        def _pick_dec(i: int, used_words: set[str], used_cues: set[int], acc: list[str]) -> None:
            nonlocal chosen_dec
            if chosen_dec is not None:
                return
            if i == 3:
                if _v3_press_sweep_ok(target_words, acc):
                    chosen_dec = list(acc)
                return
            for d, src in cand_pairs[i]:
                if d in used_words or src in used_cues:
                    continue
                acc.append(d)
                _pick_dec(i + 1, used_words | {d}, used_cues | {src}, acc)
                acc.pop()
                if chosen_dec is not None:
                    return

        _pick_dec(0, set(), {cue["idx"]}, [])
        if chosen_dec is None:
            def _pick_words(i: int, used_words: set[str], acc: list[str]) -> None:
                nonlocal chosen_dec
                if chosen_dec is not None:
                    return
                if i == 3:
                    if _v3_press_sweep_ok(target_words, acc):
                        chosen_dec = list(acc)
                    return
                for d in alts[i]:
                    if d in used_words:
                        continue
                    acc.append(d)
                    _pick_words(i + 1, used_words | {d}, acc)
                    acc.pop()
                    if chosen_dec is not None:
                        return

            _pick_words(0, set(), [])
        if chosen_dec is None:
            continue
        for d in chosen_dec:
            decoy_usage[d] += 1
        eid = f"{slug}-p{len(entries) + 1:02d}"
        tiles = _v3_det_shuffle([w.lower() for w in target_words + chosen_dec], f"{eid}|tiles")
        entries.append({
            "id": eid,
            "startSec": round(float(cue["start"]), 2),
            "endSec": round(float(cue["end"]), 2),
            "cueIds": [int(cue["idx"])],
            "text": cue["text"],
            "tiles": tiles,
            "targets": [tiles.index(w) for w in target_words],
            "noteIds": _v3_note_ids_for_tokens(toks, catalog),
        })
    return entries


def _v3_bell_decoys(a: dict, b: dict, complete_cues: list[dict]) -> list[dict]:
    wc_b = len(b["tokens"])
    bk = _v3_starter_bucket(b["tokens"])
    out: list[dict] = []
    for c in complete_cues:
        if c["idx"] in (a["idx"], b["idx"]):
            continue
        if not (c["start"] - b["end"] >= 15.0 - 1e-9 or a["start"] - c["end"] >= 15.0 - 1e-9):
            continue
        if abs(len(c["tokens"]) - wc_b) > 0.30 * wc_b + 1e-9:
            continue
        if _v3_starter_bucket(c["tokens"]) != bk:
            continue
        out.append(c)
    out.sort(key=lambda c: (abs(len(c["tokens"]) - wc_b), abs(c["start"] - b["end"]), c["idx"]))
    return out


def _v3_topic_hard(a: dict, b: dict, decoys: list[dict]) -> bool:
    pair_stems = _v3_content_stems(a["tokens"]) | _v3_content_stems(b["tokens"])
    for d in decoys:
        for w in d["tokens"]:
            if w.isalpha() and len(w) >= 4 and _v3_stem_key(w) in pair_stems:
                return True
    return False


def _v3_bell_entries(slug: str, cues: list[dict],
                     catalog: dict | None) -> tuple[list[dict], tuple[float, float, float]]:
    for c in cues:
        c["_complete"] = _v3_is_complete_sentence(c)
    complete_cues = [c for c in cues if c["_complete"]]
    by_idx = {c["idx"]: c for c in cues}
    records: list[dict] = []
    bell_reuse: Counter = Counter()
    for a in cues:
        if not a["_complete"]:
            continue
        b = by_idx.get(a["idx"] + 1)
        if b is None or not b["_complete"]:
            continue
        gap = round(b["start"] - a["end"], 2)
        if gap < -1e-9 or gap > 1.5 + 1e-9:
            continue
        if _v3_ends_question(a["text"]):
            tier = 1
        else:
            if not _v3_bell_bridge_ok(a, b):
                continue
            tier = 2
        decs = _v3_bell_decoys(a, b, complete_cues)
        if len(decs) < 2:
            continue
        best_pair = None
        for i in range(len(decs)):
            for j in range(i + 1, len(decs)):
                d1, d2 = decs[i], decs[j]
                reuse = bell_reuse[d1["idx"]] + bell_reuse[d2["idx"]]
                h = hashlib.sha256(
                    f"{slug}:{b['idx']}:{min(d1['idx'], d2['idx'])}:{max(d1['idx'], d2['idx'])}"
                    .encode("utf-8")
                ).hexdigest()
                key = (reuse, h, d1["idx"], d2["idx"])
                if best_pair is None or key < best_pair[0]:
                    best_pair = (key, [d1, d2])
        chosen = best_pair[1]
        for d in chosen:
            bell_reuse[d["idx"]] += 1
        records.append({"a": a, "b": b, "tier": tier, "decs": decs, "chosen": chosen})

    def _stats(chosen_list: list[list[dict]]) -> tuple[float, float, float]:
        n = len(chosen_list)
        if n == 0:
            return 0.0, 0.0, 0.0
        lb = sb = sg = 0.0
        for rec, ds in zip(records, chosen_list):
            bw = len(rec["b"]["tokens"])
            wcs = [bw] + [len(d["tokens"]) for d in ds]
            mx, mn = max(wcs), min(wcs)
            if bw == mx:
                lb += 1.0 / wcs.count(mx)
            if bw == mn:
                sb += 1.0 / wcs.count(mn)
            buckets = [_v3_starter_bucket(rec["b"]["tokens"])] + [
                _v3_starter_bucket(d["tokens"]) for d in ds
            ]
            sg += 1.0 / buckets.count(buckets[0])
        return lb / n, sb / n, sg / n

    def _violation(lb: float, sb: float, sg: float) -> float:
        return max(0.0, lb - 0.45) + max(0.0, sb - 0.45) + max(0.0, sg - 0.55)

    chosen_list = [rec["chosen"] for rec in records]
    lb, sb, sg = _stats(chosen_list)
    if records and _violation(lb, sb, sg) > 1e-12:
        cand_pairs: list[list[list[dict]]] = []
        for rec in records:
            pool = rec["decs"][:12]
            bw = len(rec["b"]["tokens"])
            pairs: list[tuple[tuple, list[dict]]] = []
            for i in range(len(pool)):
                for j in range(i + 1, len(pool)):
                    d1, d2 = pool[i], pool[j]
                    key = (
                        max(abs(len(d1["tokens"]) - bw), abs(len(d2["tokens"]) - bw)),
                        abs(len(d1["tokens"]) - bw) + abs(len(d2["tokens"]) - bw),
                        abs(d1["start"] - rec["b"]["end"]) + abs(d2["start"] - rec["b"]["end"]),
                        d1["idx"], d2["idx"],
                    )
                    pairs.append((key, [d1, d2]))
            pairs.sort(key=lambda x: x[0])
            cand_pairs.append([p[1] for p in pairs])
        for _pass in range(6):
            changed = False
            for idx in range(len(records)):
                prev_pair = chosen_list[idx]
                best_pair = prev_pair
                best_obj = (_violation(lb, sb, sg), lb + sb + sg)
                for cand in cand_pairs[idx]:
                    chosen_list[idx] = cand
                    l2, s2, g2 = _stats(chosen_list)
                    obj = (_violation(l2, s2, g2), l2 + s2 + g2)
                    if (obj[0] < best_obj[0] - 1e-12
                            or (abs(obj[0] - best_obj[0]) <= 1e-12
                                and obj[1] < best_obj[1] - 1e-12)):
                        best_obj = obj
                        best_pair = cand
                chosen_list[idx] = best_pair
                if best_pair is not prev_pair:
                    changed = True
                records[idx]["chosen"] = best_pair
                lb, sb, sg = _stats(chosen_list)
            if not changed:
                break
        lb, sb, sg = _stats(chosen_list)

    entries: list[dict] = []
    for rec, ds in zip(records, chosen_list):
        a, b = rec["a"], rec["b"]
        eid = f"{slug}-b{len(entries) + 1:02d}"
        note_ids = sorted(
            set(_v3_note_ids_for_tokens(a["tokens"], catalog))
            | set(_v3_note_ids_for_tokens(b["tokens"], catalog))
        )
        entries.append({
            "id": eid,
            "tier": rec["tier"],
            "topicHard": _v3_topic_hard(a, b, ds),
            "promptCueId": int(a["idx"]),
            "answerCueId": int(b["idx"]),
            "promptStartSec": round(float(a["start"]), 2),
            "promptEndSec": round(float(a["end"]), 2),
            "promptText": a["text"],
            "answerStartSec": round(float(b["start"]), 2),
            "answerEndSec": round(float(b["end"]), 2),
            "answerText": b["text"],
            "choices": [b["text"], ds[0]["text"], ds[1]["text"]],
            "answer": 0,
            "noteIds": note_ids,
        })
    return entries, (lb, sb, sg)


def _v3_metrics(v3: dict, cues: list[dict] | None = None) -> dict:
    press = v3.get("press") if isinstance(v3.get("press"), list) else []
    bell = v3.get("bell") if isinstance(v3.get("bell"), list) else []
    lb = sb = sg = 0.0
    topic_hard = 0
    cue_sets: list[frozenset[int]] = []
    for e in bell:
        if not isinstance(e, dict):
            continue
        choices = e.get("choices") if isinstance(e.get("choices"), list) else []
        wcs = [len(_v3_tokens(str(ch))) for ch in choices]
        ans = e.get("answer")
        if wcs and isinstance(ans, int) and 0 <= ans < len(wcs):
            aw = wcs[ans]
            mx, mn = max(wcs), min(wcs)
            if aw == mx:
                lb += 1.0 / wcs.count(mx)
            if aw == mn:
                sb += 1.0 / wcs.count(mn)
            buckets = [_v3_starter_bucket(_v3_tokens(str(ch))) for ch in choices]
            sg += 1.0 / buckets.count(buckets[ans])
        if e.get("topicHard") is True:
            topic_hard += 1
        ids = [e.get("promptCueId"), e.get("answerCueId")]
        if all(isinstance(x, int) and not isinstance(x, bool) for x in ids):
            cue_sets.append(frozenset(ids))
    n = len(bell)
    bell_disjoint = _exact_max_disjoint_cue_sets(cue_sets) if cue_sets else 0

    sweeps: list[float] = []
    tile_total = 0
    case_leak = 0
    decoy_letter_counts: Counter = Counter()
    decoy_word_counts: Counter = Counter()
    for e in press:
        if not isinstance(e, dict):
            continue
        tiles = e.get("tiles") if isinstance(e.get("tiles"), list) else []
        targets = e.get("targets") if isinstance(e.get("targets"), list) else []
        for t in tiles:
            if isinstance(t, str):
                tile_total += 1
                if t != t.lower():
                    case_leak += 1
        if (len(tiles) == 6 and len(targets) == 3
                and all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < 6 for i in targets)
                and len(set(targets)) == 3):
            tset = set(targets)
            for i in range(6):
                if i in tset or not isinstance(tiles[i], str):
                    continue
                dw = tiles[i].lower()
                if dw:
                    decoy_letter_counts[dw[0]] += 1
                    decoy_word_counts[dw] += 1
            vals = [(len(str(tiles[i])), 1 if i in tset else 0) for i in range(6)]
            valid = fav = 0
            for sub in itertools.combinations(range(6), 3):
                chosen = [vals[i][0] for i in sub]
                rest = [vals[i][0] for i in range(6) if i not in sub]
                if min(chosen) >= max(rest):
                    valid += 1
                    if all(vals[i][1] == 1 for i in sub):
                        fav += 1
            sweeps.append(fav / valid if valid else 0.0)
    return {
        "press": len(press),
        "bell": len(bell),
        "bellDisjoint": bell_disjoint,
        "topicHard": topic_hard,
        "longestBias": lb / n if n else 0.0,
        "shortestBias": sb / n if n else 0.0,
        "starterBias": sg / n if n else 0.0,
        "pressSweepAvg": (sum(sweeps) / len(sweeps)) if sweeps else 0.0,
        "pressSweepMax": max(sweeps) if sweeps else 0.0,
        "caseShortcut": (case_leak / tile_total) if tile_total else 0.0,
        "caseLeak": case_leak,
        "decoyLetterMax": (max(decoy_letter_counts.values()) / sum(decoy_letter_counts.values()))
                          if decoy_letter_counts else 0.0,
        "decoyWordMax": (max(decoy_word_counts.values()) / len(press))
                        if press and decoy_word_counts else 0.0,
        "decoyLetterTop": decoy_letter_counts.most_common(1)[0] if decoy_letter_counts else ("", 0),
        "decoyWordTop": decoy_word_counts.most_common(1)[0] if decoy_word_counts else ("", 0),
    }


def build_v3(slug: str, cues: list[dict], note_catalog: dict | None,
             echo_start: float | None) -> tuple[dict, dict]:
    """Deterministic Press Deck + Closing Bell pack (v3) for one episode."""
    use_cues = list(cues)
    if echo_start is not None:
        use_cues = [c for c in use_cues if float(c["end"]) <= float(echo_start) + 1e-6]
    press = _v3_press_entries(slug, use_cues, note_catalog)
    bell, (lb, sb, sg) = _v3_bell_entries(slug, use_cues, note_catalog)
    payload = {"version": 1, "press": press, "bell": bell}
    rev = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:8]
    v3 = {"version": 1, "rev": rev, "press": press, "bell": bell}
    metrics = _v3_metrics(v3, use_cues)
    metrics["longestBias"] = lb
    metrics["shortestBias"] = sb
    metrics["starterBias"] = sg
    return v3, metrics


def validate_v3(v3: dict, slug: str, cues: list[dict], echo_start: float | None,
                catalog: dict | None = None) -> list[str]:
    """Entry-level strict validation for v3 (schema, rev, press/bell whitelist)."""
    errors: list[str] = []
    where = f"{slug}.v3"
    if not isinstance(v3, dict):
        return [f"{where}: missing v3 object"]
    if v3.get("version") != 1:
        _err(errors, where, f"version must be 1 (got {v3.get('version')!r})")
    for key in ("version", "rev", "press", "bell"):
        if key not in v3:
            _err(errors, where, f"missing key {key}")
    press = v3.get("press")
    bell = v3.get("bell")
    if not isinstance(press, list):
        _err(errors, where, "press must be an array")
        press = []
    if not isinstance(bell, list):
        _err(errors, where, "bell must be an array")
        bell = []
    expected_rev = hashlib.sha256(
        json.dumps({"version": 1, "press": press, "bell": bell},
                   sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:8]
    if v3.get("rev") != expected_rev:
        _err(errors, where, f"rev mismatch: {v3.get('rev')!r} != {expected_rev!r}")

    cue_by_idx = {c["idx"]: c for c in cues}
    other_cue_words_cache: dict[int, dict[str, set[int]]] = {}

    def _other_words(cue_idx: int) -> dict[str, set[int]]:
        if cue_idx not in other_cue_words_cache:
            m: dict[str, set[int]] = defaultdict(set)
            for oc in cues:
                if oc["idx"] == cue_idx:
                    continue
                for w in oc["tokens"]:
                    m[w].add(oc["idx"])
            other_cue_words_cache[cue_idx] = m
        return other_cue_words_cache[cue_idx]

    seen_press_ids: set[str] = set()
    for i, e in enumerate(press):
        pw = f"{where}.press[{i}]"
        if not isinstance(e, dict):
            _err(errors, pw, "must be an object")
            continue
        if set(e.keys()) != V3_PRESS_KEYS:
            _err(errors, pw, f"keys must be exactly {sorted(V3_PRESS_KEYS)} (got {sorted(e.keys())})")
        if "role" in e:
            _err(errors, pw, "must not contain role field")
        eid = e.get("id")
        if not isinstance(eid, str) or not eid.startswith(f"{slug}-p"):
            _err(errors, pw, f"bad id {eid!r}")
        elif eid in seen_press_ids:
            _err(errors, pw, f"duplicate id {eid!r}")
        else:
            seen_press_ids.add(eid)
        cue_ids = e.get("cueIds")
        if not (isinstance(cue_ids, list) and len(cue_ids) == 1
                and isinstance(cue_ids[0], int) and not isinstance(cue_ids[0], bool)):
            _err(errors, pw, "cueIds must be a single-element integer list")
            continue
        cue = cue_by_idx.get(cue_ids[0])
        if cue is None:
            _err(errors, pw, f"unknown cueId {cue_ids[0]}")
            continue
        st, en = e.get("startSec"), e.get("endSec")
        if not (_is_num(st) and _is_num(en)):
            _err(errors, pw, "startSec/endSec must be numbers")
            continue
        if abs(st - cue["start"]) > 0.011 or abs(en - cue["end"]) > 0.011:
            _err(errors, pw, f"bounds {st}-{en} do not match cue {cue['start']}-{cue['end']}")
        dur = round(en - st, 2)
        if not (3.0 - 1e-9 <= dur <= 5.8 + 1e-9):
            _err(errors, pw, f"duration {dur:.2f}s outside 3.0-5.8s")
        if st <= 10.0 + 1e-9:
            _err(errors, pw, f"startSec {st} must be > 10s")
        if echo_start is not None and en > float(echo_start) + 1e-6:
            _err(errors, pw, f"endSec {en} exceeds echo_start_s {echo_start}")
        text = e.get("text")
        if not isinstance(text, str) or not text.strip():
            _err(errors, pw, "text must be non-empty")
            continue
        if not _is_ascii_clean(text):
            _err(errors, pw, "text is not ASCII clean")
        if re.search(r"\bmetta\b", text, re.IGNORECASE):
            _err(errors, pw, "text contains Metta")
        if text != cue["text"]:
            _err(errors, pw, "text does not match cue text")
        toks = cue["tokens"]
        if not (8 <= len(toks) <= 18):
            _err(errors, pw, f"word count {len(toks)} outside 8-18")
        tiles = e.get("tiles")
        targets = e.get("targets")
        if not (isinstance(tiles, list) and len(tiles) == 6 and all(isinstance(t, str) for t in tiles)):
            _err(errors, pw, "tiles must be 6 strings")
            continue
        if len(set(tiles)) != 6:
            _err(errors, pw, "tiles must be 6 unique words")
        for t in tiles:
            if t != t.lower():
                _err(errors, pw, f"tile {t!r} must be lowercase")
            if not (4 <= len(t) <= 14):
                _err(errors, pw, f"tile {t!r} length outside 4-14")
            if not t.isalpha():
                _err(errors, pw, f"tile {t!r} must be alphabetic")
        if not (isinstance(targets, list) and len(targets) == 3
                and all(isinstance(x, int) and not isinstance(x, bool) for x in targets)):
            _err(errors, pw, "targets must be 3 integer indices")
            continue
        if len(set(targets)) != 3 or any(not (0 <= x < 6) for x in targets):
            _err(errors, pw, "targets must be 3 unique indices in 0..5")
            continue
        target_words = [tiles[x] for x in targets]
        positions: list[int] = []
        for tw in target_words:
            if not (4 <= len(tw) <= 14) or not tw.isalpha() or tw in V3_CONTENT_STOP:
                _err(errors, pw, f"target {tw!r} is not a valid content word")
            if tw in toks:
                positions.append(toks.index(tw))
            else:
                _err(errors, pw, f"target {tw!r} not in cue text")
        if len(positions) == 3 and positions != sorted(positions):
            _err(errors, pw, f"targets not in ascending spoken order ({positions})")
        if len({_v3_stem_key(w) for w in target_words}) != 3:
            _err(errors, pw, "targets must have 3 distinct stems")
        clip_forms: set[str] = set()
        for w in toks:
            clip_forms |= set(_word_forms(w))
        decoy_words = [tiles[i] for i in range(6) if i not in set(targets)]
        for dw in decoy_words:
            if set(_word_forms(dw)) & clip_forms:
                _err(errors, pw, f"decoy {dw!r} shares a stem with cue text")
            if dw in toks:
                _err(errors, pw, f"decoy {dw!r} appears in cue text")
        matched = any(
            all(abs(len(perm[i]) - len(target_words[i])) <= 2 for i in range(3))
            for perm in itertools.permutations(decoy_words)
        )
        if not matched:
            _err(errors, pw, f"no decoy/target pairing within |len diff| <= 2 "
                             f"(targets={target_words}, decoys={decoy_words})")
        other_words = _other_words(cue["idx"])
        for dw in decoy_words:
            if dw not in other_words:
                _err(errors, pw, f"decoy {dw!r} not found in another cue of {slug}")
        if all(dw in other_words for dw in decoy_words):
            distinct_cues = any(
                len(set(combo)) == 3
                for combo in itertools.product(*[sorted(other_words[dw]) for dw in decoy_words])
            )
            if not distinct_cues:
                _err(errors, pw, "3 decoys cannot be sourced from 3 distinct other cues")
        alts: list[list[str]] = []
        for tw in target_words:
            cand = sorted({
                w for w in other_words
                if 4 <= len(w) <= 14 and w.isalpha() and w not in V3_CONTENT_STOP
                and not (set(_word_forms(w)) & clip_forms)
                and abs(len(w) - len(tw)) <= 2
            })
            alts.append(cand)
        combos = 0

        def _rec(i: int, chosen: list[str]) -> None:
            nonlocal combos
            if combos >= 2:
                return
            if i == 3:
                combos += 1
                return
            for d in alts[i]:
                if d in chosen:
                    continue
                _rec(i + 1, chosen + [d])

        _rec(0, [])
        if combos < 2:
            _err(errors, pw, f"fewer than 2 distinct decoy combinations (found {combos})")
        tset = set(targets)
        vals = [(len(tiles[i]), 1 if i in tset else 0) for i in range(6)]
        valid = fav = 0
        for sub in itertools.combinations(range(6), 3):
            chosen = [vals[i][0] for i in sub]
            rest = [vals[i][0] for i in range(6) if i not in sub]
            if min(chosen) >= max(rest):
                valid += 1
                if all(vals[i][1] == 1 for i in sub):
                    fav += 1
        sweep = fav / valid if valid else 0.0
        if sweep > 0.05 + 1e-9:
            _err(errors, pw, f"length-sweep all-3-longest probability {sweep:.4f} exceeds 5%")
        note_ids = e.get("noteIds")
        if not isinstance(note_ids, list) or not all(isinstance(x, str) for x in note_ids):
            _err(errors, pw, "noteIds must be a list of strings")
        elif catalog is not None:
            for nid in note_ids:
                if nid not in catalog:
                    _err(errors, pw, f"noteIds references unknown note {nid!r}")

    comp_by_idx = {c["idx"]: _v3_is_complete_sentence(c) for c in cues}
    comp_by_text: dict[str, list[dict]] = defaultdict(list)
    for c in cues:
        if comp_by_idx[c["idx"]]:
            comp_by_text[c["text"]].append(c)
    seen_bell_ids: set[str] = set()
    for i, e in enumerate(bell):
        bw = f"{where}.bell[{i}]"
        if not isinstance(e, dict):
            _err(errors, bw, "must be an object")
            continue
        if set(e.keys()) != V3_BELL_KEYS:
            _err(errors, bw, f"keys must be exactly {sorted(V3_BELL_KEYS)} (got {sorted(e.keys())})")
        eid = e.get("id")
        if not isinstance(eid, str) or not eid.startswith(f"{slug}-b"):
            _err(errors, bw, f"bad id {eid!r}")
        elif eid in seen_bell_ids:
            _err(errors, bw, f"duplicate id {eid!r}")
        else:
            seen_bell_ids.add(eid)
        tier = e.get("tier")
        if tier not in (1, 2):
            _err(errors, bw, f"tier must be 1 or 2 (got {tier!r})")
        if not isinstance(e.get("topicHard"), bool):
            _err(errors, bw, "topicHard must be a boolean")
        p_id, a_id = e.get("promptCueId"), e.get("answerCueId")
        if not (isinstance(p_id, int) and not isinstance(p_id, bool)
                and isinstance(a_id, int) and not isinstance(a_id, bool)):
            _err(errors, bw, "promptCueId/answerCueId must be integers")
            continue
        if a_id != p_id + 1:
            _err(errors, bw, f"answerCueId {a_id} must equal promptCueId + 1 ({p_id + 1})")
        a = cue_by_idx.get(p_id)
        b = cue_by_idx.get(a_id)
        if a is None or b is None:
            _err(errors, bw, f"unknown prompt/answer cue {p_id}->{a_id}")
            continue
        if not comp_by_idx.get(p_id) or not comp_by_idx.get(a_id):
            _err(errors, bw, "prompt/answer cue fails single-cue complete-sentence whitelist")
        pst, pen = e.get("promptStartSec"), e.get("promptEndSec")
        ast, aen = e.get("answerStartSec"), e.get("answerEndSec")
        if not all(_is_num(x) for x in (pst, pen, ast, aen)):
            _err(errors, bw, "cue start/end seconds must be numbers")
            continue
        if (abs(pst - a["start"]) > 0.011 or abs(pen - a["end"]) > 0.011
                or abs(ast - b["start"]) > 0.011 or abs(aen - b["end"]) > 0.011):
            _err(errors, bw, "cue bounds do not match SRT cues")
        if pst <= 10.0 + 1e-9:
            _err(errors, bw, f"promptStartSec {pst} must be > 10s")
        if echo_start is not None and aen > float(echo_start) + 1e-6:
            _err(errors, bw, f"answerEndSec {aen} exceeds echo_start_s {echo_start}")
        if e.get("promptText") != a["text"]:
            _err(errors, bw, "promptText does not match prompt cue")
        if e.get("answerText") != b["text"]:
            _err(errors, bw, "answerText does not match answer cue")
        gap = round(b["start"] - a["end"], 2)
        if gap < -1e-9 or gap > 1.5 + 1e-9:
            _err(errors, bw, f"cue gap {gap:.2f}s outside 0-1.5s")
        if _v3_ends_question(a["text"]):
            if tier != 1:
                _err(errors, bw, f"question prompt must be tier 1 (got {tier!r})")
        else:
            if tier != 2:
                _err(errors, bw, f"non-question prompt must be tier 2 (got {tier!r})")
            elif not _v3_bell_bridge_ok(a, b):
                _err(errors, bw, "tier-2 pair lacks stem overlap / discourse bridge / anaphora")
        choices = e.get("choices")
        answer = e.get("answer")
        if not (isinstance(choices, list) and len(choices) == 3 and all(isinstance(x, str) for x in choices)):
            _err(errors, bw, "choices must be 3 strings")
            continue
        if not (isinstance(answer, int) and not isinstance(answer, bool) and answer in (0, 1, 2)):
            _err(errors, bw, f"answer must be 0, 1, or 2 (got {answer!r})")
            continue
        if choices[answer] != b["text"]:
            _err(errors, bw, "choices[answer] must equal answerText")
        if len(set(choices)) != 3:
            _err(errors, bw, "choices must be 3 distinct sentences")
        wc_b = len(b["tokens"])
        bk = _v3_starter_bucket(b["tokens"])
        decoy_texts = [choices[j] for j in range(3) if j != answer]
        decoy_candidates: list[list[dict]] = []
        for dtxt in decoy_texts:
            cands = comp_by_text.get(dtxt, [])
            if not cands:
                _err(errors, bw, f"decoy {dtxt!r} is not a complete single-cue sentence in {slug}")
                decoy_candidates.append([])
                continue
            valid_c: list[dict] = []
            for c in cands:
                if c["idx"] in (p_id, a_id):
                    continue
                if not (c["start"] - b["end"] >= 15.0 - 1e-9
                        or a["start"] - c["end"] >= 15.0 - 1e-9):
                    continue
                if abs(len(c["tokens"]) - wc_b) > 0.30 * wc_b + 1e-9:
                    continue
                if _v3_starter_bucket(c["tokens"]) != bk:
                    continue
                valid_c.append(c)
            if not valid_c:
                _err(errors, bw, f"decoy {dtxt!r} violates distance/starter/word-count constraints")
            decoy_candidates.append(valid_c)
        if all(decoy_candidates):
            pair_stems = _v3_content_stems(a["tokens"]) | _v3_content_stems(b["tokens"])
            any_overlap = any(
                any(w.isalpha() and len(w) >= 4 and _v3_stem_key(w) in pair_stems for w in c["tokens"])
                for cands in decoy_candidates for c in cands
            )
            if e.get("topicHard") is True and not any_overlap:
                _err(errors, bw, "topicHard=true but no decoy shares a content-word stem with prompt/answer")
            if e.get("topicHard") is False and any_overlap:
                _err(errors, bw, "topicHard=false but a decoy shares a content-word stem with prompt/answer")
        note_ids = e.get("noteIds")
        if not isinstance(note_ids, list) or not all(isinstance(x, str) for x in note_ids):
            _err(errors, bw, "noteIds must be a list of strings")
        elif catalog is not None:
            for nid in note_ids:
                if nid not in catalog:
                    _err(errors, bw, f"noteIds references unknown note {nid!r}")
    return errors


def validate_v3_gates(v3: dict, slug: str, cues: list[dict] | None = None) -> list[str]:
    """Permanent pack-level v3 gates (pool minimums, anti-shortcut biases)."""
    errors: list[str] = []
    where = f"{slug}.v3"
    m = _v3_metrics(v3, cues)
    if m["press"] < 10:
        _err(errors, where, f"press needs >= 10 clips (got {m['press']})")
    if m["bell"] < 6:
        _err(errors, where, f"bell needs >= 6 pairs (got {m['bell']})")
    if m["bellDisjoint"] < 6:
        _err(errors, where, f"bellDisjoint needs >= 6 (got {m['bellDisjoint']})")
    press_cue_ids: set[int] = set()
    for e in v3.get("press", []) if isinstance(v3.get("press"), list) else []:
        if isinstance(e, dict) and isinstance(e.get("cueIds"), list):
            press_cue_ids.update(x for x in e["cueIds"] if isinstance(x, int) and not isinstance(x, bool))
    if len(press_cue_ids) < 6:
        _err(errors, where, f"press needs >= 6 non-overlapping single-cue clips (got {len(press_cue_ids)})")
    if m["longestBias"] > 0.45 + 1e-9:
        _err(errors, where, f"bell longest-bias {m['longestBias']:.3f} exceeds 45%")
    if m["shortestBias"] > 0.45 + 1e-9:
        _err(errors, where, f"bell shortest-bias {m['shortestBias']:.3f} exceeds 45%")
    if m["starterBias"] > 0.55 + 1e-9:
        _err(errors, where, f"bell starter-bias {m['starterBias']:.3f} exceeds 55%")
    if m["pressSweepAvg"] > 0.05 + 1e-9:
        _err(errors, where, f"press length-sweep avg {m['pressSweepAvg']:.4f} exceeds 5%")
    if m["pressSweepMax"] > 0.05 + 1e-9:
        _err(errors, where, f"press length-sweep max {m['pressSweepMax']:.4f} exceeds 5%")
    if m["caseShortcut"] != 0.0 or m["caseLeak"] != 0:
        _err(errors, where, f"press case shortcut must be 0% (leaks={m['caseLeak']})")
    if m["decoyLetterMax"] > 0.25 + 1e-9:
        _err(errors, where, f"press max decoy first-letter share {m['decoyLetterMax']:.3f} "
                            f"({m['decoyLetterTop'][0]!r}) exceeds 25%")
    if m["decoyWordMax"] > 0.20 + 1e-9:
        _err(errors, where, f"press max decoy word clip share {m['decoyWordMax']:.3f} "
                            f"({m['decoyWordTop'][0]!r}) exceeds 20%")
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

        echo_start = find_echo_start_s(ep, segs)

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

        v2, v2_stats = build_v2(ep, duration, notes, echo_start, source=pack)
        pack["v2"] = v2
        v2_catalog = _build_note_catalog(notes, segs, pack)
        v2_errors = validate_v2(v2, slug, duration, echo_start, catalog=v2_catalog)
        v2_errors.extend(validate_note_catalog_variants(v2_catalog, slug))
        all_errors.extend(v2_errors)
        v2_ready = bool(
            not v2_errors
            and len(v2.get("switch", [])) >= 8
            and len(v2.get("court", [])) >= 8
            and len(v2.get("stealth", [])) >= 3
            and v2.get("starter") in v2.get("pairs", {})
        )
        v2_reason = ""
        if not v2_ready:
            if v2_errors:
                v2_reason = v2_errors[0]
            else:
                v2_reason = (f"insufficient v2 pools: switch={len(v2.get('switch', []))} "
                             f"court={len(v2.get('court', []))} stealth={len(v2.get('stealth', []))}")

        numbered = parse_srt_numbered(ROOT / ep["srt"])
        v3_echo_limit = float(echo_start) if echo_start is not None else round(duration - 140.0, 2)
        v3_cues = _v3_clean_cues(numbered, v3_echo_limit)
        v3, v3_stats = build_v3(slug, v3_cues, v2_catalog, v3_echo_limit)
        pack["v3"] = v3
        v3_errors = validate_v3(v3, slug, v3_cues, v3_echo_limit, catalog=v2_catalog)
        all_errors.extend(v3_errors)
        v3_metrics = _v3_metrics(v3, v3_cues)
        press_ready = bool(v3_metrics["press"] >= 10)
        bell_ready = bool(v3_metrics["bell"] >= 6 and v3_metrics["bellDisjoint"] >= 6)
        v3_ready = press_ready and bell_ready
        if v3_ready:
            v3_reason = ""
        elif v3_errors:
            v3_reason = v3_errors[0]
        elif not bell_ready:
            v3_reason = "insufficient_bell_pairs"
        else:
            v3_reason = "insufficient_press_clips"

        packs[slug] = pack
        manifest_entries.append({
            "number": ep["number"],
            "slug": slug,
            "title": ep["title"],
            "shortTitle": pack.get("shortTitle"),
            "themeTag": curated_eps.get(slug, {}).get("themeTag") or "热点深聊",
            "difficulty": curated_eps.get(slug, {}).get("difficulty") or "B1",
            "audio": ep["audio"],
            "gameAudio": f"audio-game/{slug}.mp3",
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
            "arcadeV2": {
                "ready": v2_ready,
                "rev": v2.get("rev"),
                "starter": v2.get("starter"),
                "switch": len(v2.get("switch", [])),
                "court": len(v2.get("court", [])),
                "stealth": len(v2.get("stealth", [])),
                "noteHits": v2_stats.get("noteHits", 0),
                "reason": v2_reason,
            },
            "arcadeV3": {
                "ready": v3_ready,
                "pressReady": press_ready,
                "bellReady": bell_ready,
                "rev": v3.get("rev"),
                "press": v3_metrics["press"],
                "bell": v3_metrics["bell"],
                "bellDisjoint": v3_metrics["bellDisjoint"],
                "topicHard": v3_metrics["topicHard"],
                "reason": v3_reason,
            },
        })

    if all_errors:
        msg = "Validation failed:\n  - " + "\n  - ".join(all_errors)
        raise ValueError(msg)

    manifest_entries.sort(key=lambda x: x["number"], reverse=True)
    manifest = {
        "version": "1.0",
        "generatedAt": generated_at,
        "v2": {"version": 2, "featured": "ep07"},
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
                av2 = m["arcadeV2"]
                print(f"  {m['slug']}: {m['shortTitle']} | {m['themeTag']} | {m['difficulty']} | "
                      f"sniper={m['counts']['sniper']} court={m['counts']['court']} echo={m['counts']['echo']} "
                      f"[v2 switch={av2['switch']} court={av2['court']} stealth={av2['stealth']} "
                      f"noteHits={av2['noteHits']} rev={av2['rev']}] [{tag}]")
                av3 = m["arcadeV3"]
                print(f"      v3 press={av3['press']} bell={av3['bell']} disjoint={av3['bellDisjoint']} "
                      f"topicHard={av3['topicHard']} rev={av3['rev']} ready={av3['ready']}")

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


def _v2_court_disjoint_stats(v2: dict) -> tuple[int, int]:
    clips = v2.get("clips", {}) if isinstance(v2.get("clips"), dict) else {}
    pairs = v2.get("pairs", {}) if isinstance(v2.get("pairs"), dict) else {}
    court = v2.get("court", []) if isinstance(v2.get("court"), list) else []
    cue_sets: list[frozenset[int]] = []
    for pid in court:
        pair = pairs.get(pid)
        if not isinstance(pair, dict):
            continue
        cues: set[int] = set()
        ok = True
        for cid in pair.get("clipIds", []):
            clip = clips.get(cid)
            if not isinstance(clip, dict):
                ok = False
                break
            cids = clip.get("cueIds", [])
            if not isinstance(cids, list):
                ok = False
                break
            cues.update(cids)
        if ok and cues:
            cue_sets.append(frozenset(cues))
    max_disjoint = _exact_max_disjoint_cue_sets(cue_sets)
    return max_disjoint, max_disjoint // 2


def _v2_stealth_max_duration(v2: dict) -> float:
    clips = v2.get("clips", {}) if isinstance(v2.get("clips"), dict) else {}
    pairs = v2.get("pairs", {}) if isinstance(v2.get("pairs"), dict) else {}
    stealth = v2.get("stealth", []) if isinstance(v2.get("stealth"), list) else []
    durs: list[float] = []
    for pid in stealth:
        pair = pairs.get(pid)
        if not isinstance(pair, dict):
            continue
        for cid in pair.get("clipIds", []):
            clip = clips.get(cid)
            if isinstance(clip, dict) and _is_num(clip.get("startSec")) and _is_num(clip.get("endSec")):
                durs.append(round(float(clip["endSec"]) - float(clip["startSec"]), 2))
    return max(durs) if durs else 0.0



def validate_arcade_v4_data(raw_eps: list[dict], errors: list[str]) -> dict:
    """Permanent v4 gates: pet-data, connections-data, debate-data, vocab-dict."""
    all_slugs = {f"ep{i:02d}" for i in range(1, 10)}
    durations: dict[str, float] = {}
    for ep in raw_eps:
        slug = ep["slug"]
        game_audio = ROOT / f"audio-game/{slug}.mp3"
        src = game_audio if game_audio.exists() else ROOT / ep["audio"]
        try:
            durations[slug] = round(audio_duration(src), 2)
        except Exception:
            pass
    stats: dict = {}

    def _load(name: str):
        path = PLAY_DIR / name
        if not path.exists():
            errors.append(f"{name}: missing from play-data/")
            return None, 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{name}: invalid JSON ({exc})")
            return None, path.stat().st_size
        return data, path.stat().st_size

    def _word_in(word: str, text: str) -> bool:
        return bool(re.search(r"(?<![\w'-])" + re.escape(word) + r"(?![\w'-])", text, re.I))

    def _phrase_in(phrase: str, text: str) -> bool:
        p = re.sub(r"[\s-]+", " ", phrase.lower()).strip()
        t = re.sub(r"[\s-]+", " ", text.lower())
        return p in t

    def _bounds_ok(s, e, ep) -> bool:
        dur = durations.get(ep)
        return _is_num(s) and _is_num(e) and dur is not None and 0 <= s < e <= dur + 1e-6

    # ---- 2) pet-data.json ----
    pet, pet_size = _load("pet-data.json")
    stats["pet_size"] = pet_size
    if isinstance(pet, dict):
        stages = pet.get("stages")
        expected_min = [0, 400, 1100, 2200, 3700, 5700, 8100, 10900, 14100, 17700, 21700, 26500, 31900, 37900, 44600, 52000, 60200, 69200, 79100, 89900, 101700, 115700, 132200, 151700, 174700, 201700, 232700, 268200, 308700, 354700, 406700, 466700, 536700, 618700, 713700, 823700, 949700, 1093700, 1257700, 1443700, 1653700, 1903700, 2198700, 2543700, 2943700, 3403700, 3933700, 4538700, 5228700, 6013700, 6903700, 7953700, 9203700, 10703700, 12503700, 14653700, 17203700, 20203700, 23753700, 27953700]
        if not isinstance(stages, list) or len(stages) != 60:
            errors.append(f"pet-data.json: stages must have 60 items (got {len(stages) if isinstance(stages, list) else type(stages).__name__})")
        else:
            for i, st in enumerate(stages):
                if not isinstance(st, dict):
                    errors.append(f"pet-data.json: stages[{i}] must be an object")
                    continue
                if st.get("level") != i + 1:
                    errors.append(f"pet-data.json: stages[{i}].level must be {i + 1} (got {st.get('level')!r})")
                if st.get("minFed") != expected_min[i]:
                    errors.append(f"pet-data.json: stages[{i}].minFed must be {expected_min[i]} (got {st.get('minFed')!r})")
                need_next = expected_min[i + 1] - expected_min[i] if i + 1 < len(expected_min) else 0
                if st.get("needNext") != need_next:
                    errors.append(f"pet-data.json: stages[{i}].needNext must be {need_next} (got {st.get('needNext')!r})")
                for k in ("name", "badge"):
                    if not isinstance(st.get(k), str) or not st[k].strip():
                        errors.append(f"pet-data.json: stages[{i}].{k} missing/empty")
                if not isinstance(st.get("accessories"), list) or not st["accessories"]:
                    errors.append(f"pet-data.json: stages[{i}].accessories must be a non-empty list")
                if not isinstance(st.get("lines"), list) or not st["lines"]:
                    errors.append(f"pet-data.json: stages[{i}].lines must be a non-empty list")
        ach = pet.get("achievements")
        req_ids = ["first_run", "combo_10", "debate_1", "debate_all",
                   "conn_1", "conn_perfect", "gull_lv4", "vocab_20"]
        if not isinstance(ach, list) or len(ach) != 8:
            errors.append(f"pet-data.json: achievements must have 8 items (got {len(ach) if isinstance(ach, list) else type(ach).__name__})")
        else:
            ids = [a.get("id") for a in ach if isinstance(a, dict)]
            if len(ids) != 8 or set(ids) != set(req_ids):
                errors.append(f"pet-data.json: achievement ids must be exactly {req_ids} (got {ids})")
            for i, a in enumerate(ach):
                if not isinstance(a, dict):
                    errors.append(f"pet-data.json: achievements[{i}] must be an object")
                    continue
                for k in ("id", "icon", "name", "desc"):
                    if not isinstance(a.get(k), str) or not a[k].strip():
                        errors.append(f"pet-data.json: achievements[{i}].{k} missing/empty")
        quips = pet.get("quips")
        if not isinstance(quips, list) or len(quips) < 19:
            errors.append(f"pet-data.json: quips must have >= 19 items (got {len(quips) if isinstance(quips, list) else type(quips).__name__})")
        else:
            ep_counts: Counter = Counter()
            for i, q in enumerate(quips):
                w = f"pet-data.json.quips[{i}]"
                if not isinstance(q, dict):
                    errors.append(f"{w}: must be an object")
                    continue
                ep = q.get("ep")
                if ep not in durations:
                    errors.append(f"{w}: unknown ep {ep!r}")
                else:
                    ep_counts[ep] += 1
                for k in ("en", "zh", "highlight"):
                    if not isinstance(q.get(k), str) or not q[k].strip():
                        errors.append(f"{w}: {k} missing/empty")
                if q.get("audio") != f"audio-game/{ep}.mp3":
                    errors.append(f"{w}: audio must be audio-game/{ep}.mp3 (got {q.get('audio')!r})")
                if q.get("audioFallback") != f"audio/{ep}.mp3":
                    errors.append(f"{w}: audioFallback must be audio/{ep}.mp3 (got {q.get('audioFallback')!r})")
                s, e = q.get("start"), q.get("end")
                if not _bounds_ok(s, e, ep):
                    errors.append(f"{w}: invalid clip bounds [{s}, {e}] for {ep} duration {durations.get(ep)}")
                hl = q.get("highlight")
                en = q.get("en")
                if isinstance(hl, str) and isinstance(en, str) and hl.lower() not in en.lower():
                    errors.append(f"{w}: highlight {hl!r} not found in en")
            missing_eps = sorted(all_slugs - set(ep_counts))
            if missing_eps:
                errors.append(f"pet-data.json: quips missing episodes {missing_eps}")
            stats["quips"] = ep_counts

    # ---- 3) connections-data.json ----
    conn, conn_size = _load("connections-data.json")
    stats["conn_size"] = conn_size
    if isinstance(conn, dict):
        puzzles = conn.get("puzzles")
        if not isinstance(puzzles, list) or len(puzzles) < 7:
            errors.append(f"connections-data.json: puzzles must have >= 7 items (got {len(puzzles) if isinstance(puzzles, list) else type(puzzles).__name__})")
        else:
            seen_pids: set[str] = set()
            puzzle_eps: set[str] = set()
            for pi, pz in enumerate(puzzles):
                w = f"connections-data.json.puzzles[{pi}]"
                if not isinstance(pz, dict):
                    errors.append(f"{w}: must be an object")
                    continue
                pid = pz.get("id")
                if not isinstance(pid, str) or not pid or pid in seen_pids:
                    errors.append(f"{w}: bad/duplicate id {pid!r}")
                else:
                    seen_pids.add(pid)
                for k in ("title", "epHint"):
                    if not isinstance(pz.get(k), str) or not pz[k].strip():
                        errors.append(f"{w}: {k} missing/empty")
                groups = pz.get("groups")
                if not isinstance(groups, list) or len(groups) != 4:
                    errors.append(f"{w}: groups must have 4 items (got {len(groups) if isinstance(groups, list) else type(groups).__name__})")
                    continue
                colors = [g.get("color") for g in groups if isinstance(g, dict)]
                if len(colors) != 4 or set(colors) != {"yellow", "green", "blue", "purple"}:
                    errors.append(f"{w}: group colors must be yellow/green/blue/purple (got {colors})")
                seen_words: set[str] = set()
                for gi, g in enumerate(groups):
                    gw = f"{w}.groups[{gi}]"
                    if not isinstance(g, dict):
                        errors.append(f"{gw}: must be an object")
                        continue
                    for k in ("color", "title", "desc"):
                        if not isinstance(g.get(k), str) or not g[k].strip():
                            errors.append(f"{gw}: {k} missing/empty")
                    cards = g.get("cards")
                    if not isinstance(cards, list) or len(cards) != 4:
                        errors.append(f"{gw}: cards must have 4 items (got {len(cards) if isinstance(cards, list) else type(cards).__name__})")
                        continue
                    for ci, card in enumerate(cards):
                        cw = f"{gw}.cards[{ci}]"
                        if not isinstance(card, dict):
                            errors.append(f"{cw}: must be an object")
                            continue
                        for k in ("w", "zh", "p", "ep", "en", "audio", "audioFallback"):
                            if not isinstance(card.get(k), str) or not card[k].strip():
                                errors.append(f"{cw}: {k} missing/empty")
                        wd = card.get("w")
                        ep = card.get("ep")
                        if isinstance(wd, str):
                            key = wd.lower()
                            if key in seen_words:
                                errors.append(f"{cw}: duplicate card word {wd!r} in puzzle {pid!r}")
                            seen_words.add(key)
                        if ep not in durations:
                            errors.append(f"{cw}: unknown ep {ep!r}")
                        else:
                            puzzle_eps.add(ep)
                        if card.get("audio") != f"audio-game/{ep}.mp3":
                            errors.append(f"{cw}: audio must be audio-game/{ep}.mp3 (got {card.get('audio')!r})")
                        if card.get("audioFallback") != f"audio/{ep}.mp3":
                            errors.append(f"{cw}: audioFallback must be audio/{ep}.mp3 (got {card.get('audioFallback')!r})")
                        s, e = card.get("start"), card.get("end")
                        if not _bounds_ok(s, e, ep):
                            errors.append(f"{cw}: invalid clip bounds [{s}, {e}] for {ep} duration {durations.get(ep)}")
                        if isinstance(wd, str) and isinstance(card.get("en"), str) and not _word_in(wd, card["en"]):
                            errors.append(f"{cw}: word {wd!r} not found in en")
            for need in ("ep08", "ep09"):
                if need not in puzzle_eps:
                    errors.append(f"connections-data.json: puzzles must cover {need}")
            stats["puzzle_count"] = len(puzzles)
        pool = conn.get("randomPool")
        if not isinstance(pool, list) or len(pool) < 120:
            errors.append(f"connections-data.json: randomPool must have >= 120 items (got {len(pool) if isinstance(pool, list) else type(pool).__name__})")
        else:
            tags: Counter = Counter()
            pool_eps: set[str] = set()
            pool_words: set[str] = set()
            for i, item in enumerate(pool):
                w = f"connections-data.json.randomPool[{i}]"
                if not isinstance(item, dict):
                    errors.append(f"{w}: must be an object")
                    continue
                for k in ("w", "zh", "p", "tag", "ep", "en", "audio", "audioFallback"):
                    if not isinstance(item.get(k), str) or not item[k].strip():
                        errors.append(f"{w}: {k} missing/empty")
                if not isinstance(item.get("lvl"), int) or isinstance(item.get("lvl"), bool) or not (1 <= item["lvl"] <= 6):
                    errors.append(f"{w}: lvl must be integer 1-6 (got {item.get('lvl')!r})")
                ep = item.get("ep")
                if ep not in durations:
                    errors.append(f"{w}: unknown ep {ep!r}")
                else:
                    pool_eps.add(ep)
                if isinstance(item.get("tag"), str) and item["tag"].strip():
                    tags[item["tag"]] += 1
                wd = item.get("w")
                if isinstance(wd, str):
                    key = wd.lower()
                    if key in pool_words:
                        errors.append(f"{w}: duplicate word {wd!r} in randomPool")
                    pool_words.add(key)
                    if isinstance(item.get("en"), str) and not _word_in(wd, item["en"]):
                        errors.append(f"{w}: word {wd!r} not found in en")
                if item.get("audio") != f"audio-game/{ep}.mp3":
                    errors.append(f"{w}: audio must be audio-game/{ep}.mp3 (got {item.get('audio')!r})")
                if item.get("audioFallback") != f"audio/{ep}.mp3":
                    errors.append(f"{w}: audioFallback must be audio/{ep}.mp3 (got {item.get('audioFallback')!r})")
                s, e = item.get("start"), item.get("end")
                if not _bounds_ok(s, e, ep):
                    errors.append(f"{w}: invalid clip bounds [{s}, {e}] for {ep} duration {durations.get(ep)}")
            if len(tags) < 6:
                errors.append(f"connections-data.json: randomPool must span >= 6 distinct tags (got {len(tags)})")
            rich_tags = [t for t, c in tags.items() if c >= 8]
            if len(rich_tags) < 6:
                errors.append(f"connections-data.json: randomPool must have >= 6 tags with >= 8 words (got {len(rich_tags)}: {rich_tags})")
            missing_pool_eps = sorted(all_slugs - pool_eps)
            if missing_pool_eps:
                errors.append(f"connections-data.json: randomPool missing episodes {missing_pool_eps}")
            for need in ("ep08", "ep09"):
                if need not in pool_eps:
                    errors.append(f"connections-data.json: randomPool must cover {need}")
            stats["pool_count"] = len(pool)
            stats["pool_tags"] = tags

    # ---- 4) debate-data.json ----
    deb, deb_size = _load("debate-data.json")
    stats["debate_size"] = deb_size
    if isinstance(deb, dict):
        scenarios = deb.get("scenarios")
        if not isinstance(scenarios, dict):
            errors.append("debate-data.json: scenarios must be an object")
        else:
            missing_sc = sorted(all_slugs - set(scenarios))
            if missing_sc:
                errors.append(f"debate-data.json: missing scenarios {missing_sc}")
            clip_bounds: list[tuple[str, float, float]] = []
            for ep in sorted(all_slugs):
                s = scenarios.get(ep)
                w = f"debate-data.json.scenarios.{ep}"
                if not isinstance(s, dict):
                    errors.append(f"{w}: missing/invalid scenario")
                    continue
                if s.get("id") != ep:
                    errors.append(f"{w}: id must be {ep!r} (got {s.get('id')!r})")
                for k in ("title", "setting", "playerRole", "opponentName", "opponentRole",
                          "opponentPersona", "openingLine", "openingZh"):
                    if not isinstance(s.get(k), str) or not s[k].strip():
                        errors.append(f"{w}: {k} missing/empty")
                mp = s.get("missionPhrases")
                if not isinstance(mp, list) or len(mp) != 3 or not all(isinstance(x, str) and x.strip() for x in mp):
                    errors.append(f"{w}: missionPhrases must be 3 non-empty strings")
                    mp = mp if isinstance(mp, list) else []
                if ep == "ep08":
                    exp = {"open letter", "at stake", "hold companies accountable"}
                    if set(mp) != exp:
                        errors.append(f"{w}: ep08 missionPhrases must be {sorted(exp)} (got {mp})")
                if ep == "ep09":
                    exp = {"pulled over", "commercial driver's license", "run up the chain"}
                    if set(mp) != exp:
                        errors.append(f"{w}: ep09 missionPhrases must be {sorted(exp)} (got {mp})")
                chips = s.get("starterChips")
                if not isinstance(chips, list) or len(chips) != 3 or not all(isinstance(x, str) and x.strip() for x in chips):
                    errors.append(f"{w}: starterChips must be 3 non-empty strings")
                ammo = s.get("ammoClips")
                if not isinstance(ammo, list) or len(ammo) != 3:
                    errors.append(f"{w}: ammoClips must have 3 items (got {len(ammo) if isinstance(ammo, list) else type(ammo).__name__})")
                else:
                    for ai, a in enumerate(ammo):
                        aw = f"{w}.ammoClips[{ai}]"
                        if not isinstance(a, dict):
                            errors.append(f"{aw}: must be an object")
                            continue
                        for k in ("phrase", "en", "zh", "audio", "audioFallback"):
                            if not isinstance(a.get(k), str) or not a[k].strip():
                                errors.append(f"{aw}: {k} missing/empty")
                        phrase = a.get("phrase")
                        if isinstance(phrase, str) and mp and phrase not in mp:
                            errors.append(f"{aw}: phrase {phrase!r} not in missionPhrases")
                        if isinstance(phrase, str) and isinstance(a.get("en"), str) and not _phrase_in(phrase, a["en"]):
                            errors.append(f"{aw}: phrase {phrase!r} not found in en")
                        if a.get("audio") != f"audio-game/{ep}.mp3":
                            errors.append(f"{aw}: audio must be audio-game/{ep}.mp3 (got {a.get('audio')!r})")
                        if a.get("audioFallback") != f"audio/{ep}.mp3":
                            errors.append(f"{aw}: audioFallback must be audio/{ep}.mp3 (got {a.get('audioFallback')!r})")
                        st, en_ = a.get("start"), a.get("end")
                        if not _bounds_ok(st, en_, ep):
                            errors.append(f"{aw}: invalid clip bounds [{st}, {en_}] for {ep} duration {durations.get(ep)}")
                        elif _is_num(st) and _is_num(en_):
                            clip_bounds.append((ep, float(st), float(en_)))
                replies = s.get("offlineReplies")
                if not isinstance(replies, list) or len(replies) < 3:
                    errors.append(f"{w}: offlineReplies must have >= 3 items (got {len(replies) if isinstance(replies, list) else type(replies).__name__})")
                else:
                    moods: set[str] = set()
                    for ri, r in enumerate(replies):
                        rw = f"{w}.offlineReplies[{ri}]"
                        if not isinstance(r, dict):
                            errors.append(f"{rw}: must be an object")
                            continue
                        for k in ("reply", "zh", "mood", "critReason", "coachUpgrade", "coachTip"):
                            if not isinstance(r.get(k), str) or not r[k].strip():
                                errors.append(f"{rw}: {k} missing/empty")
                        mood = r.get("mood")
                        if mood not in {"smug", "nervous", "sweating", "shocked"}:
                            errors.append(f"{rw}: mood must be smug/nervous/sweating/shocked (got {mood!r})")
                        elif isinstance(mood, str):
                            moods.add(mood)
                    if not (moods & {"smug", "nervous"}):
                        errors.append(f"{w}: offlineReplies must include a non-crit mood (smug/nervous)")
                    if not (moods & {"sweating", "shocked"}):
                        errors.append(f"{w}: offlineReplies must include a crit mood (sweating/shocked)")
                if ep == "ep09" and "metta" in json.dumps(s, ensure_ascii=False).lower():
                    errors.append(f"{w}: ep09 still contains Whisper typo 'Metta'")
            stats["debate_scenarios"] = len(scenarios)
            stats["debate_bounds"] = clip_bounds

    # ---- 5) vocab-dict.json ----
    vocab_data, vocab_size = _load("vocab-dict.json")
    stats["vocab_size"] = vocab_size
    if isinstance(vocab_data, dict):
        if len(vocab_data) < 3700:
            errors.append(f"vocab-dict.json: must have >= 3,700 entries (got {len(vocab_data)})")
        bad_entries = 0
        for w, v in vocab_data.items():
            if not isinstance(v, dict):
                bad_entries += 1
                continue
            for k in ("l", "p", "pos", "zh", "lvl"):
                if k not in v or v[k] in (None, ""):
                    bad_entries += 1
                    break
        if bad_entries:
            errors.append(f"vocab-dict.json: {bad_entries} entries missing required keys l/p/pos/zh/lvl")
        required_words = [
            "personhood", "accountable", "delaware", "license", "commercial", "highway",
            "crash", "crashes", "infrastructure", "subcontractor", "chain", "stake",
            "religious", "clergy", "deregulation", "liability", "reckless", "permits",
            "truckers", "haulers",
        ]
        missing_words = [w for w in required_words if w not in vocab_data]
        if missing_words:
            errors.append(f"vocab-dict.json: missing enriched EP08/EP09 key words {missing_words}")
        stats["vocab_entries"] = len(vocab_data)

    return stats


def check_all(verbose: bool = True) -> list[str]:
    """Strict --check: validate curated + generated packs + on-disk outputs + v2 gates."""
    errors: list[str] = []
    raw_eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    all_slugs = {f"ep{i:02d}" for i in range(1, 10)}
    raw_by_slug = {e["slug"]: e for e in raw_eps}
    curated = load_curated()
    curated_eps = curated.get("episodes", {})

    # Hard requirement for the shipped catalog: EP01–EP09 must be handcrafted.
    for ep in raw_eps:
        if ep["number"] <= 9 and ep["slug"] not in curated_eps:
            _err(errors, ep["slug"], "EP01–EP09 must be handcrafted in play-data/curated.json (curated=true)")

    if not MANIFEST_PATH.exists():
        errors.append(f"Missing {MANIFEST_PATH.relative_to(ROOT)}; run build_game_data.py first")
        return errors

    built = build_all(write=False, verbose=False)
    built2 = build_all(write=False, verbose=False)
    manifest = built["manifest"]

    # Gate 1 (v4): compare each slim 64k track with the original audio timeline.
    for ep in manifest["episodes"]:
        slug = ep["slug"]
        game_audio = ROOT / f"audio-game/{slug}.mp3"
        if not game_audio.is_file():
            errors.append(f"{slug}: missing audio-game track audio-game/{slug}.mp3")
            continue
        try:
            if game_audio.stat().st_size <= 100_000:
                errors.append(f"{slug}: audio-game track must exceed 100,000 bytes")
                continue
            duration = audio_duration(game_audio)
            if not (duration > 0 and abs(duration - ep["duration_s"]) <= 0.5):
                errors.append(f"{slug}: audio-game duration {duration:.2f}s, expected {ep['duration_s']:.2f}s ±0.5s")
        except Exception as exc:
            errors.append(f"{slug}: unreadable audio-game track: {exc}")

    disk_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    for key in ("version", "generatedAt", "v2", "episodes"):
        if key not in disk_manifest:
            errors.append(f"manifest missing key {key}")
    disk_v2 = disk_manifest.get("v2")
    if not isinstance(disk_v2, dict) or disk_v2.get("version") != 2 or disk_v2.get("featured") != "ep07":
        errors.append(f"manifest.v2 must be {{'version': 2, 'featured': 'ep07'}} (got {disk_v2!r})")
    if manifest.get("v2") != {"version": 2, "featured": "ep07"}:
        errors.append(f"built manifest.v2 invalid: {manifest.get('v2')!r}")
    disk_by_slug = {m.get("slug"): m for m in disk_manifest.get("episodes", [])}

    numbers = [m["number"] for m in manifest["episodes"]]
    if numbers != sorted(numbers, reverse=True):
        errors.append("manifest episodes must be sorted newest first (number descending)")

    v2_meta: dict[str, dict] = {}
    v3_meta: dict[str, dict] = {}
    dangle_gt0_total = 0
    trailing_dangle_total = 0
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
                      "gameAudio", "notesHtml", "duration_s", "echo_start_s", "phrases", "dataFile",
                      "curated", "counts", "arcadeV2", "arcadeV3"):
                if k not in dm:
                    errors.append(f"{slug}: manifest entry missing {k}")
            if dm.get("counts") != m["counts"]:
                errors.append(f"{slug}: manifest counts mismatch {dm.get('counts')} vs {m['counts']}")
            if dm.get("curated") != m["curated"]:
                errors.append(f"{slug}: manifest curated flag mismatch")
            if m.get("gameAudio") != f"audio-game/{slug}.mp3":
                errors.append(f"{slug}: manifest gameAudio invalid {m.get('gameAudio')!r}")
            if dm.get("gameAudio") != m.get("gameAudio"):
                errors.append(f"{slug}: manifest gameAudio mismatch {dm.get('gameAudio')!r} vs {m.get('gameAudio')!r}")
            if disk_pack.get("gameAudio") != f"audio-game/{slug}.mp3":
                errors.append(f"{slug}: pack gameAudio invalid {disk_pack.get('gameAudio')!r}")

        if m["curated"]:
            if not isinstance(m.get("themeTag"), str) or not m["themeTag"]:
                errors.append(f"{slug}: curated episode missing themeTag")
            if not isinstance(m.get("difficulty"), str) or not m["difficulty"]:
                errors.append(f"{slug}: curated episode missing difficulty")

        pack = built["packs"][slug]
        v2 = pack.get("v2")
        ep_meta = raw_by_slug.get(slug, {})
        notes_path = ROOT / ep_meta.get("notes", "")
        notes = parse_notes(notes_path.read_text(encoding="utf-8")) if ep_meta.get("notes") and notes_path.exists() else {"echo": [], "idioms": []}
        segs = parse_srt(ROOT / ep_meta["srt"]) if ep_meta.get("srt") else []
        v2_catalog = _build_note_catalog(notes, segs, pack)
        v2_errors = validate_v2(v2, slug, m["duration_s"], m.get("echo_start_s"), catalog=v2_catalog)
        v2_errors.extend(validate_note_catalog_variants(v2_catalog, slug))
        errors.extend(v2_errors)

        # Determinism: two independent in-memory builds must yield identical v2 rev.
        v2_2 = built2["packs"][slug].get("v2")
        rev1 = v2.get("rev") if isinstance(v2, dict) else None
        rev2 = v2_2.get("rev") if isinstance(v2_2, dict) else None
        if rev1 != rev2:
            errors.append(f"{slug}: non-deterministic v2 rev ({rev1!r} vs {rev2!r})")
        if v2 != v2_2:
            errors.append(f"{slug}: non-deterministic v2 payload between two builds")

        if isinstance(v2, dict):
            max_disjoint, rounds = _v2_court_disjoint_stats(v2)
            if max_disjoint < 10 or rounds < 5:
                errors.append(
                    f"{slug}: cannot form 5 non-overlapping court rounds of 2 distinct-cue pairs "
                    f"(max disjoint pairs={max_disjoint}, rounds={rounds})"
                )
            stealth_max = _v2_stealth_max_duration(v2)
            if stealth_max > 6.0 + 1e-6:
                errors.append(f"{slug}: stealth clip max duration {stealth_max:.2f}s exceeds 6.0s relaxation cap")
            elif stealth_max > 5.0 + 1e-6:
                print(f"[WARN] {slug}: stealth relaxation used, max duration={stealth_max:.2f}s (<=6.0s)")
            dangle_gt0 = 0
            trailing_dangle = 0
            for _pid, _pair in v2.get("pairs", {}).items():
                if not isinstance(_pair, dict):
                    continue
                for _w in _pair.get("windows", []):
                    if not isinstance(_w, str):
                        continue
                    wt = [mm.group(0).lower() for mm in WORD_TOKEN_RE.finditer(_w)]
                    if not wt:
                        continue
                    dp = (1 if wt[-1] in TRAILING_DANGLE else 0) + (1 if wt[0] in LEADING_DANGLE else 0)
                    if dp > 0:
                        dangle_gt0 += 1
                    if wt[-1] in {"a", "an", "the", "of", "for", "to"}:
                        trailing_dangle += 1
            dangle_gt0_total += dangle_gt0
            trailing_dangle_total += trailing_dangle
            v2_meta[slug] = {
                "max_disjoint": max_disjoint,
                "rounds": rounds,
                "stealth_max": stealth_max,
                "note_refs": len(v2.get("notes", {})) if isinstance(v2.get("notes"), dict) else 0,
                "dangle_gt0": dangle_gt0,
                "trailing_dangle": trailing_dangle,
            }
            if "metta" in json.dumps(v2, ensure_ascii=False).lower():
                errors.append(f"{slug}: v2 payload still contains Whisper typo 'Metta'")

            # Every manifest arcadeV2 field must mirror the built pack.
            if dm:
                av2 = dm.get("arcadeV2")
                if not isinstance(av2, dict):
                    errors.append(f"{slug}: manifest arcadeV2 missing/invalid")
                else:
                    for k in ("ready", "rev", "starter", "switch", "court", "stealth", "noteHits", "reason"):
                        if k not in av2:
                            errors.append(f"{slug}: arcadeV2 missing {k}")
                    if av2.get("rev") != v2.get("rev"):
                        errors.append(f"{slug}: arcadeV2.rev mismatch {av2.get('rev')!r} vs {v2.get('rev')!r}")
                    if av2.get("starter") != v2.get("starter"):
                        errors.append(f"{slug}: arcadeV2.starter mismatch")
                    if av2.get("switch") != len(v2.get("switch", [])):
                        errors.append(f"{slug}: arcadeV2.switch count mismatch")
                    if av2.get("court") != len(v2.get("court", [])):
                        errors.append(f"{slug}: arcadeV2.court count mismatch")
                    if av2.get("stealth") != len(v2.get("stealth", [])):
                        errors.append(f"{slug}: arcadeV2.stealth count mismatch")
                    if av2.get("noteHits") != v2_meta[slug]["note_refs"]:
                        errors.append(f"{slug}: arcadeV2.noteHits mismatch {av2.get('noteHits')!r} "
                                      f"vs {v2_meta[slug]['note_refs']}")
                    if (m["curated"] or m["number"] <= 9) and not av2.get("ready"):
                        errors.append(f"{slug}: arcadeV2.ready must be true (reason={av2.get('reason')!r})")
                    if av2.get("ready") is True and av2.get("reason", "") != "":
                        errors.append(f"{slug}: ready arcadeV2 must have empty reason")
                    if dm.get("arcadeV2") != m.get("arcadeV2"):
                        errors.append(f"{slug}: manifest arcadeV2 mismatch {dm.get('arcadeV2')} vs {m.get('arcadeV2')}")

        # ---- v3 permanent gates + determinism + manifest mirror ----
        v3 = pack.get("v3")
        v3_2 = built2["packs"][slug].get("v3")
        v3_echo_limit = (float(m["echo_start_s"]) if m.get("echo_start_s") is not None
                         else round(m["duration_s"] - 140.0, 2))
        v3_cues = (_v3_clean_cues(parse_srt_numbered(ROOT / ep_meta["srt"]), v3_echo_limit)
                   if ep_meta.get("srt") else [])
        errors.extend(validate_v3(v3, slug, v3_cues, v3_echo_limit, catalog=v2_catalog))
        errors.extend(validate_v3_gates(v3, slug, v3_cues))
        if isinstance(v3, dict):
            canon1 = json.dumps(v3, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            canon2 = json.dumps(v3_2, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            rev3_1 = v3.get("rev")
            rev3_2 = v3_2.get("rev") if isinstance(v3_2, dict) else None
            if rev3_1 != rev3_2:
                errors.append(f"{slug}: non-deterministic v3 rev ({rev3_1!r} vs {rev3_2!r})")
            if canon1 != canon2:
                errors.append(f"{slug}: non-deterministic v3 canonical JSON bytes between two builds")
            if "metta" in json.dumps(v3, ensure_ascii=False).lower():
                errors.append(f"{slug}: v3 payload still contains Whisper typo 'Metta'")
            vm3 = _v3_metrics(v3, v3_cues)
            press_ready = bool(vm3["press"] >= 10)
            bell_ready = bool(vm3["bell"] >= 6 and vm3["bellDisjoint"] >= 6)
            v3_ready = press_ready and bell_ready
            v3_meta[slug] = {
                **vm3,
                "pressReady": press_ready,
                "bellReady": bell_ready,
                "ready": v3_ready,
            }
            if dm:
                av3 = dm.get("arcadeV3")
                if not isinstance(av3, dict):
                    errors.append(f"{slug}: manifest arcadeV3 missing/invalid")
                else:
                    for k in ("ready", "pressReady", "bellReady", "rev", "press",
                              "bell", "bellDisjoint", "topicHard", "reason"):
                        if k not in av3:
                            errors.append(f"{slug}: arcadeV3 missing {k}")
                    if av3.get("rev") != v3.get("rev"):
                        errors.append(f"{slug}: arcadeV3.rev mismatch {av3.get('rev')!r} vs {v3.get('rev')!r}")
                    if av3.get("press") != vm3["press"]:
                        errors.append(f"{slug}: arcadeV3.press mismatch {av3.get('press')!r} vs {vm3['press']}")
                    if av3.get("bell") != vm3["bell"]:
                        errors.append(f"{slug}: arcadeV3.bell mismatch {av3.get('bell')!r} vs {vm3['bell']}")
                    if av3.get("bellDisjoint") != vm3["bellDisjoint"]:
                        errors.append(f"{slug}: arcadeV3.bellDisjoint mismatch {av3.get('bellDisjoint')!r} vs {vm3['bellDisjoint']}")
                    if av3.get("topicHard") != vm3["topicHard"]:
                        errors.append(f"{slug}: arcadeV3.topicHard mismatch {av3.get('topicHard')!r} vs {vm3['topicHard']}")
                    if av3.get("pressReady") != press_ready:
                        errors.append(f"{slug}: arcadeV3.pressReady mismatch")
                    if av3.get("bellReady") != bell_ready:
                        errors.append(f"{slug}: arcadeV3.bellReady mismatch")
                    if av3.get("ready") != v3_ready:
                        errors.append(f"{slug}: arcadeV3.ready mismatch")
                    if v3_ready and av3.get("reason", "") != "":
                        errors.append(f"{slug}: ready arcadeV3 must have empty reason")
                    if not v3_ready and not av3.get("reason"):
                        errors.append(f"{slug}: not-ready arcadeV3 must carry a reason")
                    if (m["curated"] or m["number"] <= 9) and not av3.get("ready"):
                        errors.append(f"{slug}: arcadeV3.ready must be true (reason={av3.get('reason')!r})")
                    if dm.get("arcadeV3") != m.get("arcadeV3"):
                        errors.append(f"{slug}: manifest arcadeV3 mismatch {dm.get('arcadeV3')} vs {m.get('arcadeV3')}")

    if trailing_dangle_total > 0:
        errors.append(
            f"v2 dangling windows: {trailing_dangle_total} windows end in a function word "
            f"(a/an/the/of/for/to); target 0"
        )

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

    # Permanent v4 gates: pet-data, connections-data, debate-data, vocab-dict.
    v4_stats = validate_arcade_v4_data(raw_eps, errors)

    if errors:
        return errors

    if verbose:
        curated_n = sum(1 for m in manifest["episodes"] if m["curated"])
        auto_n = len(manifest["episodes"]) - curated_n
        print(f"[OK] --check passed: {len(manifest['episodes'])} episodes "
              f"({curated_n} curated, {auto_n} auto-fallback).")
        print(f"[gates] hit-strictly-longest={gates['hit_longest']}/{gates['total_rounds']} "
              f"({gates['hit_longest_ratio']:.1%}) | cardZh-中式直译={gates['spoiler_zh']}/{gates['total_rounds']} "
              f"| sniper-context-reuse={gates['ctx_reuse']}/{gates['total_sniper']} "
              f"({gates['ctx_reuse_ratio']:.1%})")
        print(f"[v2] dangling windows across EP01–EP09: dangle_pen>0={dangle_gt0_total}, "
              f"trailing_func_words={trailing_dangle_total} (target 0)")
        v3_total_press = sum(v3_meta.get(m["slug"], {}).get("press", 0) for m in manifest["episodes"])
        v3_total_bell = sum(v3_meta.get(m["slug"], {}).get("bell", 0) for m in manifest["episodes"])
        v3_max_long = max((v3_meta.get(m["slug"], {}).get("longestBias", 0.0) for m in manifest["episodes"]), default=0.0)
        v3_max_short = max((v3_meta.get(m["slug"], {}).get("shortestBias", 0.0) for m in manifest["episodes"]), default=0.0)
        v3_max_starter = max((v3_meta.get(m["slug"], {}).get("starterBias", 0.0) for m in manifest["episodes"]), default=0.0)
        v3_max_sweep = max((v3_meta.get(m["slug"], {}).get("pressSweepMax", 0.0) for m in manifest["episodes"]), default=0.0)
        v3_max_letter = max((v3_meta.get(m["slug"], {}).get("decoyLetterMax", 0.0) for m in manifest["episodes"]), default=0.0)
        v3_max_word = max((v3_meta.get(m["slug"], {}).get("decoyWordMax", 0.0) for m in manifest["episodes"]), default=0.0)
        print(f"[v3] press={v3_total_press} bell={v3_total_bell} "
              f"maxBellLongest={v3_max_long:.1%} maxBellShortest={v3_max_short:.1%} "
              f"maxBellStarter={v3_max_starter:.1%} maxPressSweep={v3_max_sweep:.2%} caseShortcut=0.0% "
              f"maxDecoyLetterShare={v3_max_letter:.1%} maxDecoyWordClipShare={v3_max_word:.1%}")
        for m in manifest["episodes"]:
            slug = m["slug"]
            e = m["echo_start_s"]
            echo_txt = f"{e:.2f}s" if isinstance(e, (int, float)) else "n/a"
            av2 = m["arcadeV2"]
            av3 = m["arcadeV3"]
            vm = v2_meta.get(slug, {})
            vm3 = v3_meta.get(slug, {})
            print(f"  {slug}: curated={m['curated']} | v1={m['counts']['sniper']}/{m['counts']['court']}/{m['counts']['echo']} "
                  f"| dur={m['duration_s']:.2f}s | echo_start={echo_txt} | {m['themeTag']} {m['difficulty']}")
            print(f"        v2 rev={av2['rev']} ready={av2['ready']} switch={av2['switch']} court={av2['court']} "
                  f"stealth={av2['stealth']} noteHits={av2['noteHits']} starter={av2['starter']} "
                  f"| stealthMax={vm.get('stealth_max', 0):.2f}s "
                  f"courtDisjointPairs={vm.get('max_disjoint', 0)} courtRounds={vm.get('rounds', 0)} "
                  f"dangle>0={vm.get('dangle_gt0', 0)} trailingDangle={vm.get('trailing_dangle', 0)}")
            print(f"        v3 rev={av3['rev']} ready={av3['ready']} press={av3['press']} bell={av3['bell']} "
                  f"bellDisjoint={av3['bellDisjoint']} topicHard={av3['topicHard']} "
                  f"| pressReady={av3['pressReady']} bellReady={av3['bellReady']} "
                  f"longest={vm3.get('longestBias', 0):.1%} shortest={vm3.get('shortestBias', 0):.1%} "
                  f"starter={vm3.get('starterBias', 0):.1%} sweepAvg={vm3.get('pressSweepAvg', 0):.2%} "
                  f"sweepMax={vm3.get('pressSweepMax', 0):.2%} caseShortcut={vm3.get('caseShortcut', 0):.1%} "
                  f"maxLetterShare={vm3.get('decoyLetterMax', 0):.1%}({vm3.get('decoyLetterTop', ('', 0))[0]}) "
                  f"maxWordShare={vm3.get('decoyWordMax', 0):.1%}({vm3.get('decoyWordTop', ('', 0))[0]})")
        print(f"[v4] files: pet={v4_stats.get('pet_size', 0)}B connections={v4_stats.get('conn_size', 0)}B "
              f"debate={v4_stats.get('debate_size', 0)}B vocab={v4_stats.get('vocab_size', 0)}B")
        qc = v4_stats.get("quips", Counter())
        print(f"[v4] pet quips={sum(qc.values())} perEp=" +
              ", ".join(f"{ep}:{qc.get(ep, 0)}" for ep in sorted(all_slugs)))
        tc = v4_stats.get("pool_tags", Counter())
        print(f"[v4] connections puzzles={v4_stats.get('puzzle_count', 0)} randomPool={v4_stats.get('pool_count', 0)} "
              f"tags={len(tc)} (" + ", ".join(f"{t}:{c}" for t, c in sorted(tc.items())) + ")")
        db = v4_stats.get("debate_bounds", [])
        if db:
            print(f"[v4] debate scenarios={v4_stats.get('debate_scenarios', 0)} ammoClips={len(db)} "
                  f"minStart={min(x[1] for x in db):.3f}s maxEnd={max(x[2] for x in db):.3f}s "
                  f"bounds=OK")
        else:
            print(f"[v4] debate scenarios={v4_stats.get('debate_scenarios', 0)}")
        print(f"[v4] vocab-dict entries={v4_stats.get('vocab_entries', 0)}")
    return []


def self_test_fallback(verbose: bool = True) -> list[str]:
    """Simulate an uncurated EP10+ in memory using real EP08 material (writes nothing)."""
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
    echo_start = find_echo_start_s(fake, segs)
    v2, v2_stats = build_v2(fake, duration, notes, echo_start, source=pack)
    pack["v2"] = v2
    v2_catalog = _build_note_catalog(notes, segs, pack)
    v2_errors = validate_v2(v2, "ep99", duration, echo_start, catalog=v2_catalog)
    v2_errors.extend(validate_note_catalog_variants(v2_catalog, "ep99"))
    errors.extend(v2_errors)
    v2_b, _stats_b = build_v2(fake, duration, notes, echo_start, source=pack)
    if v2_b.get("rev") != v2.get("rev"):
        errors.append(f"ep99: non-deterministic v2 rev ({v2.get('rev')!r} vs {v2_b.get('rev')!r})")
    # v3 (Press Deck + Closing Bell) on simulated ep99 using ep08 material.
    v3_echo_limit = float(echo_start) if echo_start is not None else round(duration - 140.0, 2)
    v3_cues = _v3_clean_cues(parse_srt_numbered(ROOT / src["srt"]), v3_echo_limit)
    v3, v3_stats = build_v3("ep99", v3_cues, v2_catalog, v3_echo_limit)
    pack["v3"] = v3
    errors.extend(validate_v3(v3, "ep99", v3_cues, v3_echo_limit, catalog=v2_catalog))
    errors.extend(validate_v3_gates(v3, "ep99", v3_cues))
    v3_b, _v3_stats_b = build_v3("ep99", v3_cues, v2_catalog, v3_echo_limit)
    canon_a = json.dumps(v3, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    canon_b = json.dumps(v3_b, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if v3_b.get("rev") != v3.get("rev"):
        errors.append(f"ep99: non-deterministic v3 rev ({v3.get('rev')!r} vs {v3_b.get('rev')!r})")
    if canon_a != canon_b:
        errors.append("ep99: non-deterministic v3 canonical JSON bytes between two builds")
    v3_metrics99 = _v3_metrics(v3, v3_cues)
    press_ready99 = bool(v3_metrics99["press"] >= 10)
    bell_ready99 = bool(v3_metrics99["bell"] >= 6 and v3_metrics99["bellDisjoint"] >= 6)
    if not (press_ready99 and bell_ready99):
        errors.append(f"ep99: v3 not ready (pressReady={press_ready99}, bellReady={bell_ready99})")
    if "metta" in json.dumps(v3, ensure_ascii=False).lower():
        errors.append("ep99: v3 payload contains Whisper typo 'Metta'")
    assert len(pack["sniper"]) == 6 and len(pack["court"]["rounds"]) == 4 and len(pack["echo"]) == 6
    for s in pack["sniper"]:
        assert s["sentence"].count("____") == 1
        assert s["sentence"].replace("____", s["answer"]) == s["fullSentence"]
        assert sum(1 for c in s["choices"] if c["tag"] == "exact") == 1
    for r in pack["court"]["rounds"]:
        assert sum(1 for o in r["options"] if o["verdict"] == "hit") == 1
    for e in pack["echo"]:
        assert " ".join(e["tiles"]).lower() == norm_phrase(e["phrase"])
        if len(e["tiles"]) < 2:
            errors.append(f"ep99: 1-word echo tile for {e['phrase']!r}")
    # No goofy Spoonerisms / `say ` spoiler prefixes in distractors.
    artifacts: list[str] = []
    for s in pack["sniper"]:
        for c in s["choices"]:
            artifacts.append(str(c.get("text", "")))
    for r in pack["court"]["rounds"]:
        for o in r["options"]:
            artifacts.append(str(o.get("phrase", "")))
            artifacts.append(str(o.get("cardZh", "")))
    for e in pack["echo"]:
        artifacts.append(str(e.get("phrase", "")))
        artifacts.extend(str(t) for t in e.get("tiles", []))
    blob = " \n ".join(artifacts).lower()
    if "say " in blob:
        errors.append("ep99: generated distractors still contain 'say ' spoiler")
    if "cata " in blob or "tump druck" in blob:
        errors.append("ep99: generated distractors still contain Spoonerism artifacts")
    if errors:
        return errors
    max_disjoint, rounds = _v2_court_disjoint_stats(v2)
    if max_disjoint < 10 or rounds < 5:
        errors.append(f"ep99: cannot form 5 non-overlapping court rounds (max disjoint pairs={max_disjoint})")
    stealth_max = _v2_stealth_max_duration(v2)
    if stealth_max > 6.0 + 1e-6:
        errors.append(f"ep99: stealth max duration {stealth_max:.2f}s > 6.0s")
    if errors:
        return errors
    if verbose:
        print("[OK] --self-test-fallback passed: simulated uncurated ep99 generated "
              f"6 sniper / 4 court / 6 echo + v2 rev={v2.get('rev')} "
              f"(switch={len(v2.get('switch', []))}, court={len(v2.get('court', []))}, "
              f"stealth={len(v2.get('stealth', []))}, noteHits={v2_stats.get('noteHits')}, "
              f"stealthMax={stealth_max:.2f}s, courtDisjointPairs={max_disjoint}).")
        print(f"[OK] --self-test-fallback v3 ep99: rev={v3.get('rev')} press={v3_metrics99['press']} "
              f"bell={v3_metrics99['bell']} bellDisjoint={v3_metrics99['bellDisjoint']} "
              f"topicHard={v3_metrics99['topicHard']} pressReady={press_ready99} bellReady={bell_ready99} "
              f"longest={v3_metrics99['longestBias']:.1%} shortest={v3_metrics99['shortestBias']:.1%} "
              f"starter={v3_metrics99['starterBias']:.1%} sweepAvg={v3_metrics99['pressSweepAvg']:.2%} "
              f"sweepMax={v3_metrics99['pressSweepMax']:.2%} caseShortcut={v3_metrics99['caseShortcut']:.1%} "
              f"maxLetterShare={v3_metrics99['decoyLetterMax']:.1%} maxWordShare={v3_metrics99['decoyWordMax']:.1%}")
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
