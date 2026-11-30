# =====================================================================
# ROBLOX GROUP & DIVISION FINDER BOT (ORIGINAL CLEAN EDITION + FIXES)
# Fixed:
#   • 4-Layer Anti-Deactivated & Anti-Locked Verification (blocks
#     Roblox's newly deactivated groups, locked groups & ghost groups!)
#   • Alert-History Deduplication: Reads previously posted Group IDs
#     from your Alerts Channel on startup so it NEVER spams the same
#     group again & again—even after a host restart!
#   • Back to the clean original workflow: /finder_setup, /add_tag_pack,
#     /scan_divisions, /scan_now, /toggle_autoscan, /check_group
# Requirements: discord.py, aiohttp | Env Var: BOT_TOKEN
# =====================================================================
import asyncio
import json
import os
import re
import time
import urllib.parse
import aiohttp
from aiohttp import web
import discord
from discord.ext import commands, tasks

TOKEN = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
DB_FILE = "group_finder_clean_db.json"
START_TIME, BOT_STATUS = time.time(), "Starting..."
API_DELAY_SEC = 1.5

# Pre-loaded with explicit Military Divisions (Air Force/Air Forces, MP, SF, Combat Team, etc.) + Tags
DEFAULT_TAGS = [
    "Air Force", "Air Forces", "Aviation Corps", "Airborne Division",
    "Military Police", "Combat Team", "Special Forces", "Task Force",
    "Armored Division", "Infantry Regiment", "Marine Corps", "Naval Forces",
    "Royal Guard", "Honor Guard", "TRADOC", "Intelligence Corps",
    "Medical Corps", "Commando", "Paratroopers", "Rangers",
    "Artillery Regiment", "Reconnaissance",
    "[JBA]", "JBA |", "|JBA|",
]

# Strict Military Division keywords checked ONLY against the Group's NAME (case-insensitive, word-boundary)
# Generic words like "army", "armies", or "military" alone are intentionally excluded so groups like
# "Armies of Allegiance" are automatically skipped unless a real division is clearly stated in the name!
DIVISION_BADGES = [
    ("✈️ Air Force / Aviation", ("air force", "air forces", "aviation", "air corps", "airborne", "air division", "air wing", "fighter wing", "paratroop", "paratroopers", "squadron")),
    ("🚔 Military Police", ("military police", "provost", "gendarmerie", "security forces", "base security", "internal security", "mp corps", "mp division")),
    ("⚔️ Combat Team", ("combat team", "combat unit", "combat group", "assault team", "strike team", "tactical response", "shock troops", "qrf")),
    ("🦅 Special Forces", ("special forces", "special operations", "spec ops", "special air service", "commando", "commandos", "task force", "delta force", "navy seals", "spetsnaz", "raiders", "black ops", "tier 1", "jtf")),
    ("🛡️ Armored / Artillery", ("armored", "armoured", "tank division", "tank corps", "tank battalion", "cavalry", "mechanized", "artillery", "panzer", "heavy weapons")),
    ("🪖 Infantry / Rangers", ("infantry", "rifles", "rangers", "grenadier", "fusiliers", "rifle regiment", "infantry division", "infantry regiment", "infantry battalion", "infantry brigade")),
    ("⚓ Navy / Marine Corps", ("marine corps", "marines", "naval forces", "naval corps", "navy", "coast guard", "amphibious", "fleet command")),
    ("👑 Royal / Honor Guard", ("royal guard", "honor guard", "honour guard", "palace guard", "presidential guard", "imperial guard", "guards division", "elite guard")),
    ("📚 TRADOC / Academy", ("tradoc", "training command", "training & doctrine", "training and doctrine", "military academy", "officer academy", "basic training", "drill instructor")),
    ("🕵️ Intelligence / Recon", ("intelligence", "intel corps", "reconnaissance", "recon division", "recon unit", "sniper", "marksman", "cyber command")),
    ("🩺 Medical / Engineering", ("medical corps", "combat medic", "field hospital", "medical division", "logistics", "engineering corps", "combat engineers", "signals corps")),
]

