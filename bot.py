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
            for step in range(10):
                if not self.running:
                    break
                start_id = base + (step * 100)
                batch_ids = list(range(start_id, start_id + 100))
                self.gate_state[gate_name] = f"Batch IDs {start_id:,}–{start_id+99:,}"

                rows = await self.client.batch_get_groups(session, batch_ids)
                self.checked_count += len(batch_ids)

                for row in rows:
                    gid = int(row.get("id", 0))
                    if not gid:
                        continue
                    badge = detect_division_type(row.get("name", ""), row.get("description", ""))
                    if row.get("owner") is None:
                        if only_divs and not badge:
                            continue
                        self.unowned_spotted += 1
                        self._queue_candidate(gid, f"{gate_name} (ID Batch)", badge or "Open Unowned Group")
                    elif badge and random.random() < 0.08:
                        # Occasionally spider allies of active military groups discovered in ID sweeps
                        self._queue_ally_root(gid)

                await asyncio.sleep(0.40)

    async def _verify_and_ally_gate(self, session: aiohttp.ClientSession) -> None:
        """Gate 6: Confirms unowned candidates via /v1/groups, spiders allies & fires instant Discord alerts."""
        gate_name = "Gate 6"
        for wg in gcfg(self.guild.id).get("watch_groups", []):
            self._queue_ally_root(int(wg))

        while self.running:
            c = gcfg(self.guild.id)
            min_m = int(c.get("min_members", 1))
            only_divs = bool(c.get("only_divisions", True))

            # Priority 1: Confirm and alert unowned candidates immediately
            if not self.verify_q.empty():
                gid, source, pre_badge = await self.verify_q.get()
                self.gate_state[gate_name] = f"Verifying Group {gid}"
                details = await self.client.get_group_v1(session, gid)
                if is_claimable(details, min_m):
                    badge = detect_division_type(details.get("name", ""), details.get("description", "")) or pre_badge
                    if not only_divs or badge:
                        icon = await self.client.get_icon(session, gid)
                        posted = await post_claimable_alert(
                            self.guild,
                            details,
                            source,
                            badge or "Claimable Group",
                            icon,
                        )
                        if posted:
                            self.claimable_found += 1
                            c["total_found"] = int(c.get("total_found", 0)) + 1
                            seen = c.setdefault("seen_ids", [])
                            if gid not in seen:
                                seen.append(gid)
                            c["seen_ids"] = seen[-1200:]
                            c["total_checked"] = int(c.get("total_checked", 0)) + self.checked_count
                            save_db()
                self._inflight_ids.discard(gid)
                await asyncio.sleep(0.30)
                continue

            # Priority 2: Spider allied divisions of military groups when verify queue is clear
            if not self.ally_q.empty():
                root_id = await self.ally_q.get()
                self.gate_state[gate_name] = f"Spidering Allies of {root_id}"
                allies = await self.client.get_allies(session, root_id)
                ally_ids = [int(a.get("id", 0)) for a in allies if a.get("id")]
                if ally_ids:
                    rows = await self.client.batch_get_groups(session, ally_ids[:100])
                    self.checked_count += len(rows)
                    for row in rows:
                        agid = int(row.get("id", 0))
                        if row.get("owner") is None:
                            self.unowned_spotted += 1
                            ab = detect_division_type(row.get("name", ""), row.get("description", "")) or "Allied Military Division"
                            self._queue_candidate(agid, f"Gate 6 (Ally of {root_id})", ab)
                await asyncio.sleep(0.50)
                continue

            self.gate_state[gate_name] = "Standing by for candidates..."
            await asyncio.sleep(1.0)

    async def _telemetry_loop(self) -> None:
        """Logs a compact 6-Gate progress pulse to the Logs channel every 15 minutes."""
        while self.running:
            await asyncio.sleep(900)
            if not self.running:
                break
            c = gcfg(self.guild.id)
            c["total_checked"] = max(int(c.get("total_checked", 0)), self.checked_count)
            save_db()
            mins = int((time.time() - self.started_at) // 60)
            await send_log_entry(
                self.guild,
                "⚡ 6-Gate Turbo Heartbeat",
                (
                    f"⏱️ **Uptime:** `{mins}m` • 🚀 **Speed:** `{self.speed_per_min():,.0f} groups/min`\n"
                    f"🔎 **Checked This Session:** `{self.checked_count:,}` • 🔓 **Unowned Spotted:** `{self.unowned_spotted:,}`\n"
                    f"🪖 **Claimable Alerted:** `{self.claimable_found}` • ⏳ **429 Backoffs:** `{self.client.rate_hits}`"
                ),
                discord.Color.teal(),
            )

    async def run(self) -> None:
        """Starts all 6 Gates + Telemetry concurrently inside a shared HTTP session."""
        self.running = True
        self.started_at = time.time()
        connector = aiohttp.TCPConnector(limit=12)
        async with aiohttp.ClientSession(connector=connector) as session:
            self.tasks = [
                asyncio.create_task(self._search_gate(session, "Gate 1", 0)),
                asyncio.create_task(self._search_gate(session, "Gate 2", 1)),
                asyncio.create_task(self._id_batch_gate(session, "Gate 3", 0)),
                asyncio.create_task(self._id_batch_gate(session, "Gate 4", 1)),
                asyncio.create_task(self._id_batch_gate(session, "Gate 5", 2)),
                asyncio.create_task(self._verify_and_ally_gate(session)),
                asyncio.create_task(self._telemetry_loop()),
            ]
            try:
                await asyncio.gather(*self.tasks)
            except asyncio.CancelledError:
                pass
            finally:
                self.running = False
                for t in self.tasks:
                    if not t.done():
                        t.cancel()

    def stop(self) -> None:
        self.running = False
        for t in self.tasks:
            if not t.done():
                t.cancel()


# =====================================================================
# 6. ONE-SHOT DIVISION SCAN & BOT CORE
# =====================================================================
async def run_division_scan(guild: discord.Guild, main_group_id: int, fallback_ch: discord.TextChannel = None) -> dict:
    """Fast batch check of ALL allied divisions of a main Roblox Group ID."""
    c = gcfg(guild.id)
    min_m = int(c.get("min_members", 1))
    seen = set(c.get("seen_ids", []))
    found_list: list[str] = []
    client = TurboRobloxClient()

    async with aiohttp.ClientSession() as session:
        allies = await client.get_allies(session, main_group_id)
        ally_ids = [int(a.get("id", 0)) for a in allies if a.get("id")]
        v2_rows = await client.batch_get_groups(session, ally_ids[:100])
        for row in v2_rows:
            if row.get("owner") is not None:
                continue
            gid = int(row.get("id", 0))
            details = await client.get_group_v1(session, gid)
            if is_claimable(details, min_m):
                div_badge = detect_division_type(details.get("name", ""), details.get("description", "")) or "Allied Division"
                icon = await client.get_icon(session, gid)
                posted = await post_claimable_alert(
                    guild,
                    details,
                    f"Division Scan of {main_group_id}",
                    div_badge,
                    icon,
                    fallback_ch,
                )
                if posted:
                    seen.add(gid)
                    c["total_found"] = int(c.get("total_found", 0)) + 1
                    found_list.append(f"`{details['name']}` — {div_badge} (`{gid}` • `{details.get('memberCount', 0)}` members)")

    c["seen_ids"] = list(seen)[-1200:]
    save_db()

    log_txt = (
        f"🏛️ **Main Group Checked:** `{main_group_id}`\n"
        f"🤝 **Allied Divisions Checked:** `{len(allies)}`\n"
        f"🪖 **Claimable Divisions Found:** `{len(found_list)}`"
        + ("\n\n**Matches:**\n" + "\n".join(f"• {x}" for x in found_list[:15]) if found_list else "")
    )
    await send_log_entry(
        guild,
        f"🦅 Division Allies Scan — Group {main_group_id}",
        log_txt,
        discord.Color.brand_green() if found_list else discord.Color.gold(),
    )
    return {"allies": len(allies), "found": len(found_list)}


class GroupFinderBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self._synced = False
        self.engines: dict[int, SixGateEngine] = {}
        self.engine_tasks: dict[int, asyncio.Task] = {}

    async def setup_hook(self):
        if not self._synced:
            try:
                await self.tree.sync()
                self._synced = True
            except Exception as e:
                print(f"Sync notice: {e}")

    def start_guild_gates(self, guild: discord.Guild) -> bool:
        if guild.id in self.engines and self.engines[guild.id].running:
            return False
        eng = SixGateEngine(guild)
        self.engines[guild.id] = eng
        self.engine_tasks[guild.id] = asyncio.create_task(eng.run())
        return True

    def stop_guild_gates(self, guild_id: int) -> bool:
        eng = self.engines.pop(guild_id, None)
        task = self.engine_tasks.pop(guild_id, None)
        if eng:
            eng.stop()
        if task and not task.done():
            task.cancel()
        return bool(eng)

    async def on_ready(self):
        global BOT_STATUS
        BOT_STATUS = f"ONLINE as {self.user}"
        print(f"✅ Roblox 6-Gate Military Division Finder ONLINE as {self.user}")
        for gid_str, c in list(DB.items()):
            if c.get("gates_enabled") and c.get("alert_ch"):
                g = self.get_guild(int(gid_str))
                if g:
                    self.start_guild_gates(g)
        try:
            await self.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="6-Gate Division Radar ⚡"))
        except Exception:
            pass


