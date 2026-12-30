import html
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

# ==================== НАЛАШТУВАННЯ ====================
KYIV_TZ = ZoneInfo("Europe/Kyiv")

CHANNEL_ID = "UCjAg2-3PgoksLAkYE88S_6g"
HERO_PLAYLIST_ID = "PL5rBbYZrC6VPODYidNXNFYyEP3HfaYklg"

SITE_NAME = "УКРАЇНА СЬОГОДНІ"
SITE_TAGLINE = "Незалежне медіа: головне про фронт, політику та ситуацію в країні"
SITE_URL = "https://ukraine-today.org"
YOUTUBE_URL = f"https://www.youtube.com/channel/{CHANNEL_ID}"

MAX_VIDEO_POSTS = 10      # Скільки відео-карток показувати одразу на головній (решта по кнопці)
MAX_TG_SIDEBAR = 6        # Скільки новин показувати у правій колонці на головній
NEWS_PER_PAGE = 20        # Скільки новин показувати одразу на news.html (решта по кнопці)
MAX_POSTS_PER_CHANNEL = 8
KEEP_DAYS = 365           # Зберігати історію новин і відео 1 рік

SITE_TG_SOURCES = {
    "babel": "Бабель",
    "suspilnenews": "Суспільне Новини",
    "pravda_gerashchenko": "Правда Геращенко",
    "insiderUKR": "Інсайдер UA",
    "ukrpravda_news": "Українська правда",
}

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = "gemini-flash-latest"

# ==================== ПАПКИ ====================
BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"
POSTS_DIR = DIST_DIR / "posts"
CACHE_FILE = BASE_DIR / "ai_cache.json"
HISTORY_FILE = BASE_DIR / "news_history.json"
VIDEOS_HISTORY_FILE = BASE_DIR / "videos_history.json"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

CATEGORIES = {
    "front": "Фронт",
    "politics": "Політика",
    "society": "Ситуація в країні",
}

JUNK_REGEX = re.compile(
    r"(?:#реклама|#промо|#партнерський|\berid\s*:|\bпромокод\b|"
    r"\bпо вопросам рекламы\b|\bпо поводу рекламы\b|\bз питань реклами\b|"
    r"\bрозіграш\b|\bрозыгрыш\b|\bказино\b|\bставки на спорт\b|\bbetking\b|"
    r"\bбесплатный вебинар\b|\bбезкоштовний вебінар\b|"
    r"\bкупить со скидкой\b|\bкупити зі знижкою\b|"
    r"дивіться нас на youtube|підписуйтесь на канал|за цим посиланням|"
    r"у підсумковому випуску|"
    r"подборка\s+(?:наиболее\s+интересных\s+)?(?:наших\s+)?новост|"
    r"материалы?,?\s+которые\s+вы\s+могли\s+пропустить|"
    r"матеріали,?\s+які\s+ви\s+могли\s+пропустити|"
    r"добірка\s+(?:найцікавіших\s+)?(?:наших\s+)?новин|"
    r"підбірка\s+(?:найцікавіших\s+)?(?:наших\s+)?новин|"
    r"\bпідписатися\b|\bнаш\s+бот\b|\bпредложка\b)",
    flags=re.IGNORECASE,
)

OLD_BAD_HISTORY_REGEX = re.compile(
    r"(?:прислать контент|надіслати контент|ua\s+insider\s+ua|"
    r"дивіться нас на youtube|підписуйтесь на канал|за цим посиланням|"
    r"betking|у підсумковому випуску)",
    flags=re.IGNORECASE,
)

TG_TAIL_REGEX = re.compile(
    r"(?:\s*[|•—–\-]\s*|\s+)(?:"
    r"підписатися(?:\s+на\s+[^|\n]+)?|"
    r"подписаться(?:\s+на\s+[^|\n]+)?|"
    r"надіслати\s+(?:новину|контент)(?:\s*\|\s*.*)?|"
    r"прислать\s+(?:новость|контент)(?:\s*\|\s*.*)?|"
    r"(?:ua\s+)?insider\s+ua.*$|"
    r"бабель\s*$|"
    r"суспільне.*$|"
    r"інсайдер.*$|"
    r"українська правда.*$|"
    r"труха\s*[^\s]*\s*україна.*|"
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
    "]+",
    flags=re.UNICODE,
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


def smart_truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-—–")
    return (cut or text[:limit]).rstrip() + "…"


def load_json_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def merge_and_save_history(new_items: list[dict]) -> list[dict]:
    """Об'єднує нові новини зі старими, чистить сміття, прибирає дублікати та старіше KEEP_DAYS."""
    old_items = load_json_list(HISTORY_FILE)
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)

    by_key: dict[str, dict] = {}
    for item in old_items + new_items:
        blob = f"{item.get('title', '')} {item.get('snippet', '')}"
        if OLD_BAD_HISTORY_REGEX.search(blob):
            continue
        key = item.get("url") or f"{item.get('media_name', '')}|{item.get('title', '')}"
        if not key:
            continue
        by_key[key] = item

    kept = []
    for item in by_key.values():
        raw_dt = item.get("sort_key") or item.get("date") or ""
        if raw_dt:
            try:
                dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        kept.append(item)

    kept.sort(key=lambda x: str(x.get("sort_key") or x.get("date") or ""), reverse=True)

    HISTORY_FILE.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return kept


