# =====================================================================
# ROBLOX 6-GATE TURBO MILITARY DIVISION FINDER BOT (24/7 SAFE MONITOR)
# Features:
#   • 6 Parallel Async Gates for High-Speed Discovery:
#       - Gate 1 & Gate 2: Deep Multi-Page Military Division & Tag Search
#       - Gate 3, Gate 4 & Gate 5: 100-Group Batch ID Sweepers (/v2/groups)
#       - Gate 6: Ally/Division Spider & Instant Verification Pipeline
#   • Uses Roblox's 100-ID Batch API (checks 100 groups in 1 request!)
#     and only calls /v1/groups/{id} when Owner == None -> 50x faster!
#   • Strict Military Division Classifier (Military Police, Combat Team,
#     Special Forces, Aviation, Armored, Infantry, Guard, TRADOC, etc.)
#   • Safe Read-Only Design: Public Roblox APIs only (NO cookies needed)
#     with adaptive 429 backoff + clickable "Open on Roblox" button.
# Requirements: discord.py, aiohttp | Env Var: BOT_TOKEN
# =====================================================================
import asyncio
import json
import os
import random
import time
import urllib.parse
import aiohttp
from aiohttp import web
import discord
from discord.ext import commands

TOKEN = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
DB_FILE = "group_finder_6gate_db.json"
START_TIME, BOT_STATUS = time.time(), "Starting..."

# 20 Core Military Division Search Queries
MILITARY_DIVISION_TAGS = [
    "Military Police",
    "Combat Team",
    "Special Forces",
    "Aviation Corps",
    "Airborne Division",
    "Infantry Regiment",
    "Armored Division",
    "Special Air Service",
    "Royal Guard",
    "TRADOC",
    "Intelligence Corps",
    "Medical Corps",
    "Marine Corps",
    "Task Force",
    "Commando",
    "Paratroopers",
    "Rangers",
    "Sniper Division",
    "Artillery Regiment",
    "Reconnaissance",
]

DEFAULT_TAGS = [
    "Military Police",
    "Combat Team",
    "Special Forces",
    "Aviation Corps",
    "Airborne Division",
    "Infantry Regiment",
    "Armored Division",
    "Royal Guard",
    "TRADOC",
    "Task Force",
    "Commando",
    "[JBA]",
    "JBA |",
    "|JBA|",
]

# Division Classifier & Strict Filter Keywords
DIVISION_CATEGORIES = [
    ("🚔 Military Police / Provos", ("military police", "provost", "mp corps", "gendarmerie", "security forces", "base security", "internal security")),
    ("⚔️ Combat Team / Assault", ("combat team", "combat unit", "combat group", "assault team", "strike team", "shock troops", "tactical response", "qrf")),
    ("🦅 Special Forces / SOF", ("special forces", "special operations", "spec ops", "special air service", "sas", "delta force", "navy seals", "commando", "spetsnaz", "task force", "black ops", "tier 1", "jtf", "raiders")),
    ("✈️ Aviation / Air Force", ("aviation", "air force", "air corps", "airborne", "paratroop", "para regiment", "wing", "squadron", "pilot", "helicopt", "air division")),
    ("🛡️ Armored / Mechanized", ("armored", "armoured", "tank", "cavalry", "mechanized", "panzer", "heavy weapons", "artillery")),
    ("🪖 Infantry / Ground Forces", ("infantry", "rifles", "rangers", "marines", "marine corps", "grenadier", "fusiliers", "battalion", "brigade", "regiment", "platoon", "army", "military", "forces")),
    ("👑 Royal / Honor Guard", ("royal guard", "honor guard", "honour guard", "palace guard", "presidential guard", "imperial guard", "guards division", "elite guard")),
    ("📚 TRADOC / Training Academy", ("tradoc", "training command", "training & doctrine", "training and doctrine", "military academy", "officer academy", "cadet", "bootcamp", "drill instructor")),
    ("🕵️ Intelligence / Recon", ("intelligence", "intel corps", "recon", "reconnaissance", "sniper", "marksman", "scout", "cyber command", "espionage")),
    ("🩺 Medical / Logistics / Naval", ("medical corps", "combat medic", "medics", "field hospital", "logistics", "engineering corps", "engineers", "signals", "naval", "navy", "coast guard")),
]

# Legacy & Mid-Era Roblox Group ID Ranges (highest concentration of abandoned military groups)
ID_SWEEP_RANGES = [
    (2_500_000, 9_500_000),
    (9_500_001, 17_500_000),
    (32_000_000, 35_800_000),
]

MAX_TAGS = 60


# =====================================================================
# 1. PERSISTENT STORAGE & TAG HELPERS
# =====================================================================
def load_db() -> dict:
    """Loads saved guild settings, tags, seen IDs, and lifetime counters."""
    try:
        return json.load(open(DB_FILE, encoding="utf-8")) if os.path.exists(DB_FILE) else {}
    except Exception:
        return {}


