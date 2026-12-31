import html
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

# ==================== ЧАСОВИЙ ПОЯС ТА ШЛЯХИ ====================
try:
    KYIV_TZ = ZoneInfo("Europe/Kyiv")
except Exception:
    KYIV_TZ = timezone(timedelta(hours=2))

BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"
POSTS_DIR = DIST_DIR / "posts"
CACHE_FILE = BASE_DIR / "ai_cache.json"
NEWS_HISTORY_FILE = BASE_DIR / "news_history.json"
VIDEOS_HISTORY_FILE = BASE_DIR / "videos_history.json"

# ==================== НАЛАШТУВАННЯ ====================
CHANNEL_ID = "UCjAg2-3PgoksLAkYE88S_6g"
HERO_PLAYLIST_ID = "PL5rBbYZrC6VPODYidNXNFYyEP3HfaYklg"

SITE_NAME = "УКРАЇНА СЬОГОДНІ"
SITE_TAGLINE = "Незалежне медіа: головне про фронт, політику та ситуацію в країні"
SITE_URL = "https://ukraine-today.org"
YOUTUBE_URL = f"https://www.youtube.com/channel/{CHANNEL_ID}"

KEEP_DAYS = 365
MAX_VIDEOS_HISTORY = 1000
MAX_VIDEO_POSTS = 10       # Скільки відео-карток показувати одразу на головній
MAX_TG_SIDEBAR = 6         # Скільки новин показувати у правій колонці на головній
MAX_TG_PAGE = 20           # Скільки новин показувати одразу на news.html
MAX_POSTS_PER_CHANNEL = 8
GEMINI_TIMEOUT = 30        # Таймаут запиту до Gemini, сек

# Перевірені TG-канали для сайту (нік_без_@: "Людська назва медіа")
SITE_TG_SOURCES = {
    "babel": "Бабель",
    "suspilnenews": "Суспільне Новини",
    "pravda_gerashchenko": "Правда Геращенко",
    "insiderUKR": "Інсайдер UA",
    "ukrpravda_news": "Українська правда",
}

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = "gemini-flash-latest"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

CATEGORIES = {
    "front": "Фронт",
    "politics": "Політика",
    "society": "Ситуація в країні",
}

JUNK_REGEX = re.compile(
    r"(?:#реклама|#промо|#партнерський|\berid\s*:|\bпромокод\b|"
    r"\bпо вопросам рекламы\b|\bпо поводу рекламы\b|\bз питань реклами\b|"
    r"\bрозіграш\b|\bрозыгрыш\b|\bказино\b|\bставки на спорт\b|"
    r"\bбесплатный вебинар\b|\bбезкоштовний вебінар\b|"
    r"\bкупить со скидкой\b|\bкупити зі знижкою\b|"
    r"подборка\s+(?:наиболее\s+интересных\s+)?(?:наших\s+)?новост|"
    r"материалы?,?\s+которые\s+вы\s+могли\s+пропустить|"
    r"матеріали,?\s+які\s+ви\s+могли\s+пропустити|"
    r"добірка\s+(?:найцікавіших\s+)?(?:наших\s+)?новин|"
    r"підбірка\s+(?:найцікавіших\s+)?(?:наших\s+)?новин|"
    r"прислать\s+контент|надіслати\s+контент|"
    r"дивіться\s+нас\s+на\s+youtube|підписуйтесь\s+на\s+канал|"
    r"за\s+цим\s+посиланням|підсумковому\s+випуску|"
    r"\bbetking\b|\bнаш\s+бот\b|\bпредложка\b|\binsider\s*ua\b)",
    flags=re.IGNORECASE,
)

TG_TAIL_REGEX = re.compile(
    r"(?:\s*[|•—–\-]+\s*|\s+)(?:"
    r"підписатися(?:\s+на\s+[^|\n]+)?|"
    r"подписаться(?:\s+на\s+[^|\n]+)?|"
    r"надіслати\s+(?:новину|контент).*|"
    r"прислать\s+(?:новость|контент).*|"
    r"бабель.*|"
    r"суспільне.*|"
    r"інсайдер.*|"
    r"insider\s*ua.*|"
    r"українська\s+правда.*|"
    r"труха.*|"
    r"times\s+of\s+ukraine.*"
    r")$",
    flags=re.IGNORECASE,
)

EMOJI_REGEX = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0000FE0F"
    "\u200d"
    "]+",
    flags=re.UNICODE,
)

RU_ONLY_CHARS = re.compile(r"[ыэёъ]", flags=re.IGNORECASE)
RU_ONLY_WORDS = re.compile(
    r"\b(?:что|это|этого|этот|эти|более|также|только|который|которая|которые|"
    r"после|сообщает|сообщают|заявил|российск\w*|украинск\w*|оккупант\w*|"
    r"подразделен\w*|расстрел\w*|прислать|подписаться)\b",
    flags=re.IGNORECASE,
)

STOPWORDS = {
    "росія", "росії", "росію", "россия", "россии", "российской", "российские",
    "україна", "україни", "україні", "украина", "украины", "украинской", "украинские",
    "сьогодні", "сегодня", "вчора", "вчера", "повідомив", "повідомляє", "повідомляють",
    "сообщает", "сообщают", "заявив", "заявила", "заявил", "пише", "пишут",
    "канал", "источник", "джерело", "відео", "видео", "фото", "кадри", "кадры",
    "області", "области", "районі", "районе", "після", "после", "перед", "через",
    "також", "также", "цього", "этого", "який", "яка", "які", "которая", "который",
    "понад", "более", "може", "может", "можуть", "могут", "було", "было",
    "буде", "будет", "будуть", "будут", "одночасно", "близько", "місце", "месте",
    "голова", "глава", "підписатися", "надіслати", "новину",
}


# ==================== ДОПОМІЖНІ ФУНКЦІЇ ====================
def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def find_and_copy_logo() -> str | None:
    for name in ("logo.png", "logo.jpg", "logo.jpeg", "logo.webp"):
        src = BASE_DIR / name
        if src.exists():
            shutil.copy2(src, DIST_DIR / name)
            return name
    return None