DEACTIVATED_STRINGS = (
    "this group is deactivated",
    "this community is deactivated",
    "community has been deactivated",
    "group has been deactivated",
    "this group is locked",
    "this community is locked",
    "page cannot be found",
)


# =====================================================================
# 1. PERSISTENT STORAGE & TAG HELPERS
# =====================================================================
def load_db() -> dict:
    try:
        return json.load(open(DB_FILE, encoding="utf-8")) if os.path.exists(DB_FILE) else {}
    except Exception:
        return {}


def save_db() -> None:
    try:
        json.dump(DB, open(DB_FILE, "w", encoding="utf-8"), indent=2)
    except Exception:
        pass


DB = load_db()


def gcfg(gid: int) -> dict:
    return DB.setdefault(
        str(gid),
        {
            "alert_ch": 0, "log_ch": 0, "ping_role": 0,
            "min_members": 1, "only_divisions": True, "autoscan": False,
            "tags": list(DEFAULT_TAGS), "seen_ids": [],
            "total_found": 0, "total_scans": 0,
        },
    )


def detect_division(name: str) -> tuple[str | None, str | None]:
    """
    Strictly checks the Roblox Group NAME (case-insensitive) for a clearly stated Military Division
    (e.g., 'Air Force', 'Air Forces', 'air force', 'Military Police', 'Special Forces', 'Combat Team').
    Returns (DivisionBadge, ExactMatchedPhrase) or (None, None) if no real division is in the name.
    """
    raw_name = (name or "").strip()
    if not raw_name:
        return None, None
    for badge, kws in DIVISION_BADGES:
        for kw in kws:
            m = re.search(rf"\b{re.escape(kw)}\b", raw_name, re.IGNORECASE)
            if m:
                return badge, m.group(0)
    return None, None


def make_tag_pack(base: str) -> list[str]:
    t = base.strip().strip("[]|()-{} ")
    if not t:
        return []
    return [f"[{t}]", f"{t} |", f"|{t}|", f"| {t} |", f"({t})", f"{t} -", f"{{{t}}}", f"• {t} •"]


# =====================================================================
# 2. 24/7 RENDER KEEP-ALIVE WEB SERVER
# =====================================================================
async def run_web():
    app = web.Application()
    fn = lambda r: web.Response(text=f"Roblox Group Finder | Up:{int((time.time()-START_TIME)//60)}m | {BOT_STATUS}")
    app.router.add_get("/", fn)
    app.router.add_get("/health", fn)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()


async def self_ping():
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
# 3. 4-LAYER ANTI-DEACTIVATED ROBLOX VERIFICATION ENGINE
# =====================================================================
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GroupMonitor/2.0)", "Accept": "application/json"}


async def fetch_json(session: aiohttp.ClientSession, url: str) -> tuple[dict | None, int]:
    try:
        async with session.get(url, headers=HEADERS, timeout=10) as r:
            if r.status == 200:
                return await r.json(), 200
            if r.status == 429:
                await asyncio.sleep(8)
                return None, 429
            return None, r.status
    except Exception:
        return None, 0