def save_db() -> None:
    """Writes bot database safely to JSON."""
    try:
        json.dump(DB, open(DB_FILE, "w", encoding="utf-8"), indent=2)
    except Exception:
        pass


DB = load_db()


def gcfg(gid: int) -> dict:
    """Returns or initializes per-server configuration."""
    return DB.setdefault(
        str(gid),
        {
            "alert_ch": 0,
            "log_ch": 0,
            "ping_role": 0,
            "min_members": 1,
            "only_divisions": True,
            "gates_enabled": False,
            "watch_groups": [35341277],
            "tags": list(DEFAULT_TAGS),
            "seen_ids": [],
            "total_found": 0,
            "total_checked": 0,
        },
    )


def detect_division_type(name: str, description: str = "") -> str | None:
    """Returns a formatted Military Division badge if the group matches, else None."""
    haystack = f"{name or ''} {description or ''}".lower()
    for badge, keywords in DIVISION_CATEGORIES:
        if any(kw in haystack for kw in keywords):
            return badge
    return None


def generate_tag_variants(base: str) -> list[str]:
    """Generates military tag formats + division combos for any acronym (e.g. JBA)."""
    t = base.strip().strip("[]|()-{} ")
    if not t:
        return []
    return [
        f"[{t}]",
        f"{t} |",
        f"|{t}|",
        f"| {t} |",
        f"({t})",
        f"{t} -",
        f"{t} Military Police",
        f"{t} Special Forces",
        f"{t} Combat Team",
        f"{t} Aviation",
    ]


# =====================================================================
# 2. 24/7 RENDER KEEP-ALIVE WEB SERVER
# =====================================================================
async def run_web():
    """Serves health endpoints so Render / uptime monitors keep the bot online 24/7."""
    app = web.Application()
    fn = lambda r: web.Response(text=f"Roblox 6-Gate Division Finder | Up:{int((time.time()-START_TIME)//60)}m | {BOT_STATUS}")
    app.router.add_get("/", fn)
    app.router.add_get("/health", fn)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()


async def self_ping():
    """Backup keep-alive ping loop."""
    await asyncio.sleep(25)
    url = os.environ.get("RENDER_EXTERNAL_URL") or f"http://127.0.0.1:{os.environ.get('PORT', 10000)}/"
    async with aiohttp.ClientSession() as s:
        while True:
            try:
                async with s.get(url, timeout=10):
                    pass
            except Exception:
                pass
            await asyncio.sleep(240)


# =====================================================================
# 3. HIGH-SPEED BATCH ROBLOX API CLIENT WITH SHARED 429 COOLDOWN
# =====================================================================
class TurboRobloxClient:
    """Shared async client supporting 100-group batch lookups & adaptive 429 pacing."""

    def __init__(self):
        self.cooldown_until: float = 0.0
        self.rate_hits: int = 0
        self.headers = {"User-Agent": "Discord6GateMonitor/2.0", "Accept": "application/json"}

    async def wait_if_cooling(self) -> None:
        now = time.time()
        if self.cooldown_until > now:
            await asyncio.sleep(min(self.cooldown_until - now, 25.0))

    async def get_json(self, session: aiohttp.ClientSession, url: str) -> tuple[dict | None, int]:
        """Executes a fast GET request with shared 429 backoff across all 6 gates."""
        await self.wait_if_cooling()
        try:
            async with session.get(url, headers=self.headers, timeout=10) as resp:
                if resp.status == 200:
                    return await resp.json(), 200
                if resp.status == 429:
                    self.rate_hits += 1
                    # Briefly pause all gates together so Roblox's rate bucket resets cleanly
                    self.cooldown_until = max(self.cooldown_until, time.time() + 10.0)
                    await asyncio.sleep(10.0)
                    return None, 429
                return None, resp.status
        except Exception:
            return None, 0

    async def batch_get_groups(self, session: aiohttp.ClientSession, group_ids: list[int]) -> list[dict]:
        """Checks up to 100 Roblox groups in ONE single HTTP request via /v2/groups!"""
        if not group_ids:
            return []
        ids_csv = ",".join(str(g) for g in group_ids[:100])
        url = f"https://groups.roblox.com/v2/groups?groupIds={ids_csv}"
        data, _ = await self.get_json(session, url)
        if data and isinstance(data.get("data"), list):
            return data["data"]
        return []

    async def get_group_v1(self, session: aiohttp.ClientSession, group_id: int) -> dict | None:
        """Confirms live owner, publicEntryAllowed, isLocked & memberCount for unowned candidates."""
        data, _ = await self.get_json(session, f"https://groups.roblox.com/v1/groups/{group_id}")
        return data

    async def search_groups_page(
        self,
        session: aiohttp.ClientSession,
        keyword: str,
        cursor: str = "",
        limit: int = 100,
    ) -> tuple[list[dict], str]:
        """Searches up to 100 public Roblox groups per page with deep cursor pagination."""
        q = urllib.parse.quote(keyword)
        url = f"https://groups.roblox.com/v1/groups/search?keyword={q}&prioritizeExactMatch=false&limit={limit}"
        if cursor:
            url += f"&cursor={urllib.parse.quote(cursor)}"
        data, _ = await self.get_json(session, url)
        if data and isinstance(data.get("data"), list):
            return data["data"], str(data.get("nextPageCursor") or "")
        return [], ""

    async def get_allies(self, session: aiohttp.ClientSession, group_id: int) -> list[dict]:
        """Fetches allied/affiliated divisions linked to a military group."""
        url = f"https://groups.roblox.com/v1/groups/{group_id}/relationships/allies?maxRows=100&startRowIndex=0"
        data, _ = await self.get_json(session, url)
        if data and isinstance(data.get("relatedGroups"), list):
            return data["relatedGroups"]
        return []

    async def get_icon(self, session: aiohttp.ClientSession, group_id: int) -> str:
        """Fetches the 150x150 group emblem URL for Discord embeds."""
        url = f"https://thumbnails.roblox.com/v1/groups/icons?groupIds={group_id}&size=150x150&format=Png&isCircular=false"
        data, _ = await self.get_json(session, url)
        try:
            items = data.get("data", []) if data else []
            if items and items[0].get("state") == "Completed":
                return str(items[0].get("imageUrl", ""))
        except Exception:
            pass
        return ""