def norm_for_fuzzy(text: str) -> str:
    s = re.sub(r"https?://\S+", "", text.lower())
    s = re.sub(r"[^\wа-яіїєґ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:240]


def make_tokens(text: str) -> set[str]:
    s = re.sub(r"https?://\S+", " ", text.lower())
    words = re.findall(r"[a-zа-яіїєґ0-9-]{4,}", s)
    return {w for w in words if w not in STOPWORDS and not w.isdigit()}


def strip_emojis(text: str) -> str:
    return re.sub(r"\s+", " ", EMOJI_REGEX.sub(" ", text)).strip()


def trim_word_boundary(text: str, max_len: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rstrip()
    last_space = cut.rfind(" ")
    if last_space >= int(max_len * 0.55):
        cut = cut[:last_space]
    cut = cut.rstrip(" ,;:-—–•|")
    return f"{cut}…" if cut else s[:max_len]


def is_junk_text(text: str) -> bool:
    return bool(JUNK_REGEX.search(text or ""))


def is_russian_text(text: str) -> bool:
    if not text:
        return False
    if RU_ONLY_CHARS.search(text):
        return True
    return len(RU_ONLY_WORDS.findall(text)) >= 2


def parse_iso_utc(raw_dt: str) -> datetime | None:
    if not raw_dt:
        return None
    try:
        dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def safe_href(url: str) -> str:
    return html.escape(url, quote=True) if str(url).startswith(("http://", "https://")) else "#"


def yt_maxres(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"


def yt_hq(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def guess_category(title: str, text: str) -> str:
    blob = f"{title} {text}".lower()
    front_keys = (
        "фронт", "зсу", "всу", "дрон", "бпла", "ракет", "шахед", "удар",
        "обстріл", "обстрел", "окупант", "оккупант", "розстріл", "расстрел",
        "бригад", "підрозділ", "подразделен", "захисн", "защищал", "полон",
        "плен", "ппо", "пво", "авіац", "авиац", "наступ", "атак", "бої", "бои",
        "донецьк", "харків", "запоріж", "курськ", "бєлгород", "белгород",
        "крим", "крым", "генштаб", "сбу", "гур", "артил", "снаряд", "танк",
    )
    politics_keys = (
        "президент", "зеленськ", "верховн", "парламент", "депутат", "кабмін",
        "уряд", "міністр", "закон", "трамп", "байден", "сша", "єс", "нато",
        "санкц", "переговор", "саміт", "дипломат", "вибор", "мзс", "мид",
        "оон", "рнбо", "путін", "путин", "орбан", "польщ", "кита", "франц",
        "німеччин", "британ", "конгрес", "сенат", "євросоюз", "єврокоміс",
    )
    if any(k in blob for k in front_keys):
        return "front"
    if any(k in blob for k in politics_keys):
        return "politics"
    return "society"


def extract_tg_text(text_el) -> str:
    for br in text_el.find_all("br"):
        br.replace_with("\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text_el.get_text().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines).strip())


def clean_tg_text(raw: str) -> str:
    text = re.sub(r"https?://\S+", "", raw or "")
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    text = EMOJI_REGEX.sub(" ", text)
    lines = []
    skip_markers = (
        "підписатися", "подписаться", "надіслати новину", "прислать новость",
        "надіслати контент", "прислать контент", "наш телеграм", "наш telegram",
        "з питань реклами", "по вопросам рекламы", "дивіться нас на youtube",
        "підписуйтесь на канал",
    )
    for line in text.splitlines():
        s = re.sub(r"\s+", " ", line).strip()
        if not s:
            continue
        low = s.lower()
        if any(m in low for m in skip_markers):
            if "|" in s:
                s = s.split("|")[0].strip()
                if len(s) < 25:
                    continue
            else:
                continue
        lines.append(s)

    joined = re.sub(r"\s+", " ", " ".join(lines)).strip()
    for _ in range(3):
        cleaned = TG_TAIL_REGEX.sub("", joined).strip(" |•—–-,")
        if cleaned == joined:
            break
        joined = cleaned
    return joined


def clean_description(raw: str) -> str:
    if not raw:
        return ""
    lines = []
    skip_markers = (
        "підписуйтесь", "подписывайтесь", "підписуйтеся", "наш telegram", "наш телеграм",
        "tiktok", "instagram", "facebook", "twitter", "ставте лайк", "ставьте лайк",
        "натискайте на дзвіночок", "жми колокольчик", "по вопросам рекламы",
        "з питань реклами", "підтримати канал", "поддержать канал", "#",
    )
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if any(m in low for m in skip_markers):
            continue
        if s.startswith(("http://", "https://")):
            continue
        lines.append(s)
    return "\n\n".join(lines).strip()


def split_title_and_snippet(text: str) -> tuple[str, str]:
    s = re.sub(r"\s+", " ", text).strip()
    m = re.match(r"^(.{25,130}?[.!?])(?:\s+(.*))?$", s)
    if m:
        title = m.group(1).strip()
        rest = (m.group(2) or "").strip()
        return title, trim_word_boundary(rest, 260) if rest else ""
    return trim_word_boundary(s, 115), ""


# ==================== GEMINI API ====================
def generate_post_with_gemini(title: str, description: str, mode: str = "video") -> dict | None:
    if not GEMINI_API_KEY:
        return None

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
    }

    if mode == "video":
        prompt = (
            "Ти редактор українського новинного сайту «УКРАЇНА СЬОГОДНІ». "
            "На основі заголовка та опису YouTube-відео створи охайний новинний матеріал "
            "ВИКЛЮЧНО українською мовою без вигаданих фактів, без емодзі й без закликів підписуватися.\n"
            "Категорія (одна з): front, politics, society.\n"
            'Поверни строго JSON: {"category": "front", "title": "...", "lead": "...", "paragraphs": ["...", "..."]}\n\n'
            f"Заголовок: {title}\n"
            f"Опис: {description[:2500]}"
        )
    else:
        prompt = (
            "Ти редактор української новинної стрічки «УКРАЇНА СЬОГОДНІ». "
            "Перепиши повідомлення своїми словами у стислу новинну замітку ВИКЛЮЧНО українською мовою "
            "(якщо оригінал російською — точно переклади). "
            "Прибери емодзі, @нікнейми, посилання, підписи каналів і заклики підписуватися. Не вигадуй фактів.\n"
            "Якщо це реклама, PR-акція/фонд, розіграш, анонс YouTube-випуску або прохання надіслати контент — "
            'поверни {"skip": true}.\n'
            "Категорія (одна з): front, politics, society.\n"
            'Поверни строго JSON: {"skip": false, "category": "society", "title": "...", "snippet": "..."}\n\n'
            f"Текст: {description[:1800]}"
        )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    for attempt in range(2):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=GEMINI_TIMEOUT)
            if r.status_code in (429, 503):
                print(f"  [!] Gemini зайнятий ({r.status_code}), пауза 3 сек...", flush=True)
                time.sleep(3)
                continue
            r.raise_for_status()
            candidates = r.json().get("candidates") or []
            if not candidates:
                return None
            raw_text = candidates[0]["content"]["parts"][0]["text"].strip()
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
            data = json.loads(raw_text)
            if not isinstance(data, dict):
                return None
            if data.get("skip") is True:
                return {"skip": True}
            if data.get("category") not in CATEGORIES:
                data["category"] = guess_category(title, description)
            return data
        except Exception as e:
            if attempt == 1:
                print(f"  [!] Gemini API пропущено ({type(e).__name__}).", flush=True)
            else:
                time.sleep(2)
    return None


# ==================== ЗАБІР З YOUTUBE ====================
def extract_video_id(entry) -> str:
    vid = getattr(entry, "yt_videoid", "") or ""
    if vid:
        return str(vid).strip()
    entry_id = str(entry.get("id") or "")
    if "yt:video:" in entry_id:
        return entry_id.split("yt:video:")[-1].strip()
    link = str(entry.get("link") or "")
    qs = parse_qs(urlparse(link).query)
    if qs.get("v"):
        return qs["v"][0].strip()
    return ""


def fetch_youtube_rss(feed_url: str, limit: int = 15) -> list[dict]:
    try:
        r = requests.get(feed_url, headers=HEADERS, timeout=20)
        r.raise_for_status()
    except Exception as e:
        print(f"  [!] Помилка YouTube RSS: {e}", flush=True)
        return []

    feed = feedparser.parse(r.content)
    videos = []
    for entry in feed.entries[:limit]:
        vid = extract_video_id(entry)
        if not vid:
            continue
        raw_title = strip_emojis(entry.get("title") or "").strip()
        raw_desc = clean_description(entry.get("summary") or entry.get("description") or "")
        st = entry.get("published_parsed") or entry.get("updated_parsed")
        if st:
            dt = datetime(*st[:6], tzinfo=timezone.utc)
        else:
            dt = datetime.now(timezone.utc)
        dt_kyiv = dt.astimezone(KYIV_TZ)

        videos.append({
            "id": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "thumb": yt_maxres(vid),
            "raw_title": raw_title,
            "raw_desc": raw_desc,
            "date": dt.isoformat(),
            "date_iso": dt_kyiv.strftime("%Y-%m-%d"),
            "date_label": dt_kyiv.strftime("%d.%m.%Y, %H:%M"),
        })
    return videos


def prepare_post(video: dict, cache: dict) -> dict:
    vid = video["id"]
    if vid in cache and isinstance(cache[vid], dict) and cache[vid].get("title"):
        data = cache[vid]
    else:
        ai_res = generate_post_with_gemini(video["raw_title"], video["raw_desc"], mode="video")
        if ai_res and not ai_res.get("skip") and ai_res.get("title"):
            paras = [strip_emojis(p) for p in ai_res.get("paragraphs", []) if str(p).strip()]
            data = {
                "category": ai_res.get("category") if ai_res.get("category") in CATEGORIES else guess_category(video["raw_title"], video["raw_desc"]),
                "title": strip_emojis(str(ai_res["title"])).strip(),
                "lead": trim_word_boundary(strip_emojis(str(ai_res.get("lead") or "")), 240),
                "paragraphs": paras or [video["raw_desc"] or video["raw_title"]],
            }
            cache[vid] = data
        else:
            # Fallback НЕ зберігається в ai_cache.json, щоб на наступному запуску переписав Gemini
            paras = [p.strip() for p in video["raw_desc"].split("\n\n") if p.strip()]
            lead = trim_word_boundary(paras[0], 220) if paras else ""
            data = {
                "category": guess_category(video["raw_title"], video["raw_desc"]),
                "title": video["raw_title"],
                "lead": lead,
                "paragraphs": paras if paras else [video["raw_desc"] or video["raw_title"]],
            }

    return {
        **video,
        **data,
        "thumb": yt_maxres(vid),
        "category_label": CATEGORIES.get(data["category"], "Новини"),
    }


def merge_and_save_videos_history(fresh_videos: list[dict]) -> list[dict]:
    old_items = load_json(VIDEOS_HISTORY_FILE, [])
    if not isinstance(old_items, list):
        old_items = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)

    by_id: dict[str, dict] = {}
    for item in old_items + fresh_videos:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "").strip()
        if not vid:
            continue
        item_copy = dict(item)
        item_copy["thumb"] = yt_maxres(vid)
        by_id[vid] = item_copy

    kept = []
    for item in by_id.values():
        dt = parse_iso_utc(item.get("date", ""))
        if dt and dt < cutoff:
            continue
        kept.append(item)

    kept.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    kept = kept[:MAX_VIDEOS_HISTORY]
    save_json(VIDEOS_HISTORY_FILE, kept)
    print(f"  [✓] В історії відео збережено (до {MAX_VIDEOS_HISTORY} шт. / {KEEP_DAYS} дн.): {len(kept)}", flush=True)
    return kept


# ==================== ЗАБІР З TELEGRAM ====================
def fetch_tg_news(limit: int, cache: dict) -> list[dict]:
    raw_items = []
    for channel, media_name in SITE_TG_SOURCES.items():
        url = f"https://t.me/s/{channel}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
        except Exception as e:
            print(f"  [!] Помилка TG @{channel}: {e}", flush=True)
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        wraps = soup.select("div.tgme_widget_message_wrap")
        channel_items = []

        for w in reversed(wraps):
            date_a = w.select_one("a.tgme_widget_message_date")
            time_el = w.select_one("time[datetime]")
            text_el = w.select_one("div.tgme_widget_message_text")
            if not date_a or not time_el or not text_el:
                continue

            href = (date_a.get("href") or "").strip()
            if not href.startswith(("http://", "https://")):
                continue

            dt = parse_iso_utc(time_el.get("datetime", ""))
            if not dt:
                continue

            cleaned = clean_tg_text(extract_tg_text(text_el))
            if len(cleaned) < 45 or is_junk_text(cleaned):
                continue

            dt_kyiv = dt.astimezone(KYIV_TZ)
            channel_items.append({
                "url": href,
                "media_name": media_name,
                "cleaned": cleaned,
                "date": dt.isoformat(),
                "time_label": dt_kyiv.strftime("%H:%M, %d.%m"),
                "norm": norm_for_fuzzy(cleaned),
                "tokens": make_tokens(cleaned),
            })
            if len(channel_items) >= MAX_POSTS_PER_CHANNEL:
                break

        raw_items.extend(channel_items)
        time.sleep(0.5)

    # Сортуємо найсвіжіші зверху та відсіюємо дублікати між 5 каналами
    raw_items.sort(key=lambda x: x["date"], reverse=True)
    deduped = []
    for it in raw_items:
        duplicate = False
        for ex in deduped:
            if SequenceMatcher(None, it["norm"], ex["norm"]).ratio() >= 0.78:
                duplicate = True
                break
            if len(it["tokens"]) >= 5 and len(ex["tokens"]) >= 5:
                inter = len(it["tokens"] & ex["tokens"])
                if inter >= 5 and (inter / len(it["tokens"] | ex["tokens"])) >= 0.50:
                    duplicate = True
                    break
        if not duplicate:
            deduped.append(it)

    results = []
    for it in deduped[: limit * 2]:
        ckey = f"tg:{it['url']}"
        cached = cache.get(ckey) or cache.get(it["url"])

        if isinstance(cached, dict):
            if cached.get("skip"):
                continue
            title = str(cached.get("title") or "").strip()
            snippet = str(cached.get("snippet") or "").strip()
            cat = cached.get("category") if cached.get("category") in CATEGORIES else guess_category(title, snippet)
            if not title or is_junk_text(f"{title} {snippet}") or is_russian_text(f"{title} {snippet}"):
                continue
        else:
            ai_res = generate_post_with_gemini("", it["cleaned"], mode="news")
            if ai_res is not None:
                if ai_res.get("skip"):
                    cache[ckey] = {"skip": True}
                    continue
                title = strip_emojis(str(ai_res.get("title") or "")).strip()
                snippet = strip_emojis(str(ai_res.get("snippet") or "")).strip()
                cat = ai_res.get("category") if ai_res.get("category") in CATEGORIES else guess_category(title, snippet)
                if not title or is_junk_text(f"{title} {snippet}"):
                    cache[ckey] = {"skip": True}
                    continue
                cache[ckey] = {"title": title, "snippet": snippet, "category": cat}
            else:
                # Gemini не відповів: RU пропускаємо, UA публікуємо акуратним fallback без кешування
                if is_russian_text(it["cleaned"]):
                    continue
                title, snippet = split_title_and_snippet(it["cleaned"])
                cat = guess_category(title, snippet)

        results.append({
            "url": it["url"],
            "media_name": it["media_name"],
            "category": cat,
            "category_label": CATEGORIES.get(cat, "Новини"),
            "title": trim_word_boundary(title, 180),
            "snippet": trim_word_boundary(snippet, 300) if snippet else "",
            "date": it["date"],
            "time_label": it["time_label"],
        })
        if len(results) >= limit:
            break

    return results


def merge_and_save_news_history(new_items: list[dict]) -> list[dict]:
    old_items = load_json(NEWS_HISTORY_FILE, [])
    if not isinstance(old_items, list):
        old_items = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)

    by_key: dict[str, dict] = {}
    for item in old_items + new_items:
        if not isinstance(item, dict):
            continue
        key = item.get("url") or f"{item.get('media_name', '')}|{item.get('title', '')}"
        if not key:
            continue
        by_key[key] = item

    kept = []
    for item in by_key.values():
        combined = f"{item.get('title', '')} {item.get('snippet', '')}"
        if not item.get("title") or is_junk_text(combined) or is_russian_text(combined):
            continue

        dt = parse_iso_utc(item.get("date") or item.get("published") or "")
        if dt:
            if dt < cutoff:
                continue
            item["date"] = dt.isoformat()
            item["time_label"] = dt.astimezone(KYIV_TZ).strftime("%H:%M, %d.%m")

        cat = item.get("category")
        if cat not in CATEGORIES:
            cat = guess_category(item.get("title", ""), item.get("snippet", ""))
            item["category"] = cat
        item["category_label"] = CATEGORIES.get(cat, "Новини")
        kept.append(item)

    kept.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    save_json(NEWS_HISTORY_FILE, kept)
    print(f"  [✓] В історії збережено новин (до {KEEP_DAYS} дн.): {len(kept)}", flush=True)
    return kept