# =====================================================================
# 7. SLASH COMMANDS
# =====================================================================
def reg_cmds(bot: GroupFinderBot):
    @bot.tree.command(name="finder_setup", description="Set Alerts Channel, Logs Channel, Ping Role, Min Members & Division Filter")
    async def s_setup(
        i: discord.Interaction,
        alerts_channel: discord.TextChannel,
        logs_channel: discord.TextChannel,
        ping_role: discord.Role = None,
        min_members: int = 1,
        only_military_divisions: bool = True,
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c.update({
            "alert_ch": alerts_channel.id,
            "log_ch": logs_channel.id,
            "ping_role": ping_role.id if ping_role else 0,
            "min_members": max(0, min_members),
            "only_divisions": only_military_divisions,
        })
        save_db()
        await i.response.send_message(
            f"✅ **6-Gate Military Division Finder Configured!**\n"
            f"🚨 **Alerts Channel:** {alerts_channel.mention}\n"
            f"📜 **Logs Channel:** {logs_channel.mention}\n"
            f"🔔 **Ping Role:** {ping_role.mention if ping_role else '*None*'}\n"
            f"🎖️ **Strict Military Divisions Only:** `{'ON 🟢' if only_military_divisions else 'OFF 🔴'}` • 👥 **Min Members:** `{c['min_members']}`\n\n"
            f"👉 Run **`/start_6gates`** to launch all **6 Turbo Gates** or **`/scan_divisions group_id:35341277`**!",
            ephemeral=True,
        )

    @bot.tree.command(name="start_6gates", description="Launch ALL 6 Parallel Turbo Gates (Deep Search + 100-ID Batch Sweepers + Ally Spider)!")
    async def s_start6(i: discord.Interaction):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        if not c.get("alert_ch"):
            return await i.response.send_message("⚠️ Run `/finder_setup` first so the bot knows where to post alerts!", ephemeral=True)
        c["gates_enabled"] = True
        save_db()
        started = bot.start_guild_gates(i.guild)
        if not started:
            return await i.response.send_message("⚡ **All 6 Gates are ALREADY running!** Use `/gates_status` to check live speed.", ephemeral=True)
        await send_log_entry(i.guild, "⚡ 6-Gate Turbo Engine STARTED", f"Launched by {i.user.mention} • Division Filter: `{'ON 🟢' if c.get('only_divisions', True) else 'OFF 🔴'}`", discord.Color.brand_green())
        await i.response.send_message(
            "⚡ **6-GATE TURBO ENGINE LAUNCHED!**\n"
            "• **Gate 1 & Gate 2:** Deep Multi-Page Military Division & Tag Search (`100 groups/page`)\n"
            "• **Gate 3, Gate 4 & Gate 5:** 100-Group Batch Legacy ID Sweepers (`/v2/groups`)\n"
            "• **Gate 6:** Live Verification, Ally/Division Spider & Instant Discord Alerts\n\n"
            "📊 Use **`/gates_status`** anytime to watch live speed (groups/min) and hits!",
            ephemeral=True,
        )

    @bot.tree.command(name="stop_6gates", description="Stop all 6 Turbo Gates")
    async def s_stop6(i: discord.Interaction):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        gcfg(i.guild.id)["gates_enabled"] = False
        save_db()
        stopped = bot.stop_guild_gates(i.guild.id)
        await i.response.send_message("🛑 **All 6 Turbo Gates stopped.**" if stopped else "ℹ️ 6-Gate Engine was not running.", ephemeral=True)

    @bot.tree.command(name="gates_status", description="Live dashboard showing speed (groups/min), Gate 1-6 activity & claimable hits")
    async def s_gstat(i: discord.Interaction):
        c = gcfg(i.guild.id)
        eng = bot.engines.get(i.guild.id)
        if not eng or not eng.running:
            return await i.response.send_message(
                f"🔴 **6-Gate Engine is OFF.**\nLifetime Found: **`{c.get('total_found', 0)}`** • Run **`/start_6gates`** to start hunting!",
                ephemeral=True,
            )
        mins = int((time.time() - eng.started_at) // 60)
        lines = [f"• **{gname}:** `{state}`" for gname, state in eng.gate_state.items()]
        emb = discord.Embed(
            title="⚡ 6-GATE TURBO FINDER — LIVE STATUS",
            description=(
                f"🟢 **Status:** `RUNNING ({mins}m)` • 🚀 **Speed:** **`{eng.speed_per_min():,.0f} groups/min`**\n"
                f"🔎 **Checked This Session:** `{eng.checked_count:,}` • 🔓 **Unowned Spotted:** `{eng.unowned_spotted:,}`\n"
                f"🪖 **Claimable Alerted:** **`{eng.claimable_found}`** *(Lifetime: `{c.get('total_found', 0)}`)*\n"
                f"🎖️ **Division-Only Filter:** `{'ON 🟢' if c.get('only_divisions', True) else 'OFF 🔴'}` • ⏳ **429 Backoffs:** `{eng.client.rate_hits}`\n\n"
                + "\n".join(lines)
            ),
            color=discord.Color.brand_green(),
            timestamp=discord.utils.utcnow(),
        )
        await i.response.send_message(embed=emb, ephemeral=True)

    @bot.tree.command(name="load_military_divisions", description="Load all 20 Military Division searches (Military Police, Combat Team, Special Forces, etc.)!")
    async def s_load_divs(i: discord.Interaction, acronym_prefix: str = ""):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        pfx = acronym_prefix.strip()
        added = []
        for div_name in MILITARY_DIVISION_TAGS:
            query = f"{pfx} {div_name}".strip() if pfx else div_name
            if query not in c["tags"] and len(c["tags"]) < MAX_TAGS:
                c["tags"].append(query)
                added.append(query)
        c["only_divisions"] = True
        save_db()
        await i.response.send_message(
            f"🪖 **Loaded `{len(added)}` Military Division searches** (`{len(c['tags'])}/{MAX_TAGS}` active):\n"
            + ", ".join(f"`{x}`" for x in added[:20]),
            ephemeral=True,
        )

    @bot.tree.command(name="toggle_division_filter", description="ON = Military Divisions Only | OFF = ANY Claimable Group (Fastest Hits!)")
    async def s_divfilter(i: discord.Interaction, only_military_divisions: bool):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        gcfg(i.guild.id)["only_divisions"] = only_military_divisions
        save_db()
        await i.response.send_message(
            "🎖️ **Strict Military Division Filter:** "
            + ("**ON 🟢** *(Alerts only Military Divisions)*" if only_military_divisions else "**OFF 🔴** *(Alerts ANY claimable Roblox group — fastest hits!)*"),
            ephemeral=True,
        )

    @bot.tree.command(name="add_tag_pack", description="Auto-add military styles ([TAG], TAG |, |TAG|, TAG Military Police, TAG Special Forces, etc.)!")
    async def s_pack(i: discord.Interaction, acronym: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        variants = generate_tag_variants(acronym)
        if not variants:
            return await i.response.send_message("❌ Enter a valid tag like `JBA`, `BA`, or `USAR`.", ephemeral=True)
        c = gcfg(i.guild.id)
        added = []
        for v in variants:
            if v not in c["tags"] and len(c["tags"]) < MAX_TAGS:
                c["tags"].append(v)
                added.append(v)
        save_db()
        await i.response.send_message(
            f"✅ Added **`{len(added)}`** tag styles for **`{acronym.upper()}`**:\n" + ", ".join(f"`{x}`" for x in added),
            ephemeral=True,
        )

    @bot.tree.command(name="add_tag", description="Add a single custom search tag (e.g. Military Police, Combat Team, [JBA])")
    async def s_addt(i: discord.Interaction, tag: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        clean = tag.strip()[:40]
        c = gcfg(i.guild.id)
        if len(c["tags"]) >= MAX_TAGS:
            return await i.response.send_message(f"⚠️ Max `{MAX_TAGS}` tags reached! Use `/remove_tag` first.", ephemeral=True)
        if clean not in c["tags"]:
            c["tags"].append(clean)
            save_db()
        await i.response.send_message(f"✅ Added tag **`{clean}`** (`{len(c['tags'])}/{MAX_TAGS}`).", ephemeral=True)

    @bot.tree.command(name="remove_tag", description="Remove a search tag (or type ALL to clear all tags)")
    async def s_remt(i: discord.Interaction, tag: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        if tag.strip().upper() == "ALL":
            c["tags"] = []
            save_db()
            return await i.response.send_message("🗑️ Cleared all search tags.", ephemeral=True)
        before = len(c["tags"])
        c["tags"] = [x for x in c["tags"] if x.lower() != tag.strip().lower()]
        save_db()
        if len(c["tags"]) == before:
            return await i.response.send_message(f"❌ Tag `{tag}` not found.", ephemeral=True)
        await i.response.send_message(f"🗑️ Removed tag **`{tag}`**.", ephemeral=True)

    @bot.tree.command(name="list_tags", description="View all active search tags & settings")
    async def s_list(i: discord.Interaction):
        c = gcfg(i.guild.id)
        tags_str = ", ".join(f"`{t}`" for t in c["tags"]) or "*None — use /load_military_divisions!*"
        emb = discord.Embed(
            title="🏷️ Active 6-Gate Finder Tags",
            description=(
                f"⚡ **6-Gate Engine:** `{'RUNNING 🟢' if c.get('gates_enabled') else 'OFF 🔴'}`\n"
                f"🎖️ **Division-Only Filter:** `{'ON 🟢' if c.get('only_divisions', True) else 'OFF 🔴'}` • 👥 **Min Members:** `{c['min_members']}`\n\n"
                f"**Active Tags (`{len(c['tags'])}/{MAX_TAGS}`):**\n{tags_str[:1800]}"
            ),
            color=discord.Color.blurple(),
        )
        await i.response.send_message(embed=emb, ephemeral=True)

    @bot.tree.command(name="scan_divisions", description="Instantly batch-check ALL allied divisions of a main Roblox Group ID!")
    async def s_divs(i: discord.Interaction, group_id: int):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        if group_id not in c.setdefault("watch_groups", []):
            c["watch_groups"].append(group_id)
            save_db()
        await i.response.send_message(f"🦅 **Batch-scanning all allied divisions of Group `{group_id}`...**", ephemeral=True)
        res = await run_division_scan(i.guild, group_id, fallback_ch=i.channel)
        await i.followup.send(
            f"✅ **Division Scan Complete for `{group_id}`!** Checked **`{res['allies']}`** allied divisions — Found **`{res['found']}`** claimable!",
            ephemeral=True,
        )

    @bot.tree.command(name="check_group", description="Check whether any single Roblox Group ID is currently claimable")
    async def s_chk(i: discord.Interaction, group_id: int):
        await i.response.defer(ephemeral=True)
        client = TurboRobloxClient()
        async with aiohttp.ClientSession() as session:
            details = await client.get_group_v1(session, group_id)
            if not details or not details.get("id"):
                return await i.followup.send(f"❌ Group `{group_id}` not found.", ephemeral=True)
            icon = await client.get_icon(session, group_id)
        owner = details.get("owner")
        owner_str = f"`{owner.get('username')}`" if isinstance(owner, dict) else "`None (Unowned)`"
        claim = is_claimable(details, 0)
        div = detect_division_type(details.get("name", ""), details.get("description", "")) or "General Group"
        emb = discord.Embed(
            title=f"{'🟢 CLAIMABLE' if claim else '🔴 NOT CLAIMABLE'} — {details.get('name')}",
            description=(
                f"🆔 **ID:** `{group_id}` • 🎖️ **Type:** `{div}` • 👥 **Members:** `{details.get('memberCount', 0):,}`\n"
                f"👑 **Owner:** {owner_str}\n"
                f"🚪 **Public Entry:** `{details.get('publicEntryAllowed')}` • 🔒 **Locked:** `{details.get('isLocked', False)}`"
            ),
            color=discord.Color.brand_green() if claim else discord.Color.red(),
        )
        if icon:
            emb.set_thumbnail(url=icon)
        await i.followup.send(embed=emb, view=GroupLinkView(group_id), ephemeral=True)


# =====================================================================
# 8. MAIN ENTRYPOINT (24/7 + 429 AUTO-RETRY)
# =====================================================================
async def main():
    global BOT_STATUS
    await run_web()
    asyncio.create_task(self_ping())
    if not TOKEN:
        BOT_STATUS = "MISSING BOT_TOKEN"
        print("❌ ERROR: Add BOT_TOKEN in Environment Variables!")
        while True:
            await asyncio.sleep(3600)
    w = 90
    while True:
        bot = GroupFinderBot()
        reg_cmds(bot)
        try:
            await bot.start(TOKEN)
            break
        except discord.HTTPException as e:
            await bot.close()
            if e.status == 429:
                BOT_STATUS = f"429 wait {w}s"
                await asyncio.sleep(w)
                w = min(w + 60, 300)
            else:
                await asyncio.sleep(60)
        except Exception as e:
            await bot.close()
            BOT_STATUS = f"Retry ({type(e).__name__})"
            await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
    