def is_claimable(details: dict | None, min_members: int = 1) -> bool:
    """True when a public Roblox group has NO owner, allows public entry, and is unlocked."""
    if not details or not details.get("id"):
        return False
    return (
        details.get("owner") is None
        and bool(details.get("publicEntryAllowed"))
        and not bool(details.get("isLocked", False))
        and int(details.get("memberCount", 0)) >= min_members
    )


# =====================================================================
# 4. DISCORD ALERT CARDS & SCAN LOGS
# =====================================================================
class GroupLinkView(discord.ui.View):
    """Clickable button to inspect & manually claim the unowned group on Roblox."""

    def __init__(self, group_id: int):
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Open & Claim on Roblox",
                style=discord.ButtonStyle.link,
                emoji="🔗",
                url=f"https://www.roblox.com/groups/{group_id}",
            )
        )


async def send_log_entry(guild: discord.Guild, title: str, desc: str, color: discord.Color = discord.Color.blurple()) -> None:
    """Posts structured 6-Gate telemetry & scan logs into the Logs channel."""
    ch = guild.get_channel(gcfg(guild.id).get("log_ch", 0))
    if not ch:
        return
    emb = discord.Embed(title=title, description=desc[:3500], color=color, timestamp=discord.utils.utcnow())
    try:
        await ch.send(embed=emb)
    except Exception:
        pass


async def post_claimable_alert(
    guild: discord.Guild,
    details: dict,
    source_label: str,
    division_badge: str,
    icon_url: str = "",
    fallback_ch: discord.TextChannel = None,
) -> bool:
    """Posts an instant claimable group alert card into the Alerts channel."""
    c = gcfg(guild.id)
    ch = guild.get_channel(c.get("alert_ch", 0)) or fallback_ch
    if not ch:
        return False

    gid = int(details["id"])
    name = str(details.get("name", f"Group {gid}"))
    members = int(details.get("memberCount", 0))
    desc = (details.get("description") or "*No description*").strip()
    ping = f"<@&{c['ping_role']}> " if c.get("ping_role") else ""

    emb = discord.Embed(
        title=f"🪖 CLAIMABLE GROUP FOUND — {name}"[:250],
        description=(
            f"🆔 **Group ID:** `{gid}`\n"
            f"🎖️ **Division Type:** `{division_badge}`\n"
            f"⚡ **Found By:** `{source_label}`\n"
            f"👥 **Members:** `{members:,}`\n"
            f"🔓 **Owner:** `None (Unowned)` • **Entry:** `Public & Unlocked`\n\n"
            f"📝 **Description:**\n> {desc[:320]}"
        ),
        color=discord.Color.brand_green(),
        timestamp=discord.utils.utcnow(),
    )
    if icon_url:
        emb.set_thumbnail(url=icon_url)
    emb.set_footer(text=f"Group ID: {gid} • 6-Gate Turbo Finder • Tap below to open on Roblox")

    try:
        await ch.send(
            content=f"{ping}🚨 **CLAIMABLE HIT!** `{division_badge}` (`{members:,}` members)",
            embed=emb,
            view=GroupLinkView(gid),
        )
        return True
    except Exception:
        return False


