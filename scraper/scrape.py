#!/usr/bin/env python3
"""
RadarJobs scraper — remote roles from public ATS APIs, aggregators and RSS feeds.

Sources (all public, no API key):
  ATS          Greenhouse     boards-api.greenhouse.io/v1/boards/<token>/jobs
               Ashby          api.ashbyhq.com/posting-api/job-board/<token>
               Lever          api.lever.co/v0/postings/<company>?mode=json
  Aggregators  remotejobs.org  remotejobs.org/api/v1/jobs          (~21k listings)
               The Muse        themuse.com/api/public/jobs
               Himalayas       himalayas.app/jobs/api
               Jobicy          jobicy.com/api/v2/remote-jobs
               RemoteOK        remoteok.com/api
               Arbeitnow       arbeitnow.com/api/job-board-api
               Remotive        remotive.com/api/remote-jobs
               4dayweek.io     4dayweek.io/api/jobs
               Working Nomads  workingnomads.com/api/exposed_jobs
  RSS          We Work Remotely  8 category feeds + global feed
               NoDesk             nodesk.co/remote-jobs/index.xml

Ghost detection: a posting older than GHOST_DAYS (30) is flagged `ghost: true`;
anything older than DROP_DAYS (90) is discarded as dead.

Output:
  scraper/out/jobs.json   full records (gitignored)
  jobs.json               slim feed served by Netlify

Usage:
    python scraper/scrape.py
    python scraper/scrape.py --push     # also upsert into Supabase (service role key)
"""

import argparse
import concurrent.futures
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

UA = {
    "User-Agent": "Mozilla/5.0 (compatible; RadarJobs/1.0; +https://jobscrapping.netlify.app)",
    "Accept": "application/json, application/xml, text/xml, */*",
}
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GHOST_DAYS = 30
DROP_DAYS = 90

# ------------------------------------------------------------------ config
GREENHOUSE_BOARDS = [
    "gitlab", "stripe", "coinbase", "affirm", "twilio", "instacart",
    "reddit", "datadog", "vercel", "discord", "dropbox", "airtable",
    "wolt", "canonical", "payoneer", "intercom", "monzo", "wise",
    "upwork", "turing", "typeform", "elastic", "n26",
    # US-heavy (2026-11, verificados vivos)
    "figma", "databricks", "cloudflare", "okta", "robinhood", "lyft",
    "airbnb", "pinterest", "flexport", "handshake", "duolingo",
    "block", "twitch", "zscaler",
]
ASHBY_BOARDS = ["openai", "vanta", "posthog", "ramp", "linear", "zapier",
                "deel", "cursor", "sardine", "mercury"]
LEVER_COMPANIES = ["spotify", "toptal", "palantir"]
SMARTRECRUITERS_COMPANIES = ["wise", "deliveryhero"]
RECRUITEE_COMPANIES = ["bunq"]
NODESK_FEEDS = ["https://nodesk.co/remote-jobs/index.xml"]


# Board directory: scraper/sources.json, derived from
# pugarte7/spanish-top-tech-companies (data/, CC BY-SA 4.0). Unions its
# tokens onto the hand-picked lists above.
def _load_board_directory():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


_BOARD_DIR = _load_board_directory()
GREENHOUSE_BOARDS = sorted(set(GREENHOUSE_BOARDS) | set(_BOARD_DIR.get("greenhouse", [])))
ASHBY_BOARDS = sorted(set(ASHBY_BOARDS) | set(_BOARD_DIR.get("ashby", [])))
LEVER_COMPANIES = sorted(set(LEVER_COMPANIES) | set(_BOARD_DIR.get("lever", [])))
SMARTRECRUITERS_COMPANIES = sorted(set(SMARTRECRUITERS_COMPANIES) | set(_BOARD_DIR.get("smartrecruiters", [])))
RECRUITEE_COMPANIES = sorted(set(RECRUITEE_COMPANIES) | set(_BOARD_DIR.get("recruitee", [])))
WORKABLE_BOARDS = sorted(set(_BOARD_DIR.get("workable", [])))
TEAMTAILOR_BOARDS = sorted(set(_BOARD_DIR.get("teamtailor", [])))
PERSONIO_BOARDS = sorted(set(_BOARD_DIR.get("personio", [])))
BAMBOOHR_BOARDS = sorted(set(_BOARD_DIR.get("bamboohr", [])))
RIPPLING_BOARDS = sorted(set(_BOARD_DIR.get("rippling", [])))

# Public RSS job feeds — no key, no HTML scraping. Probed live 2026-11.
RSS_JOB_FEEDS = [
    ("jobspresso", "https://jobspresso.co/feed/?post_type=job_listing"),
    ("djangojobs", "https://djangojobs.net/jobs/feed/"),
    ("pythonjobs", "https://www.python.org/jobs/feed/rss/"),
]


REMOTEJOBS_PAGES = 30          # 50 per page
THEMUSE_PAGES = 15             # 20 per page, location=Remote
HIMALAYAS_PAGES = 15           # 20 per page via offset
FOURDAYWEEK_PAGES = 4          # 25 per page
ARBEITNOW_PAGES = 4

REMOTIVE_CATEGORIES = [
    "customer-support", "data", "design", "marketing", "sales",
    "product", "software-dev", "all-others", "finance-legal", "hr",
]

WWR_FEEDS = [
    "https://weworkremotely.com/remote-jobs.rss",
    "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
    "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss",
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-design-jobs.rss",
    "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
    "https://weworkremotely.com/categories/remote-product-jobs.rss",
    "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
]

# API category -> our category
CATEGORY_HINTS = {
    "customer support": "support", "customer service": "support", "support": "support",
    "programming": "engineering", "software development": "engineering", "engineering": "engineering",
    "data science": "data", "data": "data", "devops": "devops", "cyber security": "devops",
    "design": "design", "product management": "product", "product": "product",
    "sales": "sales", "marketing": "marketing", "finance": "finance", "legal": "finance",
    "human resources": "admin", "admin": "admin", "writing": "writing",
    "data entry": "data-entry", "dental": "other", "general": None,
}


# ------------------------------------------------------------------ http
def _request(url, retries=2, timeout=30):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            # 4xx (404, 410, 401...) no se arregla reintentando: cortar ya
            if 400 <= e.code < 500:
                print(f"    ! {url} -> HTTP {e.code}", file=sys.stderr)
                return None
            last = e
        except Exception as e:  # noqa: BLE001
            last = e
        if attempt < retries:
            time.sleep(1.2 * (attempt + 1))
    print(f"    ! {url} -> {type(last).__name__}: {last}", file=sys.stderr)
    return None