def merge_and_save_videos_history(new_videos: list[dict]) -> list[dict]:
    """Об'єднує нові відео-пости зі старими, прибирає дублікати по id та чистить старше KEEP_DAYS."""
    old_videos = load_json_list(VIDEOS_HISTORY_FILE)
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)

    by_id: dict[str, dict] = {}
    for v in old_videos + new_videos:
        vid = v.get("id")
        if not vid:
            continue
        by_id[vid] = v

    kept = []
    for v in by_id.values():
        raw_dt = v.get("sort_key") or v.get("date_iso") or ""
        if raw_dt:
            try:
                dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        kept.append(v)

    kept.sort(key=lambda x: str(x.get("sort_key") or x.get("date_iso") or ""), reverse=True)

    VIDEOS_HISTORY_FILE.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return kept


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            # Прибираємо старі fallback-записи, де залишилось сміття
            cleaned = {}
            for k, v in data.items():
                if k.startswith("tg2:") and isinstance(v, dict) and not v.get("skip"):
                    blob = f"{v.get('title', '')} {v.get('text', '')}"
                    if OLD_BAD_HISTORY_REGEX.search(blob):
                        continue
                cleaned[k] = v
            return cleaned
        except Exception:
            return {}
    return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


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


def clean_tg_text(raw: str) -> str:
    text = re.sub(r"https?://\S+", "", raw)
    text = EMOJI_REGEX.sub(" ", text)
    lines = []
    for line in text.splitlines():
        s = re.sub(r"\s+", " ", line).strip()
        if not s:
            continue
        low = s.lower()
        if any(
            m in low
            for m in (
                "підписатися", "подписаться", "надіслати новину",
                "прислать новость", "надіслати контент", "прислать контент",
                "insider ua", "наш телеграм", "наш telegram",
                "з питань реклами", "по вопросам рекламы",
                "дивіться нас на youtube", "підписуйтесь на канал",
            )
        ):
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
        "підписуйтесь", "подписывайтесь", "підписуйтеся",
        "наш telegram", "наш телеграм", "tiktok", "instagram",
        "facebook", "twitter", "ставте лайк", "ставьте лайк",
        "натискайте на дзвіночок", "жми колокольчик",
        "по вопросам рекламы", "з питань реклами",
        "підтримати канал", "поддержать канал", "#",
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


def guess_category(title: str, text: str) -> str:
    blob = f"{title} {text}".lower()
    front_kw = (
        "зсу", "всу", "фронт", "ракет", "дрон", "бпла", "армі", "арми",
        "удар", "ппо", "пво", "вдарили", "знищи", "уничтож", "наступ",
        "окупант", "оккупант", "рф", "росі", "росси", "шахед", "авіац",
        "танк", "артил", "обстріл", "обстрел", "військ", "военн", "бій",
        "перемог", "кордон", "границ", "бригад", "тро", "батальон",
        "розстріл", "расстрел", "полонен", "пленн", "подразделен", "підрозділ",
    )
    politics_kw = (
        "трамп", "сша", "сенат", "єс", "нато", "санкц", "президент",
        "дипломат", "переговор", "польщ", "європ", "китай", "путін", "путин",
        "кремл", "парламент", "уряд", "міністр", "зеленськ", "конгрес", "буданов",
    )
    if any(k in blob for k in front_kw):
        return "front"
    if any(k in blob for k in politics_kw):
        return "politics"
    return "society"


def generate_post_with_gemini(
    title: str, description: str, mode: str = "video", media_name: str = ""
) -> dict | None:
    if not GEMINI_API_KEY or not description:
        return None
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    if mode == "tg":
        src_hint = (
            f'Органічно згадай джерело один раз у тексті без посилань і @, '
            f'наприклад: "Як повідомляє {media_name}, ..." або "За даними {media_name}, ...".\n'
            if media_name
            else ""
        )
        prompt = (
            "Ти редактор українського новинного сайту. Повністю перепиши коротку новину "
            "своїми словами грамотною українською мовою як власну замітку медіа.\n"
            "БЕЗ емодзі, БЕЗ @юзернеймів, БЕЗ згадок Telegram, БЕЗ реклами, БЕЗ промо YouTube/подкастів, БЕЗ вигадування фактів.\n"
            f"{src_hint}"
            'Якщо це реклама, PR фонду/компанії, спам, розіграш, анонс відео або заклик підписатися — поверни {"skip": true}.\n'
            "Інакше поверни ВИКЛЮЧНО валідний JSON:\n"
            '{"skip": false, "title": "чіткий заголовок до 95 символів", "text": "2 речення суті українською"}\n\n'
            f"Текст новини:\n{description[:1400]}"
        )
    else:
        prompt = (
            "Ти редактор українського новинного сайту. На основі ТІЛЬКИ поданого заголовка "
            "та опису відео створи акуратний пост українською мовою. "
            "СУВОРО ЗАБОРОНЕНО вигадувати факти, цифри чи локації, яких немає в тексті.\n"
            "Поверни ВИКЛЮЧНО валідний JSON:\n"
            '{"category": "front|politics|society", "title": "чіткий заголовок", '
            '"lead": "1-2 речення анонсу", "paragraphs": ["абзац 1", "абзац 2"]}\n\n'
            f"Заголовок відео: {title}\n"
            f"Опис відео:\n{description[:3000]}"
        )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }

    for attempt in range(2):
        try:
            r = requests.post(url, json=payload, timeout=60)
            if r.status_code in (429, 503):
                print(f"  [!] Gemini зайнятий ({r.status_code}), пауза 5 сек...", flush=True)
                time.sleep(5)
                continue
            r.raise_for_status()
            raw_text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(raw_text)
            if mode == "video" and data.get("category") not in CATEGORIES:
                data["category"] = guess_category(title, description)
            time.sleep(1.2)
            return data
        except Exception as e:
            if attempt == 1:
                print(f"  [!] Gemini API пропущено ({type(e).__name__}).", flush=True)
            else:
                time.sleep(3)
    return None