# =====================================================================
# 5. THE 6-GATE TURBO PARALLEL ENGINE
# =====================================================================
class SixGateEngine:
    """Runs 6 specialized parallel gates simultaneously for high-speed discovery."""

    def __init__(self, guild: discord.Guild):
        self.guild = guild
        self.client = TurboRobloxClient()
        self.running = False
        self.tasks: list[asyncio.Task] = []
        self.started_at = time.time()
        self.checked_count = 0
        self.unowned_spotted = 0
        self.claimable_found = 0
        self.gate_state: dict[str, str] = {f"Gate {n}": "Idle" for n in range(1, 7)}
        # Async queues connecting Gates 1-5 -> Gate 6 (Verification & Ally Spider)
        self.verify_q: asyncio.Queue[tuple[int, str, str]] = asyncio.Queue(maxsize=300)
        self.ally_q: asyncio.Queue[int] = asyncio.Queue(maxsize=200)
        self._inflight_ids: set[int] = set()

    def speed_per_min(self) -> float:
        mins = max(0.1, (time.time() - self.started_at) / 60.0)
        return self.checked_count / mins

    def _is_seen(self, gid: int) -> bool:
        return gid in self._inflight_ids or gid in gcfg(self.guild.id).get("seen_ids", [])

    def _queue_candidate(self, gid: int, source: str, pre_badge: str) -> None:
        if gid <= 0 or self._is_seen(gid):
            return
        self._inflight_ids.add(gid)
        try:
            self.verify_q.put_nowait((gid, source, pre_badge))
        except asyncio.QueueFull:
            self._inflight_ids.discard(gid)

    def _queue_ally_root(self, gid: int) -> None:
        if gid > 0 and not self.ally_q.full():
            try:
                self.ally_q.put_nowait(gid)
            except asyncio.QueueFull:
                pass

    async def _search_gate(self, session: aiohttp.ClientSession, gate_name: str, slice_idx: int) -> None:
        """Gates 1 & 2: Deep multi-page search across Military Division tags (100 groups/page)."""
        while self.running:
            c = gcfg(self.guild.id)
            all_tags = c.get("tags", []) or list(DEFAULT_TAGS)
            my_tags = [t for idx, t in enumerate(all_tags) if idx % 2 == slice_idx]
            if not my_tags:
                my_tags = all_tags

            only_divs = bool(c.get("only_divisions", True))
            min_m = int(c.get("min_members", 1))

            for tag in my_tags:
                if not self.running:
                    break
                cursor = ""
                # Dig up to 4 pages deep (pages 2-4 hold far more abandoned unowned groups!)
                for page in range(1, 5):
                    if not self.running:
                        break
                    self.gate_state[gate_name] = f"Searching '{tag}' (p.{page})"
                    items, cursor = await self.client.search_groups_page(session, tag, cursor=cursor, limit=100)
                    if not items:
                        break

                    # Filter public groups, then batch-check owner status 100 at a time via /v2/groups!
                    public_ids = []
                    meta_by_id: dict[int, dict] = {}
                    for it in items:
                        gid = int(it.get("id", 0))
                        if not gid or not it.get("publicEntryAllowed"):
                            continue
                        if int(it.get("memberCount", 0)) < min_m:
                            continue
                        badge = detect_division_type(it.get("name", ""), it.get("description", ""))
                        if badge:
                            # Also feed live military groups into Gate 6's ally spider!
                            self._queue_ally_root(gid)
                        if only_divs and not badge:
                            continue
                        public_ids.append(gid)
                        meta_by_id[gid] = {"badge": badge or "Military Group"}

                    self.checked_count += len(items)
                    if public_ids:
                        v2_rows = await self.client.batch_get_groups(session, public_ids[:100])
                        for row in v2_rows:
                            gid = int(row.get("id", 0))
                            if row.get("owner") is None:
                                self.unowned_spotted += 1
                                b = meta_by_id.get(gid, {}).get("badge") or detect_division_type(row.get("name", ""), row.get("description", "")) or "Military Group"
                                self._queue_candidate(gid, f"{gate_name} ('{tag}' p.{page})", b)

                    if not cursor:
                        break
                    await asyncio.sleep(0.45)
                await asyncio.sleep(0.35)
            await asyncio.sleep(2.0)

    async def _id_batch_gate(self, session: aiohttp.ClientSession, gate_name: str, range_idx: int) -> None:
        """Gates 3, 4 & 5: High-speed 100-Group Batch ID Sweepers across legacy Roblox ID ranges."""
        lo, hi = ID_SWEEP_RANGES[range_idx % len(ID_SWEEP_RANGES)]
        while self.running:
            c = gcfg(self.guild.id)
            only_divs = bool(c.get("only_divisions", True))

            # Pick a random starting point & sweep 10 consecutive batches (1,000 groups per burst)
            base = random.randint(lo, max(lo, hi - 1000))
            for step