async def verify_truly_claimable(session: aiohttp.ClientSession, gid: int, min_members: int = 1) -> tuple[bool, str, dict | None]:
    """
    Runs 4 strict live checks to reject DEACTIVATED, LOCKED, OWNED, or PRIVATE groups:
      1. /v1/groups/{id} metadata (owner, publicEntryAllowed, isLocked, deactivation flags)
      2. /v1/groups/{id}/roles (deactivated/locked groups fail or have invalid roles)
      3. /v1/groups/{id}/users (verifies group is live & active, not wiped/deactivated)
      4. Live Roblox community page check (blocks 'This group/community is deactivated')
    """
    # Layer 1: Core Group Info
    details, st = await fetch_json(session, f"https://groups.roblox.com/v1/groups/{gid}")
    if st != 200 or not details or details.get("errors") or not details.get("id"):
        return False, f"Unavailable / Error ({st})", None

    if details.get("owner") is not None:
        return False, "Already Owned", details
    if not details.get("publicEntryAllowed"):
        return False, "Private / Manual Approval", details

    # Catch locked or newly deactivated JSON flags
    for bad_key in ("isLocked", "isDeactivated", "deactivated", "isDisabled", "isDeleted", "isClosed", "isArchived", "isBuildersClubOnly"):
        if details.get(bad_key):
            return False, f"Deactivated / Locked ({bad_key})", details

    status_val = str(details.get("status") or "").lower()
    if status_val in ("deactivated", "locked", "deleted", "disabled", "inactive", "closed"):
        return False, f"Status: {status_val}", details

    name_low = str(details.get("name") or "").strip().lower()
    desc_low = str(details.get("description") or "").strip().lower()
    if not name_low or "content deleted" in name_low or any(x in desc_low for x in DEACTIVATED_STRINGS):
        return False, "Deleted / Deactivated", details

    if int(details.get("memberCount", 0)) < min_members:
        return False, f"Below min members ({details.get('memberCount', 0)})", details

    # Layer 2: Roles Endpoint Check (deactivated/locked groups return error or <2 roles)
    roles_data, r_st = await fetch_json(session, f"https://groups.roblox.com/v1/groups/{gid}/roles")
    if r_st != 200 or not roles_data or roles_data.get("errors") or len(roles_data.get("roles", [])) < 2:
        return False, "Deactivated / Locked (Roles Blocked)", details

    # Layer 3: Active Members Endpoint Check (rejects ghost/deactivated communities)
    users_data, u_st = await fetch_json(session, f"https://groups.roblox.com/v1/groups/{gid}/users?limit=10")
    if u_st != 200 or not users_data or users_data.get("errors"):
        return False, "Deactivated / Locked (Members Blocked)", details
    if min_members >= 1 and len(users_data.get("data", [])) == 0:
        return False, "Deactivated / Empty Ghost Group", details

    # Layer 4: Live Roblox Community Page Deactivation Check
    try:
        async with session.get(
            f"https://www.roblox.com/communities/{gid}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0"},
            timeout=10,
            allow_redirects=True,
        ) as page:
            if page.status in (404, 410):
                return False, "Deactivated / Deleted Page", details
            if page.status == 200:
                body = (await page.text()).lower()
                if any(marker in body for marker in DEACTIVATED_STRINGS):
                    return False, "Deactivated Community", details
    except Exception:
        pass

    return True, "Claimable", details


async def get_group_icon(session: aiohttp.ClientSession, gid: int) -> str:
    data, _ = await fetch_json(session, f"https://thumbnails.roblox.com/v1/groups/icons?groupIds={gid}&size=150x150&format=Png&isCircular=false")
    try:
        items = data.get("data", []) if data else []
        if items and items[0].get("state") == "Completed":
            return str(items[0].get("imageUrl", ""))
    except Exception:
        pass
    return ""


async def sync_seen_from_alerts(guild: discord.Guild) -> set[int]:
    """Reads already-posted Group IDs from the Alerts Channel so restarts NEVER resend duplicates."""
    c = gcfg(guild.id)
    seen = set(int(x) for x in c.get("seen_ids", []))
    ch = guild.get_channel(c.get("alert_ch", 0))
    if ch:
        try:
            async for msg in ch.history(limit=100):
                for emb in msg.embeds:
                    for txt in (emb.description or "", (emb.footer.text if emb.footer else "") or ""):
                        for m in re.findall(r"Group ID:\s*`?(\d+)`?", txt):
                            seen.add(int(m))
        except Exception:
            pass
    c["seen_ids"] = list(seen)[-2000:]
    save_db()
    return seen


# =====================================================================
# 4. DISCORD ALERTS, LOGS & CLEAN SCANNER (ORIGINAL WORKFLOW)
# =====================================================================
class GroupLinkView(discord.ui.View):
    def __init__(self, gid: int):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Open Group on Roblox", style=discord.ButtonStyle.link, emoji="🔗", url=f"https://www.roblox.com/communities/{gid}"))