# ==================== CSS ТА JS ====================
CSS = """
:root {
  --bg: #f3f6fa;
  --navy: #0b1f3a;
  --navy-2: #112d52;
  --blue: #0066c4;
  --yellow: #ffd400;
  --text: #132033;
  --muted: #5a6a80;
  --card: #ffffff;
  --border: #dde5ef;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.52; }
a { color: inherit; text-decoration: none; }
.topbar { background: var(--navy); color: #fff; position: sticky; top: 0; z-index: 50; box-shadow: 0 2px 12px rgba(7, 18, 34, 0.22); }
.topbar-inner { max-width: 1240px; margin: 0 auto; padding: 10px 20px; display: flex; flex-wrap: wrap; align-items: center; gap: 18px; }
.brand { display: inline-flex; align-items: center; }
.brand img { height: 44px; width: auto; border-radius: 6px; display: block; }
.brand-fallback { background: #fff; color: var(--blue); font-weight: 900; font-size: 17px; padding: 6px 12px; border-radius: 6px; }
.nav { display: flex; flex-wrap: wrap; gap: 6px; margin-left: 8px; }
.nav a, .nav button { background: transparent; border: none; color: #d8e4f5; font-size: 14px; font-weight: 600; padding: 7px 12px; border-radius: 8px; cursor: pointer; transition: 0.15s; }
.nav a:hover, .nav button:hover, .nav button.active, .nav a.active { background: rgba(255, 255, 255, 0.12); color: var(--yellow); }
.yt-btn { margin-left: auto; background: var(--yellow); color: var(--navy); font-weight: 800; font-size: 13px; padding: 8px 14px; border-radius: 999px; }

.hero-wrap { background: linear-gradient(135deg, var(--navy) 0%, var(--navy-2) 100%); color: #fff; padding: 34px 20px 42px; }
.hero { max-width: 1240px; margin: 0 auto; display: grid; grid-template-columns: 1.05fr 1fr; gap: 32px; align-items: center; }
.badge-hero { display: inline-block; background: var(--yellow); color: var(--navy); font-weight: 800; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; padding: 5px 12px; border-radius: 999px; margin-bottom: 14px; }
.hero h1 { font-size: clamp(24px, 3vw, 35px); line-height: 1.18; margin-bottom: 14px; }
.hero p { color: #d2dfef; font-size: 16px; margin-bottom: 22px; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.btn-primary { background: var(--yellow); color: var(--navy); font-weight: 800; padding: 11px 20px; border-radius: 10px; font-size: 14px; }
.btn-secondary { border: 1px solid rgba(255,255,255,0.35); color: #fff; font-weight: 600; padding: 10px 18px; border-radius: 10px; font-size: 14px; }
.hero-media { position: relative; border-radius: 16px; overflow: hidden; box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35); border: 2px solid rgba(255, 212, 0, 0.45); aspect-ratio: 16 / 9; background: #000; }
.hero-media img { width: 100%; height: 100%; object-fit: cover; display: block; }
.play-circle { position: absolute; inset: 0; margin: auto; width: 68px; height: 68px; border-radius: 50%; background: rgba(11, 31, 58, 0.85); border: 3px solid var(--yellow); display: grid; place-items: center; color: var(--yellow); font-size: 26px; padding-left: 4px; }

.layout { max-width: 1240px; margin: 0 auto; padding: 32px 20px 56px; display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 28px; align-items: start; }
.section-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 18px; }
.section-head h2 { font-size: 22px; color: var(--navy); }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; overflow: hidden; display: flex; flex-direction: column; transition: transform 0.16s ease, box-shadow 0.16s ease; }
.card:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(11, 31, 58, 0.08); }
.card-thumb { aspect-ratio: 16 / 9; background: #0d1b2a; overflow: hidden; }
.card-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.card-body { padding: 15px; display: flex; flex-direction: column; gap: 9px; flex: 1; }
.pill { align-self: flex-start; font-size: 11px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em; padding: 4px 10px; border-radius: 999px; background: #e6f0fb; color: var(--blue); }
.pill.front { background: #fff4c2; color: #7a5900; }
.pill.politics { background: #e3efff; color: #0a4fa3; }
.pill.society { background: #e8f5ee; color: #166534; }
.card h3 { font-size: 16.5px; line-height: 1.32; color: var(--navy); }
.card p { font-size: 13.5px; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.card-meta { margin-top: auto; font-size: 12px; color: #7c8ca1; padding-top: 8px; border-top: 1px solid #eef2f7; }

.load-more-wrap { text-align: center; margin-top: 22px; }
.load-more-btn { background: var(--navy); color: #fff; border: none; border-radius: 10px; padding: 11px 26px; font-size: 14px; font-weight: 700; cursor: pointer; transition: 0.15s; }
.load-more-btn:hover { background: var(--blue); }
.load-more-btn[hidden] { display: none; }

.sidebar { background: #fff; border: 1px solid var(--border); border-radius: 14px; padding: 18px; position: sticky; top: 76px; }
.sidebar-head { display: flex; align-items: center; gap: 8px; padding-bottom: 12px; margin-bottom: 12px; border-bottom: 2px solid var(--yellow); }
.sidebar-head h2 { font-size: 15px; font-weight: 900; text-transform: uppercase; letter-spacing: 0.04em; color: var(--navy); }
.live-dot { width: 9px; height: 9px; border-radius: 50%; background: #e11d48; flex-shrink: 0; }
.news-item { padding: 11px 0; border-bottom: 1px solid #eef2f7; }
.news-item:last-of-type { border-bottom: none; }
.news-time { font-size: 11.5px; font-weight: 700; color: var(--blue); margin-bottom: 3px; }
.news-title { font-size: 13.5px; font-weight: 700; line-height: 1.36; color: var(--navy); }
.news-src { font-size: 11px; color: #8c9aad; margin-top: 4px; }
.more-news { display: block; margin-top: 12px; text-align: center; background: #f0f5fc; color: var(--blue); font-weight: 800; font-size: 13px; padding: 9px 12px; border-radius: 10px; }
.more-news:hover { background: #e2edf9; }

.news-page-wrap { max-width: 900px; margin: 0 auto; padding: 28px 20px 64px; }
.search-box { width: 100%; padding: 12px 16px; border-radius: 10px; border: 1px solid var(--border); background: #fff; font-size: 15px; margin-bottom: 20px; color: var(--text); outline: none; }
.search-box:focus { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(0, 102, 196, 0.12); }
.news-card { background: #fff; border: 1px solid var(--border); border-radius: 14px; padding: 20px 22px; margin-bottom: 14px; }
.news-card-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 12px; color: #6b7c93; }
.news-card h3 { font-size: 18px; line-height: 1.3; color: var(--navy); margin-bottom: 8px; }
.news-card p { font-size: 15px; line-height: 1.58; color: #2b3c52; }
.news-card-src { margin-top: 10px; font-size: 12px; color: #8c9aad; }

.article-wrap { max-width: 860px; margin: 0 auto; padding: 28px 20px 64px; }
.back-link { display: inline-block; margin-bottom: 18px; color: var(--blue); font-weight: 700; font-size: 14px; }
.article-card { background: #fff; border: 1px solid var(--border); border-radius: 16px; padding: 28px; }
.article-card h1 { font-size: clamp(24px, 3vw, 32px); color: var(--navy); margin: 12px 0 10px; line-height: 1.22; }
.video-frame { margin: 22px 0; aspect-ratio: 16 / 9; border-radius: 12px; overflow: hidden; background: #000; }
.video-frame iframe { width: 100%; height: 100%; border: 0; }
.article-text p { font-size: 17px; line-height: 1.65; margin-bottom: 16px; color: #1f2e42; }

footer { background: var(--navy); color: #b7c8de; padding: 28px 20px; font-size: 13.5px; }
.footer-inner { max-width: 1240px; margin: 0 auto; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 16px; }

@media (max-width: 980px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { position: static; }
  .hero { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .grid { grid-template-columns: 1fr; }
  .yt-btn { margin-left: 0; }
}
"""