def fetch_json(url):
    blob = _request(url)
    if not blob:
        return None
    try:
        return json.loads(blob)
    except Exception:  # noqa: BLE001
        return None


def fetch_xml(url):
    blob = _request(url)
    if not blob:
        return []
    txt = blob.decode("utf-8", "ignore")
    # tolerate undefined HTML entities (&nbsp; etc.) that break ElementTree
    txt = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", txt)
    try:
        return ET.fromstring(txt).findall(".//item")
    except Exception as e:  # noqa: BLE001
        print(f"    ! xml parse {url}: {e}", file=sys.stderr)
        return []


# ------------------------------------------------------------------ helpers
def fetch_feed_items(url):
    """RSS/Atom items as plain dicts.

    Regex over <item> blocks on purpose: these feeds ship CDATA bodies and
    namespaced tags (job:company, job:location) that ElementTree either drops
    or returns as '{ns}tag'. We only need a handful of fields, so a tolerant
    parse beats a namespace-aware one.
    """
    blob = _request(url)
    if not blob:
        return []
    txt = blob.decode("utf-8", "ignore")

    def pick(block, *names):
        for name in names:
            m = re.search(r"<%s>(.*?)</%s>" % (name, name), block, re.S)
            if not m:
                continue
            value = m.group(1).strip()
            value = re.sub(r"^<!\[CDATA\[|\]\]>$", "", value).strip()
            if value:
                return value
        return ""

    out = []
    for block in re.findall(r"<item>(.*?)</item>", txt, re.S):
        out.append({
            "title": pick(block, "title"),
            "link": pick(block, "link"),
            "category": pick(block, "category"),
            "pub": pick(block, "pubDate", "published", "updated"),
            "description": clean_text(pick(block, "description", "content:encoded"), 1500),
            "company": pick(block, "job:company"),
            "location": pick(block, "job:location"),
            "work_mode": pick(block, "job:work_mode"),
            "apply_url": pick(block, "job:apply_url"),
        })
    return out


def clean_text(raw, limit=4000):
    if not raw:
        return ""
    txt = html.unescape(html.unescape(str(raw)))
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"&nbsp;", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()[:limit]


def parse_date(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except Exception:  # noqa: BLE001
            return None
    s = str(value).strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:  # noqa: BLE001
        pass
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc)
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ classification
# Region buckets: worldwide | latam | us-canada | europe-uk | oceania | other
# Rules: worldwide only when the posting explicitly accepts candidates from any
# country; any country/city/timezone/work-permit mention -> that region; several
# regions kept at once; unverifiable or Asia/Africa/Middle East -> other.
# Bare "Remote" is NOT worldwide.
REGION_ORDER = ["worldwide", "us-canada", "europe-uk", "latam", "oceania", "other"]

US_STATES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|"
    "hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|"
    "michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|"
    "new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|"
    "rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|"
    "washington|west virginia|wisconsin|wyoming"
)

_REGION_PATTERNS = (
    ("us-canada", re.compile(
        r"united states|\busa\b|u\.s\.a?\.?|"
        r"\bus\b(?=\s*(?:[-–/,)]|or\b|and\b|only|based|remote|time\s?zones?|residents?|citizens?))|"
        r"us[ -](?:only|based|remote)|based in (?:the )?(?:us|usa|united states)|"
        r"located in (?:the )?(?:us|usa|united states)|"
        r"authori[sz]ed to work in (?:the )?(?:us|usa|united states)|"
        r"canada|canadian|north america|new york|san francisco|seattle|austin|boston|chicago|"
        r"denver|los angeles|miami|atlanta|dallas|houston|phoenix|toronto|vancouver|montreal|"
        + US_STATES +
        r"|\best\b|\bedt\b|\bpst\b|\bpdt\b|\bcst\b|\bcdt\b|\bmst\b|\bmdt\b|"
        r"eastern time|pacific time|central time|mountain time", re.I)),
    ("europe-uk", re.compile(
        r"europe|europa|european|\bemea\b|\beu\b|\beu[ -](?:only|based|remote)|"
        r"european union|united kingdom|\buk\b|\buk[ -](?:only|based|remote)|britain|british|"
        r"england|scotland|wales|london|manchester|edinburgh|dublin|ireland|germany|deutschland|"
        r"berlin|munich|france|paris|spain|madrid|barcelona|portugal|lisbon|netherlands|amsterdam|"
        r"poland|warsaw|italy|milan|sweden|stockholm|denmark|copenhagen|norway|oslo|finland|"
        r"helsinki|austria|vienna|belgium|brussels|switzerland|zurich|czech|prague|romania|"
        r"bucharest|ukraine|kyiv|greece|athens|hungary|budapest|\bcet\b|\bcest\b|\bgmt\b|\bbst\b",
        re.I)),
    ("latam", re.compile(
        r"latam|latin america|south america|central america|caribbean|brazil|brasil|argentina|"
        r"mexic|colombia|chile|peru|uruguay|paraguay|ecuador|venezuela|bolivia|costa rica|panama|"
        r"guatemala|honduras|dominican|puerto rico|buenos aires|s\xe3o paulo|sao paulo|rio de janeiro|"
        r"mexico city|ciudad de m[eé]xico|bogot[aá]|medell[ií]n|santiago|montevideo|quito|caracas|guadalajara",
        re.I)),
    ("oceania", re.compile(
        r"australia|australian|new zealand|aotearoa|oceania|sydney|melbourne|brisbane|perth|"
        r"adelaide|canberra|auckland|wellington|\baest\b|\baedt\b|\bnzst\b|\banz\b", re.I)),
    ("other", re.compile(
        r"\basia\b|\bapac\b|india|pakistan|bangladesh|philippines|indonesia|vietnam|thailand|"
        r"malaysia|singapore|japan|korea|china|sri lanka|nepal|africa|nigeria|kenya|egypt|morocco|"
        r"ghana|uganda|tanzania|rwanda|senegal|middle east|\buae\b|dubai|saudi|israel|turkey|"
        r"t\u00fcrkiye|lebanon|jordan|qatar|kuwait|bahrain|oman", re.I)),
)

_WW_LOC = re.compile(
    r"worldwide|anywhere|work from anywhere|all countries|globally|world wide|global remote", re.I)
_WW_BODY = re.compile(
    r"anywhere in the world|work from anywhere|remote worldwide|worldwide remote|"
    r"fully remote worldwide|remote anywhere", re.I)


def _loc(*parts):
    """Join raw location-ish parts into one string (stored on the job record)."""
    return " ".join(str(p).strip() for p in parts if p and str(p).strip())