def fetch_youtube_rss(feed_url: str, limit: int = 15) -> list[dict]:
    items = []
    try:
        r = requests.get(feed_url, headers=HEADERS, timeout=20)
        r.raise_for_status()
    except Exception as e:
        print(f"[!] Помилка YouTube RSS {feed_url}: {e}")
        return items

    feed = feedparser.parse(r.content)
    for entry in feed.entries[:limit]:
        video_id = getattr(entry, "yt_videoid", "") or ""
        if not video_id and "v=" in entry.get("link", ""):
            video_id = entry["link"].split("v=")[-1].split("&")[0]
        if not video_id:
            continue

        title = (entry.get("title") or "").strip()
        raw_desc = (entry.get("summary") or entry.get("description") or "").strip()
        cleaned_desc = clean_description(raw_desc)
        pub_raw = entry.get("published") or ""
        try:
            dt_utc = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            dt_kyiv = dt_utc.astimezone(KYIV_TZ)
            date_label = dt_kyiv.strftime("%d.%m.%Y · %H:%M")
            date_iso = dt_kyiv.strftime("%Y-%m-%d")
            sort_key = dt_utc.astimezone(timezone.utc).isoformat()
        except Exception:
            now_utc = datetime.now(timezone.utc)
            date_label = pub_raw[:16]
            date_iso = now_utc.astimezone(KYIV_TZ).strftime("%Y-%m-%d")
            sort_key = now_utc.isoformat()

        items.append({
            "id": video_id,
            "raw_title": title,
            "raw_desc": cleaned_desc or "Детальніше дивіться у відеовипуску.",
            "thumb": f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "date_label": date_label,
            "date_iso": date_iso,
            "sort_key": sort_key,
        })
    return items


def cluster_tg_news(items: list[dict]) -> list[dict]:
    clusters = []
    for it in items:
        norm = norm_for_fuzzy(it["clean_text"])
        toks = make_tokens(it["clean_text"])
        matched = None

        for cl in clusters:
            if SequenceMatcher(None, norm, cl["norm"]).ratio() >= 0.70:
                matched = cl
                break
            if len(toks) >= 3 and len(cl["tokens"]) >= 3:
                inter = len(toks & cl["tokens"])
                union = len(toks | cl["tokens"])
                if inter >= 3 and (inter / union) >= 0.45:
                    matched = cl
                    break
            if len(norm) <= 120 and len(cl["norm"]) <= 120:
                if SequenceMatcher(None, norm, cl["norm"]).ratio() >= 0.56:
                    matched = cl
                    break

        if matched is not None:
            if len(it["clean_text"]) > len(matched["primary"]["clean_text"]) + 20:
                matched["primary"] = it
                matched["norm"] = norm
                matched["tokens"] = toks
            matched["sources"].add(it["media_name"])
            if it["sort_key"] > matched["sort_key"]:
                matched["sort_key"] = it["sort_key"]
                matched["time_label"] = it["time_label"]
        else:
            clusters.append({
                "primary": it,
                "sources": {it["media_name"]},
                "norm": norm,
                "tokens": toks,
                "sort_key": it["sort_key"],
                "time_label": it["time_label"],
            })

    clusters.sort(key=lambda c: c["sort_key"], reverse=True)
    return clusters


def fetch_tg_news(limit: int = 30, cache: dict | None = None) -> list[dict]:
    raw_items = []
    junk_dropped = 0

    for channel, media_name in SITE_TG_SOURCES.items():
        url = f"https://t.me/s/{channel}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
        except Exception as e:
            print(f"  [!] Помилка завантаження {media_name}: {e}")
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        wraps = soup.select("div.tgme_widget_message_wrap")
        for w in reversed(wraps[-MAX_POSTS_PER_CHANNEL:]):
            date_a = w.select_one("a.tgme_widget_message_date")
            time_el = w.select_one("time[datetime]")
            text_el = w.select_one("div.tgme_widget_message_text")
            if not date_a or not time_el or not text_el:
                continue

            href = date_a.get("href", "").strip()
            for br in text_el.find_all("br"):
                br.replace_with("\n")
            raw_text = text_el.get_text("\n", strip=True)

            if JUNK_REGEX.search(raw_text):
                junk_dropped += 1
                continue

            cleaned = clean_tg_text(raw_text)
            if len(cleaned) < 40:
                continue

            try:
                dt = datetime.fromisoformat(time_el["datetime"].replace("Z", "+00:00"))
                dt_label = dt.astimezone(KYIV_TZ).strftime("%H:%M, %d.%m")
                sort_key = dt.isoformat()
            except Exception:
                dt_label = ""
                sort_key = ""

            raw_items.append({
                "media_name": media_name,
                "url": href,
                "clean_text": cleaned,
                "time_label": dt_label,
                "sort_key": sort_key,
            })

    clusters = cluster_tg_news(raw_items)
    print(
        f"  Новини з {len(SITE_TG_SOURCES)} каналів: зібрано {len(raw_items)} | "
        f"спам зрізано: -{junk_dropped} | унікальних подій: {len(clusters)}",
        flush=True,
    )

    final_news = []
    skipped_no_ai = 0
    for cl in clusters[:limit]:
        p = cl["primary"]
        media_name = p["media_name"]
        cache_key = f"tg2:{p['url']}"
        if cache is not None and cache_key in cache:
            entry = cache[cache_key]
            if entry.get("skip"):
                continue
            title, snippet = entry["title"], entry["text"]
        else:
            ai_res = generate_post_with_gemini("", p["clean_text"], mode="tg", media_name=media_name)
            if not ai_res:
                # НЕ кешуємо fallback — спробуємо ще раз на наступному запуску
                skipped_no_ai += 1
                continue
            if ai_res.get("skip"):
                if cache is not None:
                    cache[cache_key] = {"skip": True}
                continue
            title = strip_emojis(ai_res.get("title", "")).strip()
            snippet = strip_emojis(ai_res.get("text", "")).strip()
            if not title or len(title) < 12:
                skipped_no_ai += 1
                continue
            if cache is not None:
                cache[cache_key] = {"skip": False, "title": title, "text": snippet}

        final_news.append({
            "url": p["url"],
            "sort_key": cl["sort_key"],
            "media_name": media_name,
            "sources_count": len(cl["sources"]),
            "title": title,
            "snippet": snippet,
            "time_label": cl["time_label"],
            "category": guess_category(title, snippet),
        })

    if skipped_no_ai:
        print(f"  [!] Відкладено до наступного запуску (Gemini не відповів): {skipped_no_ai}", flush=True)

    return final_news