INDEX_JS = """
(function() {
  const PAGE_SIZE = 10;
  const grid = document.getElementById('videoGrid');
  const titleEl = document.getElementById('sectionTitle');
  const loadBtn = document.getElementById('loadMoreVideos');
  const buttons = Array.from(document.querySelectorAll('#catNav button[data-filter]'));
  const labels = {
    all: 'Останні новини',
    front: 'Фронт',
    politics: 'Політика',
    society: 'Ситуація в країні'
  };

  let allVideos = null;
  let currentCat = 'all';
  let visibleCount = PAGE_SIZE;

  function esc(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function cardHtml(p) {
    const vid = esc(p.id);
    const thumb = esc(p.thumb || ('https://i.ytimg.com/vi/' + vid + '/maxresdefault.jpg'));
    const hq = 'https://i.ytimg.com/vi/' + vid + '/hqdefault.jpg';
    return (
      '<a class="card" data-category="' + esc(p.category) + '" href="posts/' + vid + '.html">' +
        '<div class="card-thumb">' +
          '<img src="' + thumb + '" alt="' + esc(p.title) + '" loading="lazy" ' +
               'onerror="this.onerror=null;this.src=\'' + hq + '\';" ' +
               'onload="if(this.naturalWidth===120){this.onload=null;this.src=\'' + hq + '\';}">' +
        '</div>' +
        '<div class="card-body">' +
          '<span class="pill ' + esc(p.category) + '">' + esc(p.category_label) + '</span>' +
          '<h3>' + esc(p.title) + '</h3>' +
          '<p>' + esc(p.lead) + '</p>' +
          '<div class="card-meta">' + esc(p.date_label) + '</div>' +
        '</div>' +
      '</a>'
    );
  }

  function render() {
    if (!grid) return;
    buttons.forEach(b => b.classList.toggle('active', b.dataset.filter === currentCat));
    if (titleEl) titleEl.textContent = labels[currentCat] || 'Останні новини';

    if (!allVideos) {
      const domCards = Array.from(grid.querySelectorAll('.card'));
      domCards.forEach(c => {
        c.style.display = (currentCat === 'all' || c.dataset.category === currentCat) ? 'flex' : 'none';
      });
      return;
    }

    const filtered = currentCat === 'all'
      ? allVideos
      : allVideos.filter(v => v.category === currentCat);
    const slice = filtered.slice(0, visibleCount);
    grid.innerHTML = slice.map(cardHtml).join('') || '<p style="color:#6b7c93;">У цій рубриці поки немає матеріалів.</p>';
    if (loadBtn) loadBtn.hidden = filtered.length <= visibleCount;
  }

  buttons.forEach(btn => btn.addEventListener('click', () => {
    currentCat = btn.dataset.filter;
    visibleCount = PAGE_SIZE;
    history.replaceState(null, '', currentCat === 'all' ? window.location.pathname : '#' + currentCat);
    render();
  }));

  if (loadBtn) {
    loadBtn.addEventListener('click', () => {
      visibleCount += PAGE_SIZE;
      render();
    });
  }

  const hashCat = location.hash.replace('#', '');
  if (labels[hashCat]) currentCat = hashCat;

  fetch('videos_data.json')
    .then(r => r.ok ? r.json() : null)
    .then(data => {
      if (Array.isArray(data)) {
        allVideos = data;
        render();
      }
    })
    .catch(() => {
      if (hashCat && labels[hashCat]) render();
    });
})();
"""

