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

MAX_VIDEO_POSTS = 10      # Скільки відео-карток показувати в «Останні новини»
MAX_TG_SIDEBAR = 6        # Скільки новин показувати у правій колонці на головній
NEWS_PER_PAGE = 20        # Скільки новин показувати одразу на news.html (решта по кнопці)
MAX_POSTS_PER_CHANNEL = 8
KEEP_DAYS = 365           # Зберігати історію новин 1 рік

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

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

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
    r"\bпідписатися\b|\bнаш\s+бот\b|\bпредложка\b)",
    flags=re.IGNORECASE,
)

TG_TAIL_REGEX = re.compile(
    r"(?:\s*[|•—–\-]\s*|\s+)(?:"
    r"підписатися(?:\s+на\s+[^|\n]+)?|"
    r"подписаться(?:\s+на\s+[^|\n]+)?|"
    r"надіслати\s+новину(?:\s*\|\s*.*)?|"
    r"прислать\s+новость(?:\s*\|\s*.*)?|"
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
    "буде", "