def classify_regions(location="", title="", body=""):
    location = location or ""
    loc = f"{location} {title or ''}".strip()
    text = f"{loc} {body or ''}".strip()
    hits = []
    for name, rx in _REGION_PATTERNS:
        if rx.search(text):
            hits.append(name)
    # A bare "US" is only trusted in the feed's own location field ("Remote - US")
    if "us-canada" not in hits and re.search(r"\bus\b", location, re.I):
        hits.append("us-canada")
    if re.search(r"\bemea\b", text, re.I):
        for extra in ("europe-uk", "other"):
            if extra not in hits:
                hits.append(extra)
    if hits:
        return [r for r in REGION_ORDER if r in hits]
    if _WW_LOC.search(loc) or _WW_BODY.search(body or ""):
        return ["worldwide"]
    return ["other"]


def primary_region(regions):
    for r in REGION_ORDER:
        if r in regions:
            return r
    return "other"


def categorize(title):
    t = (title or "").lower()

    if re.search(r"data entry|data-entry|transcri|annotat|labell?ing|data quality", t):
        return "data-entry"
    if re.search(r"virtual assistant|executive assistant|admin(istrative)?|back ?office|moderat|trust (and|&) safety|content review|operations associate", t):
        return "admin"
    if re.search(r"customer (support|service|care|experience)|support (agent|specialist|representative|rep|associate|engineer|advocate)|help ?desk|call cent|bpo|customer success|technical support", t):
        return "support"
    if re.search(r"writer|copywrit|content (writer|editor|specialist)|editor|translator|locali[sz]|proofread|documentation", t):
        return "writing"
    if re.search(r"marketing|seo|growth|social media|community|brand|demand gen|paid media", t):
        return "marketing"
    if re.search(r"machine learning|\bml\b|\bai\b|llm|deep learning|nlp|computer vision", t):
        return "ai-ml"
    if re.search(r"data scien|data engineer|analytics|business intelligence|\bbi\b|statistic", t):
        return "data"
    if re.search(r"design|ux|\bui\b|creative|figma", t):
        return "design"
    if re.search(r"product (manager|owner|lead)|product management", t):
        return "product"
    if re.search(r"sales|account executive|account manager|revenue|partnership|business development|\bbdr\b|\bsdr\b", t):
        return "sales"
    if re.search(r"\bops\b|operations|logistics|supply chain|payment ops|gtm systems|process specialist|coordinator", t):
        return "admin"
    if re.search(r"people (ops|operations|partner)|recruit|talent|human resources|\bhr\b|sourcer", t):
        return "admin"
    if re.search(r"project manager|program manager|scrum|delivery manager|technical program", t):
        return "product"
    if re.search(r"investigator|fraud|\brisk\b|\baml\b|\bkyc\b|underwrit", t):
        return "finance"
    if re.search(r"finance|accounting|tax|payroll|legal|counsel|compliance|audit|bookkeep|controller", t):
        return "finance"
    if re.search(r"devops|\bsre\b|reliability|infrastructure|platform|security|cloud|kubernetes", t):
        return "devops"
    if re.search(r"engineer|developer|software|backend|frontend|full.?stack|architect|programmer", t):
        return "engineering"
    return "other"


def level_of(title, hint=None):
    if isinstance(hint, (list, tuple)):
        hint = " ".join(str(h) for h in hint if h)
    h = str(hint or "").lower()
    if "entry" in h or "intern" in h or "graduate" in h:
        return "entry"
    if "junior" in h:
        return "junior"
    if "senior" in h:
        return "senior"
    if any(k in h for k in ("lead", "principal", "director", "executive", "manager")):
        return "lead" if "manager" not in h else "mid"

    t = (title or "").lower()
    if re.search(r"\b(intern|internship|trainee|graduate|entry.level|no experience|apprentice)\b", t):
        return "entry"
    if re.search(r"\bjunior\b|\bjr\.?\b", t):
        return "junior"
    if re.search(r"\b(staff|principal|lead|head|director|vp|chief)\b", t):
        return "lead"
    if re.search(r"\bsenior\b|\bsr\.?\b", t):
        return "senior"
    return "mid"


SALARY_RE = re.compile(
    r"(?:\$|USD\s?)\s?(\d{2,3}(?:[,\s]\d{3})+|\d{2,3})\s?k?\s*(?:-|–|—|to)\s*(?:\$|USD\s?)?\s?(\d{2,3}(?:[,\s]\d{3})+|\d{2,3})\s?k?",
    re.I,
)


def extract_salary(text):
    if not text:
        return None, None
    m = SALARY_RE.search(text)
    if not m:
        return None, None

    def norm(v):
        v = re.sub(r"[,\s]", "", v)
        n = int(v)
        return n * 1000 if n < 1000 else n

    lo, hi = norm(m.group(1)), norm(m.group(2))
    if lo < 12000 or hi < lo or hi > 2_000_000:
        return None, None
    return f"${lo:,}", f"${hi:,}"


def money(v):
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    if n <= 0 or n > 2_000_000:
        return None
    return f"${n * 1000 if n < 1000 else n:,}"


def build(title, company, url, source, location, tags=None, posted=None, body="",
          salary_hint=None, level_hint=None, category_hint=None):
    location = re.sub(r"\s+", " ", str(location or "")).strip()[:160]
    regions = classify_regions(location, title or "", body or "")
    region = primary_region(regions)
    smin = smax = None
    if isinstance(salary_hint, tuple):
        smin, smax = salary_hint
    if not smin:
        smin, smax = extract_salary(body)

    # An "annual" range under $24k is almost always an hourly, daily or monthly
    # figure the source published (a $1,500–$2,500 range for a physician is a
    # day rate). Shipping it as annual poisons the salary filter and the digest
    # floor, so drop the pair instead of guessing a multiplier.
    hi = re.sub(r"[^0-9]", "", str(smax or smin or ""))
    if hi and int(hi) < 24000:
        smin = smax = None

    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    tags = [t for t in (tags or []) if t]

    cat = None
    if category_hint:
        if isinstance(category_hint, (list, tuple)):
            category_hint = next((c for c in category_hint if c), None)
        if category_hint:
            cat = CATEGORY_HINTS.get(str(category_hint).strip().lower(), "auto")
            if cat == "auto":
                cat = None
    if not cat:
        cat = categorize(title)

    dt = parse_date(posted)
    ghost = bool(dt and (datetime.now(timezone.utc) - dt) > timedelta(days=GHOST_DAYS))

    # Only ever ship http(s) links: a feed that carries a javascript: or data:
    # URL turns every card into an XSS vector on our own domain.
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = ""

    return {
        "title": (title or "").strip()[:180],
        "company": (company or "").strip()[:80],
        "salary_min": smin,
        "salary_max": smax,
        "url": url,
        "source": source,
        "tags": [str(t)[:32] for t in tags][:4],
        "posted_at": dt.isoformat() if dt else None,
        "region": region,
        "regions": regions,
        "location": location or None,
        "category": cat,
        "level": level_of(title, level_hint),
        "ghost": ghost,
        "last_seen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "_body": clean_text(body, 600),
    }