NEWS_JS = """
(function() {
  const PAGE_SIZE = 20;
  const listEl = document.getElementById('newsList');
  const searchEl = document.getElementById('newsSearch');
  const loadBtn = document.getElementById('loadMoreNews');

  let allNews = null;
  let visibleCount = PAGE_SIZE;
  let query = '';

  function esc(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function cardHtml(n) {
    const snip = n.snippet ? '<p>' + esc(n.snippet) + '</p>' : '';
    return (
      '<article class="news-card">' +
        '<div class="news-card-meta">' +
          '<span class="pill ' + esc(n.category) + '">' + esc(n.category_label) + '</span>' +
          '<strong>' + esc(n.time_label) + '</strong>' +
        '</div>' +
        '<h3>' + esc(n.title) + '</h3>' +
        snip +
        '<div class="news-card-src">За інформацією: ' + esc(n.media_name) + '</div>' +
      '</article>'
    );
  }

  function render() {
    if (!allNews || !listEl) return;
    const q = query.trim().toLowerCase();
    const filtered = q
      ? allNews.filter(n =>
          (n.title || '').toLowerCase().includes(q) ||
          (n.snippet || '').toLowerCase().includes(q) ||
          (n.media_name || '').toLowerCase().includes(q) ||
          (n.category_label || '').toLowerCase().includes(q)
        )
      : allNews;
    const slice = filtered.slice(0, visibleCount);
    listEl.innerHTML = slice.map(cardHtml).join('') || '<p style="color:#6b7c93;">За вашим запитом нічого не знайдено.</p>';
    if (loadBtn) loadBtn.hidden = filtered.length <= visibleCount;
  }

  if (searchEl) {
    searchEl.addEventListener('input', () => {
      query = searchEl.value;
      visibleCount = PAGE_SIZE;
      render();
    });
  }

  if (loadBtn) {
    loadBtn.addEventListener('click', () => {
      visibleCount += PAGE_SIZE;
      render();
    });
  }

  fetch('news_data.json')
    .then(r => r.ok ? r.json() : null)
    .then(data => {
      if (Array.isArray(data)) {
        allNews = data;
        render();
      }
    })
    .catch(() => {});
})();
"""