def prepare_post(video: dict, cache: dict) -> dict:
    vid = video["id"]
    if vid in cache:
        data = cache[vid]
    else:
        ai_res = generate_post_with_gemini(video["raw_title"], video["raw_desc"], mode="video")
        if ai_res:
            data = {
                "category": ai_res["category"],
                "title": ai_res.get("title", video["raw_title"]).strip(),
                "lead": ai_res.get("lead", "").strip(),
                "paragraphs": [p.strip() for p in ai_res.get("paragraphs", []) if p.strip()],
            }
            cache[vid] = data
        else:
            # Тимчасовий fallback — НЕ зберігаємо в ai_cache.json, щоб наступного разу переробив Gemini
            paras = [p.strip() for p in video["raw_desc"].split("\n\n") if p.strip()]
            lead = smart_truncate(paras[0], 220) if paras else ""
            data = {
                "category": guess_category(video["raw_title"], video["raw_desc"]),
                "title": video["raw_title"],
                "lead": lead,
                "paragraphs": paras if paras else [video["raw_desc"]],
            }

    return {**video, **data, "category_label": CATEGORIES.get(data["category"], "Новини")}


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
body {
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.52;
}
a { color: inherit; text-decoration: none; }
.topbar {
  background: var(--navy);
  color: #fff;
  position: sticky;
  top: 0;
  z-index: 50;
  box-shadow: 0 2px 12px rgba(7, 18, 34, 0.22);
}
.topbar-inner {
  max-width: 1240px;
  margin: 0 auto;
  padding: 10px 20px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 18px;
}
.brand { display: inline-flex; align-items: center; }
.brand img { height: 44px; width: auto; border-radius: 6px; display: block; }
.brand-fallback {
  background: #fff; color: var(--blue); font-weight: 900;
  font-size: 17px; padding: 6px 12px; border-radius: 6px;
}
.nav { display: flex; flex-wrap: wrap; gap: 6px; margin-left: 8px; }
.nav a, .nav button {
  background: transparent; border: none; color: #d8e4f5;
  font-size: 14px; font-weight: 600; padding: 7px 12px;
  border-radius: 8px; cursor: pointer; transition: 0.15s;
}
.nav a:hover, .nav button:hover, .nav button.active, .nav a.active {
  background: rgba(255, 255, 255, 0.12);
  color: var(--yellow);
}
.yt-btn {
  margin-left: auto; background: var(--yellow); color: var(--navy);
  font-weight: 800; font-size: 13px; padding: 8px 14px; border-radius: 999px;
}

.hero-wrap {
  background: linear-gradient(135deg, var(--navy) 0%, var(--navy-2) 100%);
  color: #fff; padding: 34px 20px 42px;
}
.hero {
  max-width: 1240px; margin: 0 auto;
  display: grid; grid-template-columns: 1.05fr 1fr; gap: 32px; align-items: center;
}
.badge-hero {
  display: inline-block; background: var(--yellow); color: var(--navy);
  font-weight: 800; font-size: 12px; text-transform: uppercase;
  letter-spacing: 0.05em; padding: 5px 12px; border-radius: 999px; margin-bottom: 14px;
}
.hero h1 { font-size: clamp(24px, 3vw, 35px); line-height: 1.18; margin-bottom: 14px; }
.hero p { color: #d2dfef; font-size: 16px; margin-bottom: 22px; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.btn-primary {
  background: var(--yellow); color: var(--navy);
  font-weight: 800; padding: 11px 20px; border-radius: 10px; font-size: 14px;
}
.btn-secondary {
  border: 1px solid rgba(255,255,255,0.35); color: #fff;
  font-weight: 600; padding: 10px 18px; border-radius: 10px; font-size: 14px;
}
.hero-media {
  position: relative; border-radius: 16px; overflow: hidden;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
  border: 2px solid rgba(255, 212, 0, 0.45);
  aspect-ratio: 16 / 9; background: #000;
}
.hero-media img { width: 100%; height: 100%; object-fit: cover; display: block; }
.play-circle {
  position: absolute; inset: 0; margin: auto;
  width: 68px; height: 68px; border-radius: 50%;
  background: rgba(11, 31, 58, 0.85); border: 3px solid var(--yellow);
  display: grid; place-items: center; color: var(--yellow); font-size: 26px; padding-left: 4px;
}