# ------------------------------------------------------------------ normalizers
def from_greenhouse(job, board):
    loc = (job.get("location") or {}).get("name") or ""
    return build(
        job.get("title"), job.get("company_name") or board, job.get("absolute_url"),
        "greenhouse", _loc(loc),
        [d.get("name") for d in (job.get("departments") or []) if d.get("name")],
        job.get("first_published") or job.get("updated_at"), job.get("content"),
    )


def from_ashby(job, board):
    loc = job.get("location") or ""
    return build(
        job.get("title"), board, job.get("jobUrl") or job.get("applyUrl"),
        "ashby", _loc(loc, job.get("workplaceType")),
        [job.get(k) for k in ("department", "team", "employmentType") if job.get(k)],
        job.get("publishedAt"),
        job.get("descriptionPlain") or job.get("descriptionHtml"),
    )


def from_lever(job, company):
    cats = job.get("categories") or {}
    loc = cats.get("location") or ""
    return build(
        job.get("text"), company, job.get("hostedUrl"),
        "lever", _loc(loc, cats.get("commitment")),
        [cats.get("team"), cats.get("department"), cats.get("commitment")],
        job.get("createdAt"),
        job.get("descriptionPlain") or job.get("description"),
    )


def from_remotejobs(item):
    comp = item.get("company") or {}
    cat = item.get("category") or {}
    loc = item.get("location") or ""
    norm = item.get("location_normalization") or {}
    scope = norm.get("scope") if isinstance(norm, dict) else None
    return build(
        item.get("title"),
        comp.get("name") if isinstance(comp, dict) else comp,
        item.get("apply_url") or item.get("url"),
        "remotejobs",
        _loc(loc, scope),
        [cat.get("name") if isinstance(cat, dict) else cat] + (item.get("employment_types") or []),
        item.get("posted_at"),
        item.get("description"),
        salary_hint=(money(item.get("salary_min")), money(item.get("salary_max"))),
        category_hint=cat.get("name") if isinstance(cat, dict) else None,
    )


def from_themuse(item):
    locs = [l.get("name") for l in (item.get("locations") or []) if l.get("name")]
    levels = [l.get("name") for l in (item.get("levels") or []) if l.get("name")]
    cats = [c.get("name") for c in (item.get("categories") or []) if c.get("name")]
    comp = item.get("company") or {}
    return build(
        item.get("name"),
        comp.get("name") if isinstance(comp, dict) else comp,
        (item.get("refs") or {}).get("landing_page"),
        "themuse",
        _loc(", ".join(locs)),
        cats,
        item.get("publication_date"),
        item.get("contents"),
        level_hint=levels[0] if levels else None,
        category_hint=cats[0] if cats else None,
    )


def from_himalayas(item):
    return build(
        item.get("title"), item.get("companyName"),
        item.get("applicationLink") or item.get("guid"),
        "himalayas", _loc(item.get("locationRestrictions")),
        (item.get("categories") or [])[:4],
        item.get("pubDate") or item.get("expiryDate"),
        item.get("description") or item.get("excerpt"),
        salary_hint=(money(item.get("minSalary")), money(item.get("maxSalary"))),
        level_hint=item.get("seniority"),
    )


def from_jobicy(item):
    return build(
        item.get("jobTitle"), item.get("companyName"), item.get("url"),
        "jobicy", _loc(item.get("jobGeo")),
        [item.get("jobIndustry"), item.get("jobType")],
        item.get("pubDate"),
        item.get("jobDescription") or item.get("jobExcerpt"),
        level_hint=item.get("jobLevel"),
        category_hint=item.get("jobIndustry"),
    )


def from_remoteok(item):
    return build(
        item.get("position"), item.get("company"),
        item.get("apply_url") or item.get("url"),
        "remoteok", _loc(item.get("location")),
        item.get("tags"), item.get("date") or item.get("epoch"),
        item.get("description"),
        salary_hint=(money(item.get("salary_min")), money(item.get("salary_max"))),
    )


def from_arbeitnow(item):
    if not item.get("remote"):
        return None
    return build(
        item.get("title"), item.get("company_name"), item.get("url"),
        "arbeitnow", _loc(item.get("location")),
        item.get("tags") or item.get("job_types"),
        item.get("created_at"), item.get("description"),
    )


def from_remotive(item):
    return build(
        item.get("title"), item.get("company_name"), item.get("url"),
        "remotive", _loc(item.get("candidate_required_location")),
        [item.get("category"), item.get("job_type")],
        item.get("publication_date"), item.get("description"),
        category_hint=item.get("category"),
    )


def from_4dayweek(item):
    locs = item.get("locations") or []
    if isinstance(locs, list):
        loc_txt = ", ".join(str(l.get("country") or l.get("continent") or "") for l in locs if isinstance(l, dict))
    else:
        loc_txt = str(locs)
    slug = item.get("slug") or ""
    return build(
        item.get("title"), item.get("company_name"),
        f"https://4dayweek.io/job/{slug}" if slug else None,
        "4dayweek", _loc(loc_txt, item.get("work_arrangement")),
        [item.get("category"), item.get("schedule_type")],
        item.get("inserted") or item.get("posted"),
        "",
        salary_hint=(money(item.get("salary_lower")), money(item.get("salary_upper"))),
        level_hint=item.get("level"),
        category_hint=item.get("category"),
    )


def from_workingnomads(item):
    return build(
        item.get("title"), item.get("company_name"), item.get("url"),
        "workingnomads", _loc(item.get("location")),
        [item.get("category_name")] + list(
            [t.strip() for t in (item.get("tags") or "").split(",")] if isinstance(item.get("tags"), str) else (item.get("tags") or [])
        )[:3],
        item.get("pub_date"), item.get("description"),
        category_hint=item.get("category_name"),
    )


def from_wwr(item):
    title = item.findtext("title") or ""
    company, _, role = title.partition(": ")
    if not role:
        company, role = "", title
    skills = item.findtext("skills") or ""
    tags = [item.findtext("category")] + [s.strip() for s in skills.split(",") if s.strip()][:3]
    return build(
        role, company, item.findtext("link"),
        "weworkremotely", _loc(item.findtext("region"), item.findtext("country")),
        tags, item.findtext("pubDate"), item.findtext("description"),
    )