# ==================== РЕНДЕР СТОРІНОК ====================
def render_header(logo_file: str | None, active_page: str = "home") -> str:
    prefix = "../" if active_page == "post" else ""
    if logo_file:
        brand_inner = f'<img src="{prefix}{html.escape(logo_file)}" alt="{html.escape(SITE_NAME, quote=True)}">'
    else:
        brand_inner = f'<span class="brand-fallback">{html.escape(SITE_NAME)}</span>'

    news_cls = ' class="active"' if active_page == "news" else ""
    about_cls = ' class="active"' if active_page == "about" else ""

    if active_page == "home":
        nav_html = f"""
        <button class="active" type="button" data-filter="all">Головне</button>
        <button type="button" data-filter="front">Фронт</button>
        <button type="button" data-filter="politics">Політика</button>
        <button type="button" data-filter="society">Ситуація в країні</button>
        <a href="news.html"{news_cls}>Актуальні новини</a>
        <a href="about.html"{about_cls}>Про проєкт</a>
        """
    else:
        nav_html = f"""
        <a href="{prefix}index.html">Головне</a>
        <a href="{prefix}index.html#front">Фронт</a>
        <a href="{prefix}index.html#politics">Політика</a>
        <a href="{prefix}index.html#society">Ситуація в країні</a>
        <a href="{prefix}news.html"{news_cls}>Актуальні новини</a>
        <a href="{prefix}about.html"{about_cls}>Про проєкт</a>
        """

    return f"""
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="{prefix}index.html">{brand_inner}</a>
    <nav class="nav" id="catNav">{nav_html}</nav>
    <a class="yt-btn" href="{html.escape(YOUTUBE_URL)}" target="_blank" rel="noopener">YouTube-канал ↗</a>
  </div>
</header>
"""


def render_footer() -> str:
    year = datetime.now(KYIV_TZ).year
    return f"""
<footer>
  <div class="footer-inner">
    <div><strong>{html.escape(SITE_NAME)}</strong> — {html.escape(SITE_TAGLINE)}</div>
    <div>© {year} · Усі права захищено.</div>
  </div>
</footer>
"""