async def send_log(guild: discord.Guild, title: str, desc: str, col: discord.Color = discord.Color.blurple()) -> None:
    ch = guild.get_channel(gcfg(guild.id).get("log_ch", 0))
    if not ch:
        return
    try:
        await ch.send(embed=discord.Embed(title=title, description=desc[:3500], color=col, timestamp=discord.utils.utcnow()))
    except Exception:
        pass


async def post_alert(guild: discord.Guild, details: dict, source: str, badge: str, icon: str = "", fallback_ch=None) -> bool:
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
        title=f"🪖 VERIFIED CLAIMABLE DIVISION — {name}"[:250],
        description=(
            f"🆔 **Group ID:** `{gid}`\n"
            f"🎖️ **Division:** `{badge}`\n"
            f"🏷️ **Search Tag / Source:** `{source}`\n"
            f"👥 **Active Members:** `{members:,}`\n"
            f"✅ **Verified Live:** Active, Unowned, Public & NOT Deactivated\n\n"
            f"📝 **Description:**\n> {desc[:320]}"
        ),
        color=discord.Color.brand_green(),
        timestamp=discord.utils.utcnow(),
    )
    if icon:
        emb.set_thumbnail(url=icon)
    emb.set_footer(text=f"Group ID: {gid} • Verified Active & Claimable")
    try:
        await ch.send(content=f"{ping}🚨 **Claimable Group Alert!** (`{source}`)", embed=emb, view=GroupLinkView(gid))
        return True
    except Exception:
        return False


async def run_tag_scan(guild: discord.Guild, fallback_ch=None) -> dict:
    """Original clean tag scanner — enforces strict division-in-name filtering + 4-layer anti-deactivated check."""
    c = gcfg(guild.id)
    seen = await sync_seen_from_alerts(guild)
    tags, min_m, only_div = c.get("tags", []), int(c.get("min_members", 1)), bool(c.get("only_divisions", True))
    checked, blocked_deact, skipped_non_div, found_items = set(), 0, 0, []

    async with aiohttp.ClientSession() as session:
        for tag in tags:
            q = urllib.parse.quote(tag)
            data, _ = await fetch_json(session, f"https://groups.roblox.com/v1/groups/search?keyword={q}&prioritizeExactMatch=false&limit=25")
            await asyncio.sleep(API_DELAY_SEC)
            for item in (data.get("data", []) if data else []):
                gid = int(item.get("id", 0))
                if not gid or gid in checked or gid in seen:
                    continue
                if not item.get("publicEntryAllowed") or int(item.get("memberCount", 0)) < min_m:
                    continue

                # Strict check on Group NAME only — skips generic groups like "Armies of Allegiance"
                badge, matched_kw = detect_division(item.get("name", ""))
                if only_div and not badge:
                    skipped_non_div += 1
                    continue

                checked.add(gid)
                ok, reason, details = await verify_truly_claimable(session, gid, min_m)
                await asyncio.sleep(API_DELAY_SEC)

                if ok and details:
                    badge, matched_kw = detect_division(details.get("name", ""))
                    if only_div and not badge:
                        skipped_non_div += 1
                        continue
                    div_label = f"{badge} (Matched: '{matched_kw}')" if badge else "General Group"
                    icon = await get_group_icon(session, gid)
                    if await post_alert(guild, details, tag, div_label, icon, fallback_ch):
                        seen.add(gid)
                        c["total_found"] = int(c.get("total_found", 0)) + 1
                        found_items.append(f"`{details['name']}` — {badge or 'General'} (`{gid}` • `{details.get('memberCount', 0)}` members)")
                elif "Deactivated" in reason or "Locked" in reason or "Deleted" in reason:
                    blocked_deact += 1
                    seen.add(gid)  # Permanently remember deactivated groups so they are NEVER checked again!

    c["seen_ids"] = list(seen)[-2000:]
    c["total_scans"] = int(c.get("total_scans", 0)) + 1
    save_db()

    await send_log(
        guild,
        "📜 Tag Scan Completed",
        (
            f"🏷️ **Tags Scanned:** `{len(tags)}` • 🔎 **Checked:** `{len(checked)}`\n"
            f"🚫 **Deactivated/Locked Skipped:** `{blocked_deact}` • 🧹 **Non-Division Names Skipped:** `{skipped_non_div}`\n"
            f"🪖 **Verified Claimable Divisions Found:** `{len(found_items)}`"
            + ("\n\n**Found:**\n" + "\n".join(f"• {x}" for x in found_items[:15]) if found_items else "")
        ),
        discord.Color.brand_green() if found_items else discord.Color.dark_grey(),
    )
    return {"checked": len(checked), "blocked": blocked_deact, "skipped_non_div": skipped_non_div, "found": len(found_items)}