def from_nodesk(item):
    title = item.findtext("title") or ""
    company, _, role = title.rpartition(" at ")
    if not company:
        company, role = "", title
    return build(
        role, company, item.findtext("link"),
        "nodesk", _loc(title),
        [], item.findtext("pubDate"), item.findtext("description"),
    )


def from_smartrecruiters(item, company):
    loc = item.get("location") or {}
    place = " ".join(str(loc.get(k)) for k in ("city", "region", "country") if loc.get(k))
    return build(
        item.get("name"), company,
        f"https://jobs.smartrecruiters.com/{company}/{item.get('id')}",
        "smartrecruiters", _loc(place, "remote" if loc.get("remote") else None),
        [((item.get("department") or {}).get("label") or "")],
        item.get("releasedDate"), item.get("shortDescription"),
    )


def from_recruitee(item, company):
    depts = [d.get("name") for d in (item.get("departments") or []) if d.get("name")]
    return build(
        item.get("title"), company, item.get("careers_url") or item.get("url"),
        "recruitee", _loc(item.get("location") or ""),
        depts, item.get("published_at"),
        item.get("description") or item.get("short_description"),
    )


def from_usajobs(item):
    d = item.get("MatchedObjectDescriptor") or {}
    pay = d.get("PositionRemuneration") or []
    hint = None
    if pay:
        lo = pay[0].get("RemunerationMinimumRate")
        hi = pay[0].get("RemunerationMaximumRate")
        try:
            hint = (int(float(lo)), int(float(hi or lo))) if lo else None
        except (TypeError, ValueError):
            hint = None
    disp = str(d.get("PositionLocationDisplay") or "")
    region = _loc("United States") if disp.lower().startswith("remote") else _loc(disp or "United States")
    return build(
        d.get("PositionTitle"), d.get("OrganizationName"), d.get("PositionURI"),
        "usajobs", region,
        [], d.get("PublicationStartDate"),
        (d.get("QualificationSummary") or ""), salary_hint=hint,
    )


LOC_WORDS = {"remote", "worldwide", "anywhere", "usa", "us", "united", "states", "canada",
             "europe", "eu", "uk", "latam", "germany", "global", "americas", "emea",
             "apac", "africa", "asia", "austria", "spain", "france"}

NAME_STOP = {"is", "was", "are", "has", "have", "provides", "helps", "builds", "born",
             "the", "a", "an", "we", "our", "at", "in", "for", "and", "with", "of",
             "to", "that", "this", "it", "on", "by", "as", "from", "its", "role",
             "position", "job", "team", "company"}


NAME_VERBS = r"(?:is|was|are|has|have|builds|provides|helps|enables|offers|makes|powers|born|now|lets)"
_AT_RE = re.compile(r"(?:^|[.!?]\s+|^)At\s+([A-Z][\w&.'\-]*(?:\s+[A-Z][\w&.'\-]*){0,2})")
_VERB_RE = re.compile(r"(?:^|[.!?]\s+)(?:The\s+)?([A-Z][\w&.'\-]*(?:\s+[A-Z][\w&.'\-]*){0,2}),?\s+" + NAME_VERBS + r"\b")


def name_from_description(desc):
    """Most boards open the body with the employer: 'Coinbase is…', 'At Mercury, we…'."""
    text = (desc or "").strip()[:400]
    for pattern in (_AT_RE, _VERB_RE):
        for m in pattern.finditer(text):
            words = []
            for word in m.group(1).rstrip(",").split():
                if word.lower() in NAME_STOP:
                    break
                words.append(word)
                if len(words) == 3:
                    break
            name = " ".join(words).strip()
            if name and len(name) > 2:
                return name
    return ""


def usable_company(name, title):
    """Reject a candidate that is the role title echoed back."""
    key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    title_key = re.sub(r"[^a-z0-9]", "", (title or "").lower())
    if not key or not title_key:
        return ""
    if key in title_key:
        return ""
    title_words = {w for w in re.split(r"[^a-z0-9]+", (title or "").lower()) if len(w) > 2}
    name_words = [w for w in re.split(r"[^a-z0-9]+", (name or "").lower()) if len(w) > 2]
    if len(name_words) > 1 and name_words[0] not in title_words:
        if sum(1 for w in name_words if w in title_words) >= 1:
            return ""  # "Mercury Sales Development" for "Sales Development Representative"
    return name


def prettify_company(raw):
    s = html.unescape(raw or "").strip()
    if not s:
        return ""
    return s.replace("-", " ").title() if (s.islower() or "-" in s) else s


def company_from_slug(url):
    """Jobspresso puts the employer in the slug: /job/<company>-<location>-<role>/."""
    m = re.search(r"/job/([a-z0-9-]+)/", url or "")
    if not m:
        return ""
    keep = []
    for word in m.group(1).split("-"):
        if word in LOC_WORDS:
            break
        keep.append(word)
    name = " ".join(keep[:6]).strip()
    return name.title() if name else ""


def from_jobspresso(item):
    desc = item.get("description") or ""
    title = html.unescape(item.get("title") or "")
    company = (
        usable_company(company_from_slug(item.get("link")), title)
        or usable_company(name_from_description(desc), title)
        or "Jobspresso"
    )
    return build(
        title, company, item.get("link"), "jobspresso",
        _loc(title + " " + desc + " remote"),
        posted=item.get("pub"), body=desc, category_hint=item.get("category"),
    )


def from_djangojobs(item):
    raw_title = html.unescape(item.get("title") or "")
    company = prettify_company(item.get("company"))
    title = raw_title
    if " at " in raw_title.lower()[-60:]:
        title, _, tail = raw_title.rpartition(" at ")
        company = company or prettify_company(tail)
    desc = item.get("description") or ""
    company = usable_company(company, title) or usable_company(name_from_description(desc), title) or "DjangoJobs"
    # a few items ship the two fields swapped: the role slug lands in job:company
    if categorize(title) == "other" and categorize(company) != "other" and company != "DjangoJobs":
        title, company = company, title
    where = " ".join(p for p in (item.get("location"), item.get("work_mode")) if p)
    return build(
        title.strip(), company, item.get("apply_url") or item.get("link"),
        "djangojobs", _loc(where + " " + desc + " remote"),
        tags=[t for t in (item.get("work_mode"), item.get("location")) if t],
        posted=item.get("pub"), body=desc, category_hint=item.get("category"),
    )