def render_post_page(post: dict, logo_file: str | None) -> str:
    vid_esc = html.escape(post["id"], quote=True)
    title_esc = html.escape(post["title"])
    desc_meta = html.escape(trim_word_boundary(post["lead"], 160), quote=True)
    paragraphs_html = "".join(f"<p>{html.escape(p)}</p>" for p in post.get("paragraphs", []))
    cat = post.get("category", "society")
    cat_label = CATEGORIES.get(cat, "Новини")
    og_image = html.escape(yt_maxres(post["id"]), quote=True)
    canonical = html.escape(f"{SITE_URL}/posts/{post['id']}.html", quote=True)

    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title_esc} — {html.escape(SITE_NAME)}</title>
  <meta name="description" content="{desc_meta}">
  <meta property="og:title" content="{html.escape(post['title'], quote=True)}">
  <meta property="og:description" content="{desc_meta}">
  <meta property="og:image" content="{og_image}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:type" content="article">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="post")}
  <main class="article-wrap">
    <a class="back-link" href="../index.html">← На головну</a>
    <article class="article-card">
      <span class="pill {html.escape(cat)}">{html.escape(cat_label)}</span>
      <h1>{title_esc}</h1>
      <div style="font-size:13px;color:#6b7c93;">{html.escape(post.get('date_label', ''))}</div>
      <div class="video-frame">
        <iframe src="https://www.youtube.com/embed/{vid_esc}" title="{html.escape(post['title'], quote=True)}" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen loading="lazy"></iframe>
      </div>
      <div class="article-text">{paragraphs_html}</div>
      <div style="margin-top:20px;">
        <a class="btn-primary" href="{safe_href(post.get('url', ''))}" target="_blank" rel="noopener">Дивитись на YouTube ↗</a>
      </div>
    </article>
  </main>
  {render_footer()}
</body>
</html>"""


def render_news_page(all_news: list[dict], logo_file: str | None) -> str:
    initial = all_news[:MAX_TG_PAGE]
    items_html = []
    for n in initial:
        cat = n.get("category", "society")
        cat_label = CATEGORIES.get(cat, "Новини")
        snippet_html = f"<p>{html.escape(n['snippet'])}</p>" if n.get("snippet") else ""
        items_html.append(f"""
        <article class="news-card">
          <div class="news-card-meta">
            <span class="pill {html.escape(cat)}">{html.escape(cat_label)}</span>
            <strong>{html.escape(n.get('time_label', ''))}</strong>
          </div>
          <h3>{html.escape(n.get('title', ''))}</h3>
          {snippet_html}
          <div class="news-card-src">За інформацією: {html.escape(n.get('media_name', ''))}</div>
        </article>
        """)

    body = "".join(items_html) or '<p style="color:#6b7c93;">Поки немає свіжих новин.</p>'
    btn_hidden = "" if len(all_news) > MAX_TG_PAGE else " hidden"

    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Актуальні новини — {html.escape(SITE_NAME)}</title>
  <meta name="description" content="Стрічка актуальних новин України: фронт, політика, суспільство.">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="news")}
  <main class="news-page-wrap">
    <h1 style="font-size:26px;color:var(--navy);margin-bottom:16px;">Актуальні новини</h1>
    <input type="search" id="newsSearch" class="search-box" placeholder="Пошук по новинах...">
    <div id="newsList">{body}</div>
    <div class="load-more-wrap">
      <button type="button" class="load-more-btn" id="loadMoreNews"{btn_hidden}>Показати ще</button>
    </div>
  </main>
  {render_footer()}
  <script>{NEWS_JS}</script>
</body>
</html>"""


def render_about_page(logo_file: str | None) -> str:
    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Про проєкт — {html.escape(SITE_NAME)}</title>
  <meta name="description" content="Про незалежне медіа {html.escape(SITE_NAME, quote=True)}.">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="about")}
  <main class="article-wrap">
    <article class="article-card">
      <h1 style="margin-top:0;">Про проєкт «{html.escape(SITE_NAME)}»</h1>
      <div class="article-text">
        <p><strong>{html.escape(SITE_NAME)}</strong> — незалежне інформаційне медіа, що щодня збирає й пояснює найголовніше про події на фронті, українську та світову політику, а також життя країни.</p>
        <p>Наша мета — давати перевірені факти, зрозумілі підсумки та своєчасні акценти без зайвого інформаційного шуму.</p>
        <p>Слідкуйте за нашими матеріалами на сайті та у <a href="{html.escape(YOUTUBE_URL)}" target="_blank" rel="noopener" style="color:var(--blue);font-weight:700;">YouTube-каналі ↗</a>.</p>
      </div>
    </article>
  </main>
  {render_footer()}