.layout {
  max-width: 1240px; margin: 0 auto; padding: 32px 20px 56px;
  display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 28px; align-items: start;
}
.section-head {
  display: flex; flex-wrap: wrap; justify-content: space-between;
  align-items: center; gap: 12px; margin-bottom: 18px;
}
.section-head h2 { font-size: 22px; color: var(--navy); }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }
.card {
  background: var(--card); border: 1px solid var(--border);
  border-radius: 14px; overflow: hidden; display: flex; flex-direction: column;
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}
.card:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(11, 31, 58, 0.08); }
.card-thumb { aspect-ratio: 16 / 9; background: #0d1b2a; overflow: hidden; }
.card-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.card-body { padding: 15px; display: flex; flex-direction: column; gap: 9px; flex: 1; }
.pill {
  align-self: flex-start; font-size: 11px; font-weight: 800;
  text-transform: uppercase; letter-spacing: 0.04em;
  padding: 4px 10px; border-radius: 999px; background: #e6f0fb; color: var(--blue);
}
.pill.front { background: #fff4c2; color: #7a5900; }
.pill.politics { background: #e3efff; color: #0a4fa3; }
.pill.society { background: #e8f5ee; color: #166534; }
.card h3 { font-size: 16.5px; line-height: 1.32; color: var(--navy); }
.card p {
  font-size: 13.5px; color: var(--muted);
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.card-meta { margin-top: auto; font-size: 12px; color: #7c8ca1; padding-top: 8px; border-top: 1px solid #eef2f7; }

.sidebar {
  background: #fff; border: 1px solid var(--border);
  border-radius: 14px; padding: 18px; position: sticky; top: 76px;
}
.sidebar-head {
  display: flex; align-items: center; gap: 8px;
  padding-bottom: 12px; margin-bottom: 12px; border-bottom: 2px solid var(--yellow);
}
.sidebar-head h2 {
  font-size: 15px; font-weight: 900; text-transform: uppercase;
  letter-spacing: 0.04em; color: var(--navy);
}
.live-dot { width: 9px; height: 9px; border-radius: 50%; background: #e11d48; flex-shrink: 0; }
.news-item { padding: 11px 0; border-bottom: 1px solid #eef2f7; }
.news-item:last-of-type { border-bottom: none; }
.news-time { font-size: 11.5px; font-weight: 700; color: var(--blue); margin-bottom: 3px; }
.news-title { font-size: 13.5px; font-weight: 700; line-height: 1.36; color: var(--navy); }
.news-src { font-size: 11px; color: #8c9aad; margin-top: 4px; }
.more-news {
  display: block; margin-top: 12px; text-align: center;
  background: #f0f5fc; color: var(--blue); font-weight: 800;
  font-size: 13px; padding: 9px 12px; border-radius: 10px;
}
.more-news:hover { background: #e2edf9; }

.news-page-wrap { max-width: 900px; margin: 0 auto; padding: 28px 20px 64px; }
.search-bar {
  width: 100%; padding: 11px 14px; margin-bottom: 18px;
  border: 1px solid var(--border); border-radius: 10px;
  font-size: 15px; background: #fff; color: var(--text);
}
.search-bar:focus { outline: 2px solid var(--blue); border-color: transparent; }
.load-more-btn {
  display: block; width: 100%; margin-top: 18px; padding: 13px;
  background: #fff; color: var(--blue); border: 1px solid var(--blue);
  border-radius: 10px; font-size: 14px; font-weight: 800; cursor: pointer;
}
.load-more-btn:hover { background: #e6f0fb; }
.news-card {
  background: #fff; border: 1px solid var(--border); border-radius: 14px;
  padding: 20px 22px; margin-bottom: 14px;
}
.news-card-meta {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
  margin-bottom: 8px; font-size: 12px; color: #6b7c93;
}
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
        <button class="active" data-filter="all">Головне</button>
        <button data-filter="front">Фронт</button>
        <button data-filter="politics">Політика</button>
        <button data-filter="society">Ситуація в країні</button>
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
    paragraphs_html = "".join(f"<p>{html.escape(p)}</p>" for p in post["paragraphs"])
    desc_meta = html.escape(post["lead"][:160], quote=True)
    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(post['title'])} — {html.escape(SITE_NAME)}</title>
  <meta name="description" content="{desc_meta}">
  <meta property="og:title" content="{html.escape(post['title'], quote=True)}">
  <meta property="og:description" content="{desc_meta}">
  <meta property="og:image" content="{html.escape(post['thumb'], quote=True)}">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="post")}
  <main class="article-wrap">
    <a class="back-link" href="../index.html">← До всіх новин</a>
    <article class="article-card">
      <span class="pill {post['category']}">{html.escape(post['category_label'])}</span>
      <h1>{html.escape(post['title'])}</h1>
      <div class="card-meta" style="border:none;padding:0;margin-bottom:8px;">{html.escape(post['date_label'])}</div>
      <div class="video-frame">
        <iframe src="https://www.youtube.com/embed/{html.escape(post['id'])}"
                title="{html.escape(post['title'], quote=True)}"
                allowfullscreen loading="lazy"></iframe>
      </div>
      <div class="article-text">{paragraphs_html}</div>
      <div style="margin-top:24px;">
        <a class="btn-primary" href="{html.escape(post['url'])}" target="_blank" rel="noopener">Дивитись на YouTube ↗</a>
      </div>
    </article>
  </main>
  {render_footer()}
</body>
</html>"""


def render_news_page(tg_news: list[dict], logo_file: str | None) -> str:
    items_html = []
    for n in tg_news[:NEWS_PER_PAGE]:
        cat = n["category"]
        cat_label = CATEGORIES.get(cat, "Новини")
        snippet_html = f"<p>{html.escape(n['snippet'])}</p>" if n["snippet"] else ""
        items_html.append(f"""
        <article class="news-card">
          <div class="news-card-meta">
            <span class="pill {cat}">{html.escape(cat_label)}</span>
            <strong>{html.escape(n['time_label'])}</strong>
          </div>
          <h3>{html.escape(n['title'])}</h3>
          {snippet_html}
          <div class="news-card-src">За інформацією: {html.escape(n['media_name'])}</div>
        </article>
        """)

    body = "".join(items_html) or '<p style="color:#6b7c93;">Поки немає свіжих новин.</p>'
    show_btn = len(tg_news) > NEWS_PER_PAGE
    btn_html = (
        f'<button id="loadMoreBtn" class="load-more-btn">Показати ще {NEWS_PER_PAGE} новин (усього в архіві: {len(tg_news)})</button>'
        if show_btn
        else ""
    )

    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Актуальні новини — {html.escape(SITE_NAME)}</title>
  <meta name="description" content="Стрічка найсвіжіших новин без повторів і реклами — {html.escape(SITE_NAME)}">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="news")}
  <main class="news-page-wrap">
    <div class="section-head">
      <div style="display:flex;align-items:center;gap:10px;">
        <span class="live-dot"></span>
        <h2>Актуальні новини</h2>
      </div>
      <span style="font-size:13px;color:#6b7c93;">Оновлено: {datetime.now(KYIV_TZ).strftime("%d.%m.%Y %H:%M")} · В архіві: {len(tg_news)}</span>
    </div>
    <input type="search" id="newsSearch" class="search-bar" placeholder="Пошук по архіву новин (слово, дата, джерело)...">
    <div id="newsList">{body}</div>
    {btn_html}
  </main>
  {render_footer()}
  <script>
    const CAT_LABELS = {json.dumps(CATEGORIES, ensure_ascii=False)};
    const PAGE_SIZE = {NEWS_PER_PAGE};
    let allData = null;
    let shownCount = PAGE_SIZE;

    const listEl = document.getElementById('newsList');
    const btnEl = document.getElementById('loadMoreBtn');
    const searchEl = document.getElementById('newsSearch');

    function esc(s) {{
      return String(s || '').replace(/[&<>"']/g, c => ({{
        '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
      }}[c]));
    }}

    function cardHTML(n) {{
      const cat = esc(n.category || 'society');
      const catLabel = esc(CAT_LABELS[n.category] || 'Новини');
      const snippet = n.snippet ? `<p>${{esc(n.snippet)}}</p>` : '';
      return `<article class="news-card">
        <div class="news-card-meta">
          <span class="pill ${{cat}}">${{catLabel}}</span>
          <strong>${{esc(n.time_label)}}</strong>
        </div>
        <h3>${{esc(n.title)}}</h3>
        ${{snippet}}
        <div class="news-card-src">За інформацією: ${{esc(n.media_name)}}</div>
      </article>`;
    }}

    async function ensureData() {{
      if (allData !== null) return allData;
      try {{
        const res = await fetch('news_data.json');
        allData = await res.json();
      }} catch (e) {{
        allData = [];
      }}
      return allData;
    }}

    if (btnEl) {{
      btnEl.addEventListener('click', async () => {{
        const data = await ensureData();
        const nextSlice = data.slice(shownCount, shownCount + PAGE_SIZE);
        listEl.insertAdjacentHTML('beforeend', nextSlice.map(cardHTML).join(''));
        shownCount += nextSlice.length;
        const left = data.length - shownCount;
        if (left <= 0) {{
          btnEl.style.display = 'none';
        }} else {{
          btnEl.textContent = `Показати ще ${{Math.min(PAGE_SIZE, left)}} новин (лишилось: ${{left}})`;
        }}
      }});
    }}

    if (searchEl) {{
      let timer;
      searchEl.addEventListener('input', () => {{
        clearTimeout(timer);
        timer = setTimeout(async () => {{
          const q = searchEl.value.trim().toLowerCase();
          const data = await ensureData();
          if (!q) {{
            shownCount = PAGE_SIZE;
            listEl.innerHTML = data.slice(0, PAGE_SIZE).map(cardHTML).join('');
            if (btnEl) {{
              btnEl.style.display = data.length > PAGE_SIZE ? 'block' : 'none';
              btnEl.textContent = `Показати ще ${{PAGE_SIZE}} новин (усього в архіві: ${{data.length}})`;
            }}
            return;
          }}
          const matches = data.filter(n =>
            (n.title || '').toLowerCase().includes(q) ||
            (n.snippet || '').toLowerCase().includes(q) ||
            (n.media_name || '').toLowerCase().includes(q) ||
            (n.time_label || '').toLowerCase().includes(q)
          );
          listEl.innerHTML = matches.length
            ? matches.slice(0, 60).map(cardHTML).join('')
            : '<p style="color:#6b7c93;">Нічого не знайдено.</p>';
          if (btnEl) btnEl.style.display = 'none';
        }}, 180);
      }});
    }}
  </script>
</body>
</html>"""


def render_about_page(logo_file: str | None) -> str:
    return f"""<!doctype html>
<html lang="uk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Про проєкт — {html.escape(SITE_NAME)}</title>
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="about")}
  <main class="article-wrap">
    <a class="back-link" href="index.html">← На головну</a>
    <section class="article-card">
      <h1>Про проєкт «{html.escape(SITE_NAME)}»</h1>
      <div class="article-text" style="margin-top:16px;">
        <p>«{html.escape(SITE_NAME)}» — це сучасне незалежне онлайн-медіа, яке щодня тримає читачів у курсі найважливіших подій в Україні та світі.</p>
        <p>Ми працюємо просто, чесно та по суті: оперативні новини, аналітика фронту, ключові політичні рішення та головні суспільні теми — усе, що справді має значення сьогодні.</p>
        <p>Наша місія — давати якісну, зрозумілу та перевірену інформацію без зайвого шуму.</p>
      </div>
    </section>
  </main>
  {render_footer()}
</body>
</html>"""


def render_index(hero: dict | None, posts: list[dict], tg_news: list[dict], logo_file: str | None) -> str:
    hero_html = ""
    if hero:
        hero_html = f"""
        <section class="hero-wrap">
          <div class="hero">
            <div>
              <span class="badge-hero">Головний випуск</span>
              <h1>{html.escape(hero['title'])}</h1>
              <p>{html.escape(hero['lead'])}</p>
              <div class="hero-actions">
                <a class="btn-primary" href="posts/{hero['id']}.html">Читати та дивитись →</a>
                <a class="btn-secondary" href="{html.escape(hero['url'])}" target="_blank" rel="noopener">На YouTube</a>
              </div>
              <div style="margin-top:14px;font-size:13px;color:#9fb6d4;">{html.escape(hero['date_label'])}</div>
            </div>
            <a class="hero-media" href="posts/{hero['id']}.html">
              <img src="{html.escape(hero['thumb'])}" alt="{html.escape(hero['title'], quote=True)}"
                   onerror="this.onerror=null; this.src='https://i.ytimg.com/vi/{hero['id']}/hqdefault.jpg';"
                   onload="if(this.naturalWidth===120){{this.onload=null; this.src='https://i.ytimg.com/vi/{hero['id']}/hqdefault.jpg';}}">
              <span class="play-circle">▶</span>
            </a>
          </div>
        </section>
        """

    initial_posts = posts[:MAX_VIDEO_POSTS]
    cards_html = [
        f"""
        <a class="card" data-category="{p['category']}" href="posts/{p['id']}.html">
          <div class="card-thumb">
            <img src="{html.escape(p['thumb'])}" alt="{html.escape(p['title'], quote=True)}" loading="lazy"
                 onerror="this.onerror=null; this.src='https://i.ytimg.com/vi/{p['id']}/hqdefault.jpg';"
                 onload="if(this.naturalWidth===120){{this.onload=null; this.src='https://i.ytimg.com/vi/{p['id']}/hqdefault.jpg';}}">
          </div>
          <div class="card-body">
            <span class="pill {p['category']}">{html.escape(p['category_label'])}</span>
            <h3>{html.escape(p['title'])}</h3>
            <p>{html.escape(p['lead'])}</p>
            <div class="card-meta">{html.escape(p['date_label'])}</div>
          </div>
        </a>
        """
        for p in initial_posts
    ]

    show_more_videos = len(posts) > MAX_VIDEO_POSTS
    more_videos_btn = (
        f'<button id="loadMoreVideosBtn" class="load-more-btn">Показати ще {min(MAX_VIDEO_POSTS, len(posts) - MAX_VIDEO_POSTS)} відео (усього в архіві: {len(posts)})</button>'
        if show_more_videos
        else ""
    )

    sidebar_items = tg_news[:MAX_TG_SIDEBAR]
    if sidebar_items:
        tg_items_html = "".join(
            f"""
            <div class="news-item">
              <div class="news-time">{html.escape(n['time_label'])}</div>
              <div class="news-title">{html.escape(n['title'])}</div>
              <div class="news-src">Джерело: {html.escape(n['media_name'])}</div>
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
  <title>{html.escape(SITE_NAME)} — Фронт, політика, ситуація в країні</title>
  <meta name="description" content="{html.escape(SITE_TAGLINE, quote=True)}">
  <style>{CSS}</style>
</head>
<body>
  {render_header(logo_file, active_page="home")}
  {hero_html}
  <main class="layout">
    <section>
      <div class="section-head">
        <h2 id="feedTitle">Останні новини</h2>
        <span style="font-size:13px;color:#6b7c93;">Оновлено: {datetime.now(KYIV_TZ).strftime("%d.%m.%Y %H:%M")}</span>
      </div>
      <div class="grid" id="postsGrid">
        {"".join(cards_html)}
      </div>
      {more_videos_btn}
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
  <script>
    const buttons = document.querySelectorAll('#catNav button[data-filter]');
    const gridEl = document.getElementById('postsGrid');
    const titleEl = document.getElementById('feedTitle');
    const moreBtn = document.getElementById('loadMoreVideosBtn');
    const labels = {{ all: 'Останні новини', front: 'Фронт', politics: 'Політика', society: 'Ситуація в країні' }};
    const PAGE_SIZE = {MAX_VIDEO_POSTS};
    let currentCat = 'all';
    let shownCount = PAGE_SIZE;
    let allVideos = null;

    function esc(s) {{
      return String(s || '').replace(/[&<>"']/g, c => ({{
        '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
      }}[c]));
    }}

    function videoCardHTML(p) {{
      const id = esc(p.id);
      const cat = esc(p.category || 'society');
      const catLabel = esc(p.category_label || 'Новини');
      const thumb = esc(p.thumb || `https://i.ytimg.com/vi/${{id}}/maxresdefault.jpg`);
      return `<a class="card" data-category="${{cat}}" href="posts/${{id}}.html">
        <div class="card-thumb">
          <img src="${{thumb}}" alt="${{esc(p.title)}}" loading="lazy"
               onerror="this.onerror=null; this.src='https://i.ytimg.com/vi/${{id}}/hqdefault.jpg';"
               onload="if(this.naturalWidth===120){{this.onload=null; this.src='https://i.ytimg.com/vi/${{id}}/hqdefault.jpg';}}">
        </div>
        <div class="card-body">
          <span class="pill ${{cat}}">${{catLabel}}</span>
          <h3>${{esc(p.title)}}</h3>
          <p>${{esc(p.lead)}}</p>
          <div class="card-meta">${{esc(p.date_label)}}</div>
        </div>
      </a>`;
    }}

    async function ensureVideos() {{
      if (allVideos !== null) return allVideos;
      try {{
        const res = await fetch('videos_data.json');
        allVideos = await res.json();
      }} catch (e) {{
        allVideos = [];
      }}
      return allVideos;
    }}

    function updateMoreBtn(total) {{
      if (!moreBtn) return;
      const left = total - shownCount;
      if (left <= 0) {{
        moreBtn.style.display = 'none';
      }} else {{
        moreBtn.style.display = 'block';
        moreBtn.textContent = `Показати ще ${{Math.min(PAGE_SIZE, left)}} відео (лишилось: ${{left}})`;
      }}
    }}

    async function applyFilter(cat) {{
      currentCat = cat;
      buttons.forEach(b => b.classList.toggle('active', b.dataset.filter === cat));
      titleEl.textContent = labels[cat] || 'Останні новини';

      if (allVideos !== null) {{
        const filtered = cat === 'all' ? allVideos : allVideos.filter(p => p.category === cat);
        shownCount = PAGE_SIZE;
        gridEl.innerHTML = filtered.slice(0, shownCount).map(videoCardHTML).join('');
        updateMoreBtn(filtered.length);
        return;
      }}

      const cards = gridEl.querySelectorAll('.card');
      cards.forEach(c => {{
        c.style.display = (cat === 'all' || c.dataset.category === cat) ? 'flex' : 'none';
      }});
      if (moreBtn) moreBtn.style.display = (cat === 'all') ? 'block' : 'none';
    }}

    if (moreBtn) {{
      moreBtn.addEventListener('click', async () => {{
        const data = await ensureVideos();
        const filtered = currentCat === 'all' ? data : data.filter(p => p.category === currentCat);
        const nextSlice = filtered.slice(shownCount, shownCount + PAGE_SIZE);
        gridEl.insertAdjacentHTML('beforeend', nextSlice.map(videoCardHTML).join(''));
        shownCount += nextSlice.length;
        updateMoreBtn(filtered.length);
      }});
    }}

    buttons.forEach(btn => btn.addEventListener('click', async () => {{
      const cat = btn.dataset.filter;
      history.replaceState(null, '', cat === 'all' ? ' ' : '#' + cat);
      if (cat !== 'all' && allVideos === null && moreBtn) {{
        await ensureVideos();
      }}
      applyFilter(cat);
    }}));

    const hashCat = location.hash.replace('#', '');
    if (labels[hashCat]) applyFilter(hashCat);
  </script>
</body>
</html>"""


def write_seo_files(posts: list[dict]) -> None:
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
    for p in posts:
        add_url(f"{SITE_URL}/posts/{p['id']}.html", p.get("date_iso", today))

    ET.ElementTree(urlset).write(DIST_DIR / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (DIST_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8"
    )


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    cache = load_cache()

    logo_file = find_and_copy_logo()
    if logo_file:
        print(f"[✓] Логотип підключено: {logo_file}")
    else:
        print("[!] logo.jpg / logo.png не знайдено в папці — поки текстова назва.")

    print("[1/5] Тягну «Головний випуск» із плейлиста...")
    hero_list = fetch_youtube_rss(
        f"https://www.youtube.com/feeds/videos.xml?playlist_id={HERO_PLAYLIST_ID}", limit=3
    )

    print("[2/5] Тягну останні відео з каналу...")
    channel_list = fetch_youtube_rss(
        f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}", limit=MAX_VIDEO_POSTS + 5
    )

    print("[3/5] Тягну та переписую новини з 5 обраних каналів...")
    tg_news = fetch_tg_news(limit=30, cache=cache)
    all_tg_news = merge_and_save_history(tg_news)
    print(f"  [✓] В історії збережено новин (до {KEEP_DAYS} дн.): {len(all_tg_news)}")

    if not hero_list and not channel_list:
        print("[!] Не вдалося отримати відео з YouTube RSS. Перевір інтернет.")
        return

    hero_raw = hero_list[0] if hero_list else channel_list[0]
    hero = prepare_post(hero_raw, cache)

    new_prepared = [hero]
    seen_ids = {hero["id"]}
    for v in channel_list:
        if v["id"] in seen_ids:
            continue
        seen_ids.add(v["id"])
        new_prepared.append(prepare_post(v, cache))

    save_cache(cache)

    all_videos_history = merge_and_save_videos_history(new_prepared)
    print(f"  [✓] В історії збережено відео-постів (до {KEEP_DAYS} дн.): {len(all_videos_history)}")

    feed_posts = [v for v in all_videos_history if v["id"] != hero["id"]]

    print("[4/5] Генерую HTML-сторінки (index, news, about, пости), JSON та sitemap.xml...")
    for p in all_videos_history:
        (POSTS_DIR / f"{p['id']}.html").write_text(render_post_page(p, logo_file), encoding="utf-8")

    videos_index_data = [
        {
            "id": p["id"],
            "title": p.get("title", ""),
            "lead": p.get("lead", ""),
            "category": p.get("category", "society"),
            "category_label": p.get("category_label", "Новини"),
            "thumb": p.get("thumb", f"https://i.ytimg.com/vi/{p['id']}/maxresdefault.jpg"),
            "date_label": p.get("date_label", ""),
        }
        for p in feed_posts
    ]
    (DIST_DIR / "videos_data.json").write_text(
        json.dumps(videos_index_data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    (DIST_DIR / "news_data.json").write_text(
        json.dumps(all_tg_news, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    (DIST_DIR / "news.html").write_text(render_news_page(all_tg_news, logo_file), encoding="utf-8")
    (DIST_DIR / "about.html").write_text(render_about_page(logo_file), encoding="utf-8")
    index_path = DIST_DIR / "index.html"
    index_path.write_text(render_index(hero, feed_posts, all_tg_news, logo_file), encoding="utf-8")
    write_seo_files(all_videos_history)

    print(f"[5/5] Готово! Сайт зібрано: {index_path}")


if __name__ == "__main__":
    main()