def from_pythonjobs(item):
    raw_title = html.unescape(item.get("title") or "")
    role, company = raw_title, "Python.org Jobs"
    if "," in raw_title:
        role, _, tail = raw_title.rpartition(",")
        if tail.strip():
            company = tail.strip()
    desc = item.get("description") or ""
    return build(
        role.strip(), company, item.get("link"), "pythonjobs",
        _loc(desc + " remote"), tags=["python"],
        posted=item.get("pub"), body=desc,
    )


def _tt_text(item, name):
    """Teamtailor RSS namespaced field (tt:city, tt:country, ...)."""
    for el in item.iter():
        if el.tag.endswith("}" + name) or el.tag == name:
            return (el.text or "").strip()
    return ""


def from_workable(job, account, board):
    locs = job.get("locations") or []
    parts = []
    for l in locs[:2]:
        if isinstance(l, dict):
            parts.append(", ".join(str(l.get(k)) for k in ("city", "region", "country") if l.get(k)))
    place = "; ".join(p for p in parts if p) or ", ".join(
        str(job.get(k)) for k in ("city", "country") if job.get(k)
    )
    remote = str(job.get("telecommuting")).lower() == "true" or "remote" in place.lower()
    return build(
        job.get("title"), account,
        job.get("url") or f"https://apply.workable.com/j/{job.get('shortcode')}",
        "workable", _loc(place, "remote" if remote else None),
        [job.get("department"), job.get("employment_type")],
        job.get("published_on") or job.get("created_at"),
        job.get("description"), category_hint=job.get("function"),
    )


def from_teamtailor(item, host):
    title = (item.findtext("title") or "").strip()
    loc = ", ".join(x for x in (_tt_text(item, "city"), _tt_text(item, "country")) if x)
    status = (item.findtext("remoteStatus") or "").lower()
    return build(
        title, host.split(".")[0], item.findtext("link"),
        "teamtailor", _loc(loc, "remote" if status in ("remote", "hybrid") else None),
        [_tt_text(item, "department")], item.findtext("pubDate"),
        item.findtext("description"),
    )


def from_personio(pos, board):
    office = (pos.findtext("office") or "").strip()
    desc = pos.findtext("jobDescriptions/jobDescription/value") or pos.findtext("jobDescriptionCombined") or ""
    return build(
        pos.findtext("name"), pos.findtext("subcompany") or board,
        f"https://{board}.jobs.personio.de/job/{pos.findtext('id')}?language=en",
        "personio", _loc(office),
        [pos.findtext("department"), pos.findtext("employmentType") or pos.findtext("schedule")],
        pos.findtext("createdAt"), desc,
    )


def from_bamboohr(row, board):
    loc = row.get("location") or {}
    place = ", ".join(str(loc.get(k)) for k in ("city", "state") if loc.get(k))
    remote = str(row.get("isRemote")).lower() == "true" or str(row.get("locationType") or "").lower() == "remote"
    return build(
        row.get("jobOpeningName"), board,
        f"https://{board}.bamboohr.com/careers/{row.get('id')}",
        "bamboohr", _loc(place, "remote" if remote else None),
        [row.get("departmentLabel")], None, "",
    )


def from_rippling(job, board):
    locs = [l for l in (job.get("locations") or []) if isinstance(l, dict)]
    place = ", ".join(str(l.get("name") or "") for l in locs[:2]).strip(", ")
    remote = any("REMOTE" in str(l.get("workplaceType") or "").upper() for l in locs)
    return build(
        job.get("name"), board, job.get("url"),
        "rippling", _loc(place, "remote" if remote else None),
        [(job.get("department") or {}).get("name")], None, "",
    )


def is_remote(item):
    blob = (f"{item.get('title','')} {item.get('location') or ''} {item.get('_body','')} "
            f"{' '.join(item.get('tags') or [])}").lower()
    return ("remote" in blob or "anywhere" in blob
            or "worldwide" in (item.get("regions") or []))