async def run_division_scan(guild: discord.Guild, main_gid: int, fallback_ch=None) -> dict:
    """Checks all allied divisions of a main Roblox Group ID with strict division-name & anti-deactivated filters."""
    c = gcfg(guild.id)
    seen = await sync_seen_from_alerts(guild)
    min_m, only_div = int(c.get("min_members", 1)), bool(c.get("only_divisions", True))
    blocked_deact, skipped_non_div, found_items = 0, 0, []

    async with aiohttp.ClientSession() as session:
        data, _ = await fetch_json(session, f"https://groups.roblox.com/v1/groups/{main_gid}/relationships/allies?maxRows=100&startRowIndex=0")
        allies = data.get("relatedGroups", []) if data else []
        for grp in allies:
            gid = int(grp.get("id", 0))
            if not gid or gid in seen:
                continue
            ok, reason, details = await verify_truly_claimable(session, gid, min_m)
            await asyncio.sleep(API_DELAY_SEC)
            if ok and details:
                badge, matched_kw = detect_division(details.get("name", ""))
                if only_div and not badge:
                    skipped_non_div += 1
                    continue
                div_label = f"{badge} (Matched: '{matched_kw}')" if badge else "Allied Group"
                icon = await get_group_icon(session, gid)
                if await post_alert(guild, details, f"Ally of {main_gid}", div_label, icon, fallback_ch):
                    seen.add(gid)
                    c["total_found"] = int(c.get("total_found", 0)) + 1
                    found_items.append(f"`{details['name']}` — {badge or 'Ally'} (`{gid}`)")
            elif "Deactivated" in reason or "Locked" in reason or "Deleted" in reason:
                blocked_deact += 1
                seen.add(gid)

    c["seen_ids"] = list(seen)[-2000:]
    save_db()
    await send_log(
        guild,
        f"🦅 Division Scan — Group {main_gid}",
        f"🤝 **Allies Checked:** `{len(allies)}` • 🚫 **Deactivated:** `{blocked_deact}` • 🧹 **Non-Divisions Skipped:** `{skipped_non_div}` • 🪖 **Claimable:** `{len(found_items)}`",
        discord.Color.brand_green() if found_items else discord.Color.gold(),
    )
    return {"allies": len(allies), "blocked": blocked_deact, "found": len(found_items)}


# =====================================================================
# 5. BOT CORE & SLASH COMMANDS (EXACT ORIGINAL COMMAND SET)
# =====================================================================
class GroupFinderBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=discord.Intents.default(), help_command=None)
        self._synced = False
        self._scanning: set[int] = set()

    async def setup_hook(self):
        if not self._synced:
            try:
                await self.tree.sync()
                self._synced = True
            except Exception as e:
                print(f"Sync notice: {e}")

    async def on_ready(self):
        global BOT_STATUS
        BOT_STATUS = f"ONLINE as {self.user}"
        print(f"✅ Roblox Group Finder (Strict Division Filter) ONLINE as {self.user}")
        for gid_str in list(DB.keys()):
            g = self.get_guild(int(gid_str))
            if g:
                asyncio.create_task(sync_seen_from_alerts(g))
        if not self.auto_scanner.is_running():
            self.auto_scanner.start()
        try:
            await self.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="Military Divisions 🪖"))
        except Exception:
            pass

    @tasks.loop(minutes=10)
    async def auto_scanner(self):
        for gid_str, c in list(DB.items()):
            if not c.get("autoscan") or not c.get("alert_ch"):
                continue
            gid = int(gid_str)
            g = self.get_guild(gid)
            if not g or gid in self._scanning:
                continue
            self._scanning.add(gid)
            try:
                await run_tag_scan(g)
            except Exception as e:
                print(f"Auto-scan error: {e}")
            finally:
                self._scanning.discard(gid)