</body>
</html>"""


def render_index(hero: dict | None, feed_posts: list[dict], all_news: list[dict], logo_file: str | None) -> str:
    hero_html = ""
    if hero:
        h_vid = html.escape(hero["id"], quote=True)
        h_hq = html.escape(yt_hq(hero["id"]), quote=True)
        hero_html = f"""
        <section class="hero-wrap">
          <div class="hero">
            <div>
              <span class="badge-hero">Головний випуск</span>
              <h1>{html.escape(hero['title'])}</h1>
              <p>{html.escape(hero.get('lead', ''))}</p>
              <div class="hero-actions">
                <a class="btn-primary" href="posts/{h_vid}.html">Читати та дивитись →</a>
                <a class="btn-secondary" href="{safe_href(hero.get('url', ''))}" target="_blank" rel="noopener">На YouTube</a>
              </div>
              <div style="margin-top:14px;font-size:13px;color:#9fb6d4;">{html.escape(hero.get('date_label', ''))}</div>
            </div>
            <a class="hero-media" href="posts/{h_vid}.html">
              <img src="{html.escape(hero['thumb'], quote=True)}" alt="{html.escape(hero['title'], quote=True)}"
                   onerror="this.onerror=null;this.src='{h_hq}';"
                   onload="if(this.naturalWidth===120){{this.onload=null;this.src='{h_hq}';}}">
              <span class="play-circle">▶</span>
            </a>
          </div>
        </section>
        """

    initial_posts = feed_posts[:MAX_VIDEO_POSTS]
    cards_html = []
    for p in initial_posts:
        p_vid = html.escape(p["id"], quote=True)
        p_hq = html.escape(yt_hq(p["id"]), quote=True)
        cat = p.get("category", "society")
        cat_label = CATEGORIES.get(cat, "Новини")
        cards_html.append(f"""
        <a class="card" data-category="{html.escape(cat)}" href="posts/{p_vid}.html">
          <div class="card-thumb">
            <img src="{html.escape(p['thumb'], quote=True)}" alt="{html.escape(p['title'], quote=True)}" loading="lazy"
                 onerror="this.onerror=null;this.src='{p_hq}';"
                 onload="if(this.naturalWidth===120){{this.onload=null;this.src='{p_hq}';}}">
          </div>
          <div class="card-body">
            <span class="pill {html.escape(cat)}">{html.escape(cat_label)}</span>
            <h3>{html.escape(p['title'])}</h3>
            <p>{html.escape(p.get('lead', ''))}</p>
            <div class="card-meta">{html.escape(p.get('date_label', ''))}</div>
          </div>
        </a>
        """)

    btn_hidden = "" if len(feed_posts) > MAX_VIDEO_POSTS else " hidden"

    sidebar_items = all_news[:MAX_TG_SIDEBAR]
    if sidebar_items:
        tg_items_html = "".join(
            f"""
            <div class="news-item">
              <div class="news-time">{html.escape(n.get('time_label', ''))}</div>
              <div class="news-title">{html.escape(n.get('title', ''))}</div>
              <div class="news-src">Джерело: {html.escape(n.get('media_name', ''))}</div>
            </div>
            """
            for n in sidebar_items
        )
    else:
        tg_items_html = '<div style="font-size:13px;color:#7c8ca1;">Поки немає свіжих повідомлень.</div>'

    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(SITE_NAME)} — {html.escape(SITE_TAGLINE)}</title>
  <meta name="description" content="{html.escape(SITE_TAGLINE, quote=True)}">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="home")}
  {hero_html}
  <main class="layout">
    <section>
      <div class="section-head">
        <h2 id="sectionTitle">Останні новини</h2>
      </div>
      <div class="grid" id="videoGrid">{''.join(cards_html)}</div>
      <div class="load-more-wrap">
        <button type="button" class="load-more-btn" id="loadMoreVideos"{btn_hidden}>Показати ще</button>
      </div>
    </section>
    <aside class="sidebar">
      <div class="sidebar-head">
        <span class="live-dot"></span>
        <h2>Актуальні новини</h2>
      </div>
      {tg_items_html}
      <a class="more-news" href="news.html">Усі актуальні новини →</a>
    </aside>
  </main>
  {render_footer()}
  <script>{INDEX_JS}</script>
</body>
</html>"""


def write_seo_files(all_posts: list[dict]) -> None:
    urlset = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")

    def add_url(loc: str, lastmod: str = "") -> None:
        u = ET.SubElement(urlset, "url")
        ET.SubElement(u, "loc").text = loc
        if lastmod:
            ET.SubElement(u, "lastmod").text = lastmod

    today = datetime.now(KYIV_TZ).strftime("%Y-%m-%d")
    add_url(f"{SITE_URL}/", today)
    add_url(f"{SITE_URL}/news.html", today)
    add_url(f"{SITE_URL}/about.html")
    for p in all_posts:
        add_url(f"{SITE_URL}/posts/{p['id']}.html", p.get("date_iso", today))

    ET.ElementTree(urlset).write(DIST_DIR / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (DIST_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    cache = load_json(CACHE_FILE, {})
    if not isinstance(cache, dict):
        cache = {}

    logo_file = find_and_copy_logo()
    if logo_file:
        print(f"[✓] Логотип підключено: {logo_file}", flush=True)
    else:
        print("[!] logo.jpg / logo.png не знайдено — поки текстова назва.", flush=True)

    print("[1/5] Тягну «Головний випуск» із плейлиста...", flush=True)
    hero_list = fetch_youtube_rss(
        f"https://www.youtube.com/feeds/videos.xml?playlist_id={HERO_PLAYLIST_ID}",
        limit=3,
    )

    print("[2/5] Тягну останні відео з каналу...", flush=True)
    channel_list = fetch_youtube_rss(
        f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}",
        limit=15,
    )

    print("[3/5] Тягну та переписую новини з 5 обраних каналів...", flush=True)
    fresh_tg = fetch_tg_news(limit=MAX_TG_PAGE, cache=cache)
    all_news = merge_and_save_news_history(fresh_tg)

    # Обробка відео та об'єднання з архівом
    fresh_videos_prepared = []
    seen_fresh = set()
    for v in hero_list + channel_list:
        if v["id"] in seen_fresh:
            continue
        seen_fresh.add(v["id"])
        fresh_videos_prepared.append(prepare_post(v, cache))

    all_videos = merge_and_save_videos_history(fresh_videos_prepared)
    save_json(CACHE_FILE, cache)

    if not all_videos:
        print("[!] Немає відео ні в RSS, ні в історії — перевір інтернет або CHANNEL_ID.", flush=True)
        return

    hero_id = hero_list[0]["id"] if hero_list else all_videos[0]["id"]
    hero = next((v for v in all_videos if v["id"] == hero_id), all_videos[0])
    feed_posts = [v for v in all_videos if v["id"] != hero["id"]]

    print("[4/5] Генерую HTML-сторінки, JSON-архіви та sitemap.xml...", flush=True)
    for p in all_videos:
        (POSTS_DIR / f"{p['id']}.html").write_text(render_post_page(p, logo_file), encoding="utf-8")

    # Публічний JSON без raw Telegram-посилань
    public_news = [
        {
            "category": n.get("category", "society"),
            "category_label": n.get("category_label", "Новини"),
            "title": n.get("title", ""),
            "snippet": n.get("snippet", ""),
            "media_name": n.get("media_name", ""),
            "time_label": n.get("time_label", ""),
            "date": n.get("date", ""),
        }
        for n in all_news
    ]
    save_json(DIST_DIR / "news_data.json", public_news)

    public_videos = [
        {
            "id": v["id"],
            "thumb": yt_maxres(v["id"]),
            "category": v.get("category", "society"),
            "category_label": v.get("category_label", "Новини"),
            "title": v.get("title", ""),
            "lead": v.get("lead", ""),
            "date_label": v.get("date_label", ""),
        }
        for v in feed_posts
    ]
    save_json(DIST_DIR / "videos_data.json", public_videos)

    (DIST_DIR / "news.html").write_text(render_news_page(all_news, logo_file), encoding="utf-8")
    (DIST_DIR / "about.html").write_text(render_about_page(logo_file), encoding="utf-8")
    index_path = DIST_DIR / "index.html"
    index_path.write_text(render_index(hero, feed_posts, all_news, logo_file), encoding="utf-8")
    write_seo_files(all_videos)

    print(f"[5/5] Готово! Сайт згенеровано: {index_path}", flush=True)


if __name__ == "__main__":
    main()