# ------------------------------------------------------------------ collect
def collect():
    jobs, seen, stats = [], set(), []
    cutoff = datetime.now(timezone.utc) - timedelta(days=DROP_DAYS)

    def add(item):
        if not item or not item["title"] or not item["url"]:
            return 0
        if item["url"] in seen:
            return 0
        # descartar listados muertos (> DROP_DAYS)
        if item["posted_at"]:
            try:
                if datetime.fromisoformat(item["posted_at"]) < cutoff:
                    return 0
            except Exception:  # noqa: BLE001
                pass
        seen.add(item["url"])
        jobs.append(item)
        return 1

    def report(name, fetched, kept):
        stats.append((name, fetched, kept))
        print(f"  {name:30} fetched={fetched:>5} kept={kept:>5}")

    # ---------- ATS boards (parallel: ~900 boards across 10 ATS vendors)
    def _fetch_greenhouse(board):
        raw = ((fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true") or {}).get("jobs")) or []
        out = []
        for j in raw:
            item = from_greenhouse(j, board)
            if is_remote(item):
                out.append(item)
        return out

    def _fetch_ashby(board):
        raw = ((fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}") or {}).get("jobs")) or []
        out = []
        for j in raw:
            item = from_ashby(j, board)
            if j.get("isRemote") or is_remote(item):
                out.append(item)
        return out

    def _fetch_lever(board):
        raw = fetch_json(f"https://api.lever.co/v0/postings/{board}?mode=json") or []
        out = []
        for j in raw:
            if isinstance(j, dict):
                item = from_lever(j, board)
                if is_remote(item):
                    out.append(item)
        return out

    def _fetch_smartrecruiters(board):
        data = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100") or {}
        out = []
        for x in (data.get("content") or []):
            if isinstance(x, dict):
                item = from_smartrecruiters(x, board)
                if (x.get("location") or {}).get("remote") or is_remote(item):
                    out.append(item)
        return out

    def _fetch_recruitee(board):
        data = fetch_json(f"https://{board}.recruitee.com/api/offers/") or {}
        return [from_recruitee(x, board) for x in (data.get("offers") or []) if isinstance(x, dict)]

    def _fetch_workable(board):
        data = fetch_json(f"https://www.workable.com/api/accounts/{board}?details=true") or {}
        acct = data.get("name") or board
        return [from_workable(j, acct, board) for j in (data.get("jobs") or []) if isinstance(j, dict)]

    def _fetch_teamtailor(board):
        items = fetch_xml(f"https://{board}/jobs.rss?per_page=500")
        return [from_teamtailor(x, board) for x in items]

    def _fetch_personio(board):
        raw = _request(f"https://{board}.jobs.personio.de/xml?language=en")
        if not raw:
            raw = _request(f"https://{board}.jobs.personio.com/xml?language=en")
        if not raw:
            return []
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return []
        return [from_personio(p, board) for p in root.findall("position")]

    def _fetch_bamboohr(board):
        data = fetch_json(f"https://{board}.bamboohr.com/careers/list") or {}
        return [from_bamboohr(x, board) for x in (data.get("result") or []) if isinstance(x, dict)]

    def _fetch_rippling(board):
        out = []
        for page in range(1, 4):
            data = fetch_json(f"https://api.rippling.com/platform/api/ats/v2/board/{board}/jobs?page={page}&pageSize=100") or {}
            items = data.get("items") or []
            out += [from_rippling(x, board) for x in items if isinstance(x, dict)]
            if len(items) < 100:
                break
        return out

    ats_tasks = []
    for name, fn, boards in [
        ("greenhouse", _fetch_greenhouse, GREENHOUSE_BOARDS),
        ("ashby", _fetch_ashby, ASHBY_BOARDS),
        ("lever", _fetch_lever, LEVER_COMPANIES),
        ("smartrecruiters", _fetch_smartrecruiters, SMARTRECRUITERS_COMPANIES),
        ("recruitee", _fetch_recruitee, RECRUITEE_COMPANIES),
        ("workable", _fetch_workable, WORKABLE_BOARDS),
        ("teamtailor", _fetch_teamtailor, TEAMTAILOR_BOARDS),
        ("personio", _fetch_personio, PERSONIO_BOARDS),
        ("bamboohr", _fetch_bamboohr, BAMBOOHR_BOARDS),
        ("rippling", _fetch_rippling, RIPPLING_BOARDS),
    ]:
        for b in boards:
            ats_tasks.append((name, b, fn))

    ats_kept = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(fn, b): (name, b) for name, b, fn in ats_tasks}
        for fut in concurrent.futures.as_completed(futs):
            name, b = futs[fut]
            try:
                items = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"    ! {name}/{b} -> {type(e).__name__}: {e}", file=sys.stderr)
                items = []
            kept = sum(add(it) for it in items)
            ats_kept += kept
            report(f"{name}/{b}"[:30], len(items), kept)
    print(f"  ATS total: {len(ats_tasks)} boards, {ats_kept} kept")

    # ---------- remotejobs.org (biggest source)
    rj_total = rj_kept = 0
    for page in range(REMOTEJOBS_PAGES):
        data = fetch_json(f"https://remotejobs.org/api/v1/jobs?limit=50&offset={page * 50}")
        batch = (data or {}).get("data") or []
        rj_total += len(batch)
        rj_kept += sum(add(from_remotejobs(x)) for x in batch if isinstance(x, dict))
        if not (data or {}).get("pagination", {}).get("has_more"):
            break
        time.sleep(0.25)
    report("remotejobs.org", rj_total, rj_kept)

    # ---------- The Muse
    tm_total = tm_kept = 0
    for page in range(1, THEMUSE_PAGES + 1):
        data = fetch_json(f"https://www.themuse.com/api/public/jobs?page={page}&location=Remote")
        batch = (data or {}).get("results") or []
        tm_total += len(batch)
        tm_kept += sum(add(from_themuse(x)) for x in batch if isinstance(x, dict))
        if not batch:
            break
        time.sleep(0.25)
    report("themuse (Remote)", tm_total, tm_kept)

    # ---------- Himalayas
    hi_total = hi_kept = 0
    for page in range(HIMALAYAS_PAGES):
        data = fetch_json(f"https://himalayas.app/jobs/api?limit=20&offset={page * 20}")
        batch = (data or {}).get("jobs") or []
        hi_total += len(batch)
        hi_kept += sum(add(from_himalayas(x)) for x in batch if isinstance(x, dict))
        if not batch:
            break
        time.sleep(0.25)
    report("himalayas", hi_total, hi_kept)

    # ---------- 4dayweek
    fw_total = fw_kept = 0
    for page in range(1, FOURDAYWEEK_PAGES + 1):
        data = fetch_json(f"https://4dayweek.io/api/jobs?page={page}")
        batch = (data or {}).get("jobs") or []
        fw_total += len(batch)
        fw_kept += sum(add(from_4dayweek(x)) for x in batch if isinstance(x, dict) and not x.get("is_expired"))
        time.sleep(0.25)
    report("4dayweek.io", fw_total, fw_kept)

    # ---------- single-shot feeds
    for name, url, fn in [
        ("jobicy", "https://jobicy.com/api/v2/remote-jobs?count=100", from_jobicy),
        ("remoteok", "https://remoteok.com/api", from_remoteok),
        ("workingnomads", "https://www.workingnomads.com/api/exposed_jobs/", from_workingnomads),
    ]:
        data = fetch_json(url)
        if isinstance(data, dict):
            raw = data.get("jobs") or []
        elif isinstance(data, list):
            raw = [x for x in data if isinstance(x, dict) and "legal" not in str(x)[:40].lower()]
        else:
            raw = []
        kept = sum(add(fn(x)) for x in raw if isinstance(x, dict))
        report(name, len(raw), kept)
        time.sleep(0.3)

    for page in range(1, ARBEITNOW_PAGES + 1):
        raw = ((fetch_json(f"https://www.arbeitnow.com/api/job-board-api?page={page}") or {}).get("data")) or []
        report(f"arbeitnow/p{page}", len(raw), sum(add(from_arbeitnow(x)) for x in raw if isinstance(x, dict)))
        time.sleep(0.3)

    for cat in REMOTIVE_CATEGORIES:
        raw = ((fetch_json(f"https://remotive.com/api/remote-jobs?category={cat}") or {}).get("jobs")) or []
        report(f"remotive/{cat}", len(raw), sum(add(from_remotive(x)) for x in raw if isinstance(x, dict)))
        time.sleep(1.0)  # remotive pide <= 2 req/min en el feed libre

    # ---------- RSS
    for url in WWR_FEEDS:
        items = fetch_xml(url)
        report("wwr/" + url.rsplit("/", 1)[-1].replace(".rss", "")[:24], len(items), sum(add(from_wwr(x)) for x in items))
        time.sleep(0.3)

    for url in NODESK_FEEDS:
        items = fetch_xml(url)
        report("nodesk", len(items), sum(add(from_nodesk(x)) for x in items))

    # ---------- public RSS job feeds (Jobspresso, DjangoJobs, Python.org)
    for name, url in RSS_JOB_FEEDS:
        items = fetch_feed_items(url)
        fn = {"jobspresso": from_jobspresso, "djangojobs": from_djangojobs,
              "pythonjobs": from_pythonjobs}[name]
        report(name, len(items), sum(add(fn(x)) for x in items))
        time.sleep(0.4)

    # (SmartRecruiters y Recruitee ya se recorren en el bloque ATS en paralelo)

    # ---------- USAJOBS (empleos de EE.UU., requiere clave gratuita)
    key = os.environ.get("USAJOBS_API_KEY")
    if key:
        data = None
        try:
            req = urllib.request.Request(
                "https://data.usajobs.gov/api/search?Keyword=remote&ResultsPerPage=100",
                headers={
                    "User-Agent": os.environ.get("USAJOBS_USER_EMAIL", "radarjobs@example.com"),
                    "Authorization-Key": key,
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
        except Exception as e:  # noqa: BLE001
            data = None
            print(f"    ! usajobs -> {type(e).__name__}: {e}", file=sys.stderr)
        items = ((data or {}).get("SearchResult") or {}).get("SearchResultItems") or []
        report("usajobs", len(items), sum(add(from_usajobs(x)) for x in items if isinstance(x, dict)))
    else:
        report("usajobs (sin clave)", 0, 0)

    jobs.sort(key=lambda x: x.get("posted_at") or "", reverse=True)
    return jobs, stats


# ------------------------------------------------------------------ output
def write_rss(slim, path, limit=60):
    """RSS 2.0 feed of the freshest non-ghost openings."""
    from email.utils import format_datetime

    base = "https://radarjobs.pages.dev"
    items = [j for j in slim if not j.get("ghost")][:limit]
    now = datetime.now(timezone.utc)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<?xml-stylesheet type="text/xsl" href="/rss.xsl"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        "  <title>RadarJobs — remote openings</title>",
        f"  <link>{base}/jobs</link>",
        "  <description>Fresh remote job openings, refreshed every hour.</description>",
        "  <language>en</language>",
        f"  <lastBuildDate>{format_datetime(now)}</lastBuildDate>",
        f'  <atom:link href="{base}/rss.xml" rel="self" type="application/rss+xml"/>',
    ]

    for j in items:
        title = (j.get("title") or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        company = (j.get("company") or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        url = (j.get("url") or "").replace("&", "&amp;")
        salary = j.get("salary_min")
        desc = f"{company} — {j.get('region', 'worldwide')}"
        if salary:
            desc += f" — {salary}" + (f"-{j['salary_max']}" if j.get("salary_max") else "") + " USD"
        pub = ""
        if j.get("posted_at"):
            try:
                pub = f"\n      <pubDate>{format_datetime(datetime.fromisoformat(j['posted_at']))}</pubDate>"
            except Exception:  # noqa: BLE001
                pass
        out.append(
            "  <item>\n"
            f"      <title>{title} @ {company}</title>\n"
            f"      <link>{url}</link>\n"
            f"      <guid isPermaLink=\"true\">{url}</guid>\n"
            f"      <description>{desc}</description>{pub}\n"
            "  </item>"
        )

    out.append("</channel>\n</rss>\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return len(items)


def write_outputs(jobs):
    os.makedirs(OUT_DIR, exist_ok=True)
    full = os.path.join(OUT_DIR, "jobs.json")
    with open(full, "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, indent=1)

    keep = ["title", "company", "salary_min", "salary_max", "url", "source",
            "tags", "posted_at", "region", "regions", "category", "level", "ghost"]
    slim = [{k: j.get(k) for k in keep} for j in jobs]
    slim.sort(key=lambda x: x.get("posted_at") or "", reverse=True)
    feed = os.path.join(ROOT, "jobs.json")
    with open(feed, "w", encoding="utf-8") as f:
        json.dump(slim, f, ensure_ascii=False, separators=(",", ":"))

    n = write_rss(slim, os.path.join(ROOT, "rss.xml"))
    print(f"  rss: {n} items")
    return full, feed, slim


def push_to_supabase(jobs):
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        print("\n[push] SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY not set — skipping.")
        return 0
    sent = 0
    for i in range(0, len(jobs), 500):
        chunk = [{k: v for k, v in j.items() if not k.startswith("_")} for j in jobs[i:i + 500]]
        req = urllib.request.Request(
            f"{url}/rest/v1/jobs?on_conflict=url",
            data=json.dumps(chunk).encode(),
            method="POST",
            headers={
                "apikey": key, "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates,return=minimal",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                sent += len(chunk)
                print(f"  [push] batch {i//500 + 1}: {len(chunk)} -> HTTP {r.status}")
        except urllib.error.HTTPError as e:
            print(f"  [push] batch {i//500 + 1} FAILED {e.code}: {e.read().decode()[:180]}")

    # prune rows that disappeared from the feed (not seen in 24h).
    # Z-suffix, not +00:00: a literal "+" in a query string arrives as a space.
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        req = urllib.request.Request(
            f"{url}/rest/v1/jobs?last_seen_at=lt.{cutoff}",
            method="DELETE",
            headers={
                "apikey": key, "Authorization": f"Bearer {key}",
                "Prefer": "return=representation",
            },
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            removed = json.loads(r.read() or b"[]")
            print(f"  [push] pruned {len(removed)} stale rows")
    except Exception as e:  # noqa: BLE001
        print(f"  [push] prune failed: {e}")
    return sent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true")
    args = ap.parse_args()

    print(f"RadarJobs scraper — {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}\n")
    jobs, stats = collect()
    full, feed, slim = write_outputs(jobs)

    by_cat, by_level, by_region, by_src = {}, {}, {}, {}
    for j in jobs:
        by_cat[j["category"]] = by_cat.get(j["category"], 0) + 1
        by_level[j["level"]] = by_level.get(j["level"], 0) + 1
        by_region[j["region"]] = by_region.get(j["region"], 0) + 1
        by_src[j["source"]] = by_src.get(j["source"], 0) + 1

    ghosts = sum(1 for j in jobs if j["ghost"])
    print(f"\nTOTAL unique remote jobs: {len(jobs)}  (ghost >30d: {ghosts})")
    print(f"  con salario: {sum(1 for j in jobs if j['salary_min'])}")
    print(f"  por categoria: {dict(sorted(by_cat.items(), key=lambda x: -x[1]))}")
    print(f"  por nivel:     {by_level}")
    print(f"  por region:    {by_region}")
    print(f"  por fuente:    {dict(sorted(by_src.items(), key=lambda x: -x[1]))}")
    print(f"  feed: {feed} ({os.path.getsize(feed)/1024:.0f} KB)")

    if args.push:
        print("\nSubiendo a Supabase…")
        print("  enviados:", push_to_supabase(jobs))

    # salaries-world.json (SalaryByRole, CC BY 4.0) — best effort, no rompe el run
    try:
        from salaries_world import refresh_salaries_world
        refresh_salaries_world()
    except Exception as e:  # noqa: BLE001
        print(f"  ! salaries-world: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