def reg_cmds(bot: GroupFinderBot):
    @bot.tree.command(name="finder_setup", description="Set Alerts Channel, Logs Channel, optional Ping Role & Strict Division Filter")
    async def s_setup(i: discord.Interaction, alerts_channel: discord.TextChannel, logs_channel: discord.TextChannel, ping_role: discord.Role = None, min_members: int = 1, only_military_divisions: bool = True):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c.update({"alert_ch": alerts_channel.id, "log_ch": logs_channel.id, "ping_role": ping_role.id if ping_role else 0, "min_members": max(1, min_members), "only_divisions": only_military_divisions})
        save_db()
        await sync_seen_from_alerts(i.guild)
        await i.response.send_message(
            f"✅ **Group Finder Configured (Anti-Deactivated + Strict Division Name Filter!)**\n"
            f"🚨 Alerts: {alerts_channel.mention} • 📜 Logs: {logs_channel.mention}\n"
            f"👥 Min Members: `{c['min_members']}` • 🎖️ Strict Division Names Only: `{'ON 🟢' if only_military_divisions else 'OFF 🔴'}`\n"
            f"👉 Run **`/scan_now`**, **`/scan_divisions group_id:35341277`**, or **`/toggle_autoscan True`**!",
            ephemeral=True,
        )

    @bot.tree.command(name="add_tag_pack", description="Add ALL military styles ([TAG], TAG |, |TAG|, (TAG), TAG -) for an acronym")
    async def s_pack(i: discord.Interaction, acronym: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        added = [v for v in make_tag_pack(acronym) if v not in c["tags"] and len(c["tags"]) < 40]
        c["tags"].extend(added)
        save_db()
        await i.response.send_message(f"✅ Added `{len(added)}` tags: " + (", ".join(f"`{x}`" for x in added) or "*Already added*"), ephemeral=True)

    @bot.tree.command(name="add_tag", description="Add a single custom search tag (e.g. Air Force, Military Police, Combat Team)")
    async def s_addt(i: discord.Interaction, tag: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c, clean = gcfg(i.guild.id), tag.strip()[:40]
        if clean not in c["tags"] and len(c["tags"]) < 40:
            c["tags"].append(clean)
            save_db()
        await i.response.send_message(f"✅ Added tag **`{clean}`** (`{len(c['tags'])}/40`).", ephemeral=True)

    @bot.tree.command(name="remove_tag", description="Remove a search tag (or type ALL to clear)")
    async def s_remt(i: discord.Interaction, tag: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        if tag.strip().upper() == "ALL":
            c["tags"] = []
        else:
            c["tags"] = [x for x in c["tags"] if x.lower() != tag.strip().lower()]
        save_db()
        await i.response.send_message(f"🗑️ Updated tags (`{len(c['tags'])}` remaining).", ephemeral=True)

    @bot.tree.command(name="list_tags", description="View active search tags & scanner stats")
    async def s_list(i: discord.Interaction):
        c = gcfg(i.guild.id)
        emb = discord.Embed(
            title="🏷️ Group Finder Tags & Status",
            description=(
                f"🔄 **Auto-Scan (10m):** `{'ON 🟢' if c['autoscan'] else 'OFF 🔴'}` • 🎖️ **Strict Divisions Only:** `{c['only_divisions']}`\n"
                f"📊 **Scans:** `{c['total_scans']}` • 🪖 **Verified Found:** `{c['total_found']}` • 🛡️ **Remembered IDs:** `{len(c['seen_ids'])}`\n\n"
                + (", ".join(f"`{t}`" for t in c["tags"]) or "*None*")
            ),
            color=discord.Color.blurple(),
        )
        await i.response.send_message(embed=emb, ephemeral=True)

    @bot.tree.command(name="scan_divisions", description="Check ALL allied divisions of a main Roblox Group ID")
    async def s_divs(i: discord.Interaction, group_id: int):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        await i.response.send_message(f"🦅 Scanning allied divisions of **`{group_id}`** (filtering out deactivated & non-division groups)...", ephemeral=True)
        res = await run_division_scan(i.guild, group_id, fallback_ch=i.channel)
        await i.followup.send(f"✅ Checked `{res['allies']}` allies • 🚫 Skipped `{res['blocked']}` deactivated/locked • 🪖 Found **`{res['found']}`** claimable divisions!", ephemeral=True)

    @bot.tree.command(name="scan_now", description="Run a live tag scan right now (blocks deactivated, duplicates & non-divisions)")
    async def s_now(i: discord.Interaction):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        if i.guild.id in bot._scanning:
            return await i.response.send_message("⏳ A scan is already running!", ephemeral=True)
        await i.response.send_message(f"🔎 Scanning `{len(gcfg(i.guild.id)['tags'])}` tag(s) with **Strict Division Name + Anti-Deactivated Filter**...", ephemeral=True)
        bot._scanning.add(i.guild.id)
        try:
            res = await run_tag_scan(i.guild, fallback_ch=i.channel)
        finally:
            bot._scanning.discard(i.guild.id)
        await i.followup.send(f"✅ Checked `{res['checked']}` • 🚫 Blocked `{res['blocked']}` deactivated • 🧹 Skipped `{res['skipped_non_div']}` non-divisions • 🪖 Found **`{res['found']}`** verified claimable!", ephemeral=True)

    @bot.tree.command(name="toggle_autoscan", description="Turn 10-minute background auto-scanning ON or OFF")
    async def s_auto(i: discord.Interaction, enabled: bool):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        gcfg(i.guild.id)["autoscan"] = enabled
        save_db()
        await i.response.send_message("🟢 **Auto-Scanner ENABLED** (every 10m)." if enabled else "🔴 **Auto-Scanner PAUSED.**", ephemeral=True)

    @bot.tree.command(name="check_group", description="Test any single Group ID with the Anti-Deactivated & Division Name checker")
    async def s_chk(i: discord.Interaction, group_id: int):
        await i.response.defer(ephemeral=True)
        async with aiohttp.ClientSession() as session:
            ok, reason, details = await verify_truly_claimable(session, group_id, min_members=1)
            icon = await get_group_icon(session, group_id) if details else ""
        name = details.get("name", f"Group {group_id}") if details else f"Group {group_id}"
        badge, matched_kw = detect_division(name)
        div_txt = f"`{badge}` *(Matched: `{matched_kw}`)*" if badge else "`❌ No Military Division in Name`"
        emb = discord.Embed(
            title=f"{'🟢 VERIFIED CLAIMABLE' if ok else '🔴 NOT CLAIMABLE'} — {name}",
            description=f"🆔 **ID:** `{group_id}`\n🎖️ **Division Check:** {div_txt}\n📋 **Live Check Result:** `{reason}`" + (f"\n👥 **Members:** `{details.get('memberCount', 0):,}`" if details else ""),
            color=discord.Color.brand_green() if ok else discord.Color.red(),
        )
        if icon:
            emb.set_thumbnail(url=icon)
        await i.followup.send(embed=emb, view=GroupLinkView(group_id), ephemeral=True)


# =====================================================================
# 6. MAIN ENTRYPOINT (24/7 + 429 AUTO-RETRY)
# =====================================================================
async def main():
    global BOT_STATUS
    await run_web()
    asyncio.create_task(self_ping())
    if not TOKEN:
        BOT_STATUS = "MISSING BOT_TOKEN"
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
    
