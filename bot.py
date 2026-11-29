# =====================================================================
# ROBLOX CLAIMABLE GROUP & DIVISION FINDER BOT (24/7 SAFE MONITOR)
# Features:
#   • Searches public Roblox Groups by Military Tag formats:
#     [JBA], JBA |, |JBA|, (JBA), JBA -, etc. + 1-click /add_tag_pack
#   • /scan_divisions -> Checks ALL Allies/Divisions of a main Group ID
#     to spot unowned sister divisions immediately!
#   • Logs every claimable group (Owner = None, Public, Not Locked) to
#     your Alerts channel + tracks full scan logs in your Logs channel.
#   • Safe Read-Only Design: Uses public Roblox APIs only (NO account
#     cookies needed) with a clickable "Open on Roblox" button.
# Requirements: discord.py, aiohttp | Env Var: BOT_TOKEN
# =====================================================================
import asyncio
import json
import os
import time
import urllib.parse
import aiohttp
from aiohttp import web
import discord
from discord.ext import commands, tasks

TOKEN = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
DB_FILE = "group_finder_db.json"
START_TIME, BOT_STATUS = time.time(), "Starting..."

# Default military tag formats pre-loaded for quick startup
DEFAULT_TAGS = [
    "[JBA]",
    "JBA |",
    "|JBA|",
    "| JBA |",
    "(JBA)",
    "JBA -",
]

# Polite rate-limit delay between Roblox API calls (prevents 429 blocks)
API_DELAY_SEC = 1.6


# =====================================================================
# 1. PERSISTENT STORAGE & TAG PACK GENERATOR
# =====================================================================
def load_db() -> dict:
    """Loads saved guild channels, tags, seen group IDs, and scan stats."""
    try:
        return json.load(open(DB_FILE, encoding="utf-8")) if os.path.exists(DB_FILE) else {}
    except Exception:
        return {}


def save_db() -> None:
    """Saves bot state safely to JSON."""
    try:
        json.dump(DB, open(DB_FILE, "w", encoding="utf-8"), indent=2)
    except Exception:
        pass


DB = load_db()


def gcfg(gid: int) -> dict:
    """Returns or initializes configuration for a Discord server."""
    return DB.setdefault(
        str(gid),
        {
            "alert_ch": 0,
            "log_ch": 0,
            "ping_role": 0,
            "min_members": 1,
            "autoscan": False,
            "tags": list(DEFAULT_TAGS),
            "seen_ids": [],
            "total_found": 0,
            "total_scans": 0,
        },
    )


def generate_tag_variants(base: str) -> list[str]:
    """Builds common Roblox military tag styles from a single acronym (e.g. JBA)."""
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
        f"{{{t}}}",
        f"• {t} •",
    ]


# =====================================================================
# 2. 24/7 RENDER KEEP-ALIVE WEB SERVER
# =====================================================================
async def run_web():
    """Serves health endpoints so Render keeps the bot container active."""
    app = web.Application()
    fn = lambda r: web.Response(text=f"Roblox Group Finder Bot | Up:{int((time.time()-START_TIME)//60)}m | {BOT_STATUS}")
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
# 3. PUBLIC ROBLOX API HELPERS (READ-ONLY & RATE-LIMIT SAFE)
# =====================================================================
async def fetch_json(session: aiohttp.ClientSession, url: str) -> tuple[dict | None, int]:
    """Performs a polite GET request with graceful 429 rate-limit handling."""
    headers = {"User-Agent": "DiscordGroupMonitor/1.0", "Accept": "application/json"}
    try:
        async with session.get(url, headers=headers, timeout=10) as resp:
            if resp.status == 200:
                return await resp.json(), 200
            if resp.status == 429:
                # Respect Roblox rate limit cleanly
                await asyncio.sleep(8)
                return None, 429
            return None, resp.status
    except Exception:
        return None, 0


async def roblox_search_groups(session: aiohttp.ClientSession, keyword: str, limit: int = 25) -> tuple[list[dict], int]:
    """Searches public Roblox groups matching a tag keyword."""
    q = urllib.parse.quote(keyword)
    url = f"https://groups.roblox.com/v1/groups/search?keyword={q}&prioritizeExactMatch=false&limit={limit}"
    data, status = await fetch_json(session, url)
    if data and isinstance(data.get("data"), list):
        return data["data"], status
    return [], status


async def roblox_get_group(session: aiohttp.ClientSession, group_id: int) -> dict | None:
    """Fetches detailed public group metadata to check owner, lock, and entry status."""
    data, _ = await fetch_json(session, f"https://groups.roblox.com/v1/groups/{group_id}")
    return data


async def roblox_get_allies(session: aiohttp.ClientSession, group_id: int) -> list[dict]:
    """Fetches allied/affiliated divisions linked to a main Roblox military group."""
    url = f"https://groups.roblox.com/v1/groups/{group_id}/relationships/allies?maxRows=100&startRowIndex=0"
    data, _ = await fetch_json(session, url)
    if data and isinstance(data.get("relatedGroups"), list):
        return data["relatedGroups"]
    return []


async def roblox_get_group_icon(session: aiohttp.ClientSession, group_id: int) -> str:
    """Fetches the 150x150 group emblem URL for clean Discord embeds."""
    url = f"https://thumbnails.roblox.com/v1/groups/icons?groupIds={group_id}&size=150x150&format=Png&isCircular=false"
    data, _ = await fetch_json(session, url)
    try:
        items = data.get("data", []) if data else []
        if items and items[0].get("state") == "Completed":
            return str(items[0].get("imageUrl", ""))
    except Exception:
        pass
    return ""


def is_claimable(details: dict, min_members: int = 1) -> bool:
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
# 4. DISCORD ALERT CARDS & SCAN LOGGING ENGINE
# =====================================================================
class GroupLinkView(discord.ui.View):
    """Clickable button to inspect & manually claim the unowned group on Roblox."""

    def __init__(self, group_id: int):
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Open Group on Roblox",
                style=discord.ButtonStyle.link,
                emoji="🔗",
                url=f"https://www.roblox.com/groups/{group_id}",
            )
        )


async def send_log_entry(guild: discord.Guild, title: str, desc: str, color: discord.Color = discord.Color.blurple()) -> None:
    """Posts structured scan activity logs into the configured Logs channel."""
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
    matched_tag: str,
    icon_url: str = "",
    fallback_ch: discord.TextChannel = None,
) -> bool:
    """Posts a rich claimable group alert card into the configured Alerts channel."""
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
            f"🏷️ **Matched Tag / Source:** `{matched_tag}`\n"
            f"👥 **Members:** `{members:,}`\n"
            f"🔓 **Owner:** `None (Unowned)` • **Entry:** `Public & Unlocked`\n\n"
            f"📝 **Description:**\n> {desc[:350]}"
        ),
        color=discord.Color.brand_green(),
        timestamp=discord.utils.utcnow(),
    )
    if icon_url:
        emb.set_thumbnail(url=icon_url)
    emb.set_footer(text=f"Group ID: {gid} • Tap below to inspect & claim manually on Roblox")

    try:
        await ch.send(content=f"{ping}🚨 **Claimable Group Alert!** (`{matched_tag}`)", embed=emb, view=GroupLinkView(gid))
        return True
    except Exception:
        return False


async def run_tag_scan(guild: discord.Guild, fallback_ch: discord.TextChannel = None, force_recheck: bool = False) -> dict:
    """Scans all configured tags for claimable groups, logs progress, and sends alerts."""
    c = gcfg(guild.id)
    tags = c.get("tags", [])
    min_m = int(c.get("min_members", 1))
    seen = set(c.get("seen_ids", []))
    checked_this_run: set[int] = set()
    found_list: list[str] = []
    rate_hits = 0

    async with aiohttp.ClientSession() as session:
        for tag in tags:
            results, status = await roblox_search_groups(session, tag, limit=25)
            if status == 429:
                rate_hits += 1
            await asyncio.sleep(API_DELAY_SEC)

            for item in results:
                gid = int(item.get("id", 0))
                if not gid or gid in checked_this_run:
                    continue
                if not force_recheck and gid in seen:
                    continue
                if not item.get("publicEntryAllowed"):
                    continue
                if int(item.get("memberCount", 0)) < min_m:
                    continue

                checked_this_run.add(gid)
                details = await roblox_get_group(session, gid)
                await asyncio.sleep(API_DELAY_SEC)

                if is_claimable(details, min_m):
                    icon = await roblox_get_group_icon(session, gid)
                    posted = await post_claimable_alert(guild, details, tag, icon, fallback_ch)
                    if posted:
                        seen.add(gid)
                        c["total_found"] = int(c.get("total_found", 0)) + 1
                        found_list.append(f"`{details['name']}` (`{gid}` — `{details.get('memberCount', 0)}` members)")

    c["seen_ids"] = list(seen)[-800:]
    c["total_scans"] = int(c.get("total_scans", 0)) + 1
    save_db()

    summary = (
        f"🏷️ **Tags Scanned:** `{len(tags)}` ({', '.join(f'`{t}`' for t in tags[:10])})\n"
        f"🔎 **Public Groups Inspected:** `{len(checked_this_run)}`\n"
        f"🪖 **New Claimable Found:** `{len(found_list)}`"
        + (f"\n⏳ **Roblox 429 Pauses:** `{rate_hits}`" if rate_hits else "")
        + ("\n\n**Matches:**\n" + "\n".join(f"• {x}" for x in found_list[:15]) if found_list else "")
    )
    await send_log_entry(
        guild,
        "📜 Tag Scan Completed",
        summary,
        discord.Color.brand_green() if found_list else discord.Color.dark_grey(),
    )
    return {"checked": len(checked_this_run), "found": len(found_list), "items": found_list}


async def run_division_scan(guild: discord.Guild, main_group_id: int, fallback_ch: discord.TextChannel = None) -> dict:
    """Checks ALL allied/affiliated divisions of a main Roblox military group for claimable groups."""
    c = gcfg(guild.id)
    min_m = int(c.get("min_members", 1))
    seen = set(c.get("seen_ids", []))
    found_list: list[str] = []

    async with aiohttp.ClientSession() as session:
        allies = await roblox_get_allies(session, main_group_id)
        for grp in allies:
            gid = int(grp.get("id", 0))
            if not gid:
                continue
            # Refresh live group details to be 100% sure owner/lock status is current
            details = await roblox_get_group(session, gid)
            await asyncio.sleep(API_DELAY_SEC)
            if is_claimable(details, min_m):
                icon = await roblox_get_group_icon(session, gid)
                posted = await post_claimable_alert(guild, details, f"Ally/Division of {main_group_id}", icon, fallback_ch)
                if posted:
                    seen.add(gid)
                    c["total_found"] = int(c.get("total_found", 0)) + 1
                    found_list.append(f"`{details['name']}` (`{gid}` — `{details.get('memberCount', 0)}` members)")

    c["seen_ids"] = list(seen)[-800:]
    save_db()

    log_txt = (
        f"🏛️ **Main Group Checked:** `{main_group_id}`\n"
        f"🤝 **Allied Divisions Checked:** `{len(allies)}`\n"
        f"🪖 **Claimable Divisions Found:** `{len(found_list)}`"
        + ("\n\n**Claimable Divisions:**\n" + "\n".join(f"• {x}" for x in found_list[:15]) if found_list else "")
    )
    await send_log_entry(
        guild,
        f"🦅 Division Allies Scan — Group {main_group_id}",
        log_txt,
        discord.Color.brand_green() if found_list else discord.Color.gold(),
    )
    return {"allies": len(allies), "found": len(found_list), "items": found_list}


# =====================================================================
# 5. BOT CORE, BACKGROUND AUTO-SCANNER & SLASH COMMANDS
# =====================================================================
class GroupFinderBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents, help_command=None)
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
        print(f"✅ Roblox Group & Division Finder Bot ONLINE as {self.user}")
        if not self.auto_scanner.is_running():
            self.auto_scanner.start()
        try:
            await self.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="Claimable Military Groups 🪖"))
        except Exception:
            pass

    @tasks.loop(minutes=10)
    async def auto_scanner(self):
        """Periodically scans enabled servers every 10 minutes with polite pacing."""
        for gid_str, c in list(DB.items()):
            if not c.get("autoscan") or not c.get("alert_ch"):
                continue
            gid = int(gid_str)
            if gid in self._scanning:
                continue
            g = self.get_guild(gid)
            if not g:
                continue
            self._scanning.add(gid)
            try:
                await run_tag_scan(g)
            except Exception as e:
                print(f"Auto-scan error ({gid}): {e}")
            finally:
                self._scanning.discard(gid)


def reg_cmds(bot: GroupFinderBot):
    @bot.tree.command(name="finder_setup", description="Set Claimable Alerts Channel, Scan Logs Channel, optional Ping Role & Min Members")
    async def s_setup(
        i: discord.Interaction,
        alerts_channel: discord.TextChannel,
        logs_channel: discord.TextChannel,
        ping_role: discord.Role = None,
        min_members: int = 1,
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c.update({
            "alert_ch": alerts_channel.id,
            "log_ch": logs_channel.id,
            "ping_role": ping_role.id if ping_role else 0,
            "min_members": max(0, min_members),
        })
        save_db()
        await i.response.send_message(
            f"✅ **Group & Division Finder Configured!**\n"
            f"🚨 **Claimable Alerts:** {alerts_channel.mention}\n"
            f"📜 **Scan Logs:** {logs_channel.mention}\n"
            f"🔔 **Ping Role:** {ping_role.mention if ping_role else '*None*'}\n"
            f"👥 **Min Members:** `{c['min_members']}`\n"
            f"🏷️ **Loaded Tags:** {', '.join(f'`{t}`' for t in c['tags'])}\n\n"
            f"👉 Try **`/scan_divisions group_id:35341277`** to inspect a military group's divisions, or **`/scan_now`** to search your tags!",
            ephemeral=True,
        )

    @bot.tree.command(name="add_tag_pack", description="Auto-add ALL military styles ([TAG], TAG |, |TAG|, (TAG), TAG -) for an acronym!")
    async def s_pack(i: discord.Interaction, acronym: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        variants = generate_tag_variants(acronym)
        if not variants:
            return await i.response.send_message("❌ Enter a valid tag like `JBA`, `BA`, or `USAR`.", ephemeral=True)
        c = gcfg(i.guild.id)
        added = []
        for v in variants:
            if v not in c["tags"] and len(c["tags"]) < 40:
                c["tags"].append(v)
                added.append(v)
        save_db()
        await i.response.send_message(
            f"✅ Added **`{len(added)}`** tag styles for **`{acronym.upper()}`**:\n"
            + ", ".join(f"`{x}`" for x in added)
            + f"\n*(Total active tags: `{len(c['tags'])}/40`)*",
            ephemeral=True,
        )

    @bot.tree.command(name="add_tag", description="Add a single custom search tag (e.g. [JBA], JBA |, Special Forces)")
    async def s_addt(i: discord.Interaction, tag: str):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        clean = tag.strip()[:40]
        c = gcfg(i.guild.id)
        if len(c["tags"]) >= 40:
            return await i.response.send_message("⚠️ Maximum `40` tags reached! Remove old tags with `/remove_tag`.", ephemeral=True)
        if clean not in c["tags"]:
            c["tags"].append(clean)
            save_db()
        await i.response.send_message(f"✅ Added tag **`{clean}`** *(Total tags: `{len(c['tags'])}`)*. ", ephemeral=True)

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

    @bot.tree.command(name="list_tags", description="View all active military search tags & scanner stats")
    async def s_list(i: discord.Interaction):
        c = gcfg(i.guild.id)
        tags_str = ", ".join(f"`{t}`" for t in c["tags"]) or "*None — use /add_tag_pack!*"
        emb = discord.Embed(
            title="🏷️ Active Group Finder Tags & Status",
            description=(
                f"🔄 **Auto-Scan (Every 10m):** `{'ON 🟢' if c['autoscan'] else 'OFF 🔴'}`\n"
                f"📊 **Total Scans:** `{c['total_scans']}` • 🪖 **Total Found:** `{c['total_found']}`\n"
                f"👥 **Min Members:** `{c['min_members']}`\n\n"
                f"**Active Tags (`{len(c['tags'])}/40`):**\n{tags_str}"
            ),
            color=discord.Color.blurple(),
        )
        await i.response.send_message(embed=emb, ephemeral=True)

    @bot.tree.command(name="scan_divisions", description="Check ALL allied divisions of a main Roblox Group ID for claimable groups!")
    async def s_divs(i: discord.Interaction, group_id: int):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        await i.response.send_message(
            f"🦅 **Scanning all allied divisions of Roblox Group `{group_id}`...**\n"
            f"*Checking live ownership & lock status politely (please wait a few seconds)...*",
            ephemeral=True,
        )
        res = await run_division_scan(i.guild, group_id, fallback_ch=i.channel)
        await i.followup.send(
            f"✅ **Division Scan Complete for Group `{group_id}`!**\n"
            f"🤝 **Allied Divisions Checked:** `{res['allies']}`\n"
            f"🪖 **Claimable Divisions Found:** `{res['found']}` *(Alerts & logs posted!)*",
            ephemeral=True,
        )

    @bot.tree.command(name="scan_now", description="Run a live tag scan right now across all saved military tags")
    async def s_now(i: discord.Interaction, recheck_already_logged: bool = False):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        if i.guild.id in bot._scanning:
            return await i.response.send_message("⏳ A scan is already running for this server!", ephemeral=True)
        c = gcfg(i.guild.id)
        if not c["tags"]:
            return await i.response.send_message("⚠️ Add at least one tag first using `/add_tag_pack` or `/add_tag`!", ephemeral=True)
        await i.response.send_message(
            f"🔎 **Scanning `{len(c['tags'])}` military tag(s)...**\n"
            f"*Results will post to your Alerts channel and full details to your Logs channel!*",
            ephemeral=True,
        )
        bot._scanning.add(i.guild.id)
        try:
            res = await run_tag_scan(i.guild, fallback_ch=i.channel, force_recheck=recheck_already_logged)
        finally:
            bot._scanning.discard(i.guild.id)
        await i.followup.send(
            f"✅ **Tag Scan Finished!** Inspected **`{res['checked']}`** public groups and found **`{res['found']}`** new claimable group(s)!",
            ephemeral=True,
        )

    @bot.tree.command(name="toggle_autoscan", description="Turn 10-minute background auto-scanning ON or OFF")
    async def s_auto(i: discord.Interaction, enabled: bool):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        if enabled and not c.get("alert_ch"):
            return await i.response.send_message("⚠️ Run `/finder_setup` first so the bot knows where to post alerts!", ephemeral=True)
        c["autoscan"] = enabled
        save_db()
        await i.response.send_message(
            f"{'🟢 **Auto-Scanner ENABLED!** Checking your tags every 10 minutes.' if enabled else '🔴 **Auto-Scanner PAUSED.**'}",
            ephemeral=True,
        )

    @bot.tree.command(name="check_group", description="Check whether any single Roblox Group ID is currently claimable")
    async def s_chk(i: discord.Interaction, group_id: int):
        await i.response.defer(ephemeral=True)
        async with aiohttp.ClientSession() as session:
            details = await roblox_get_group(session, group_id)
            if not details or not details.get("id"):
                return await i.followup.send(f"❌ Group `{group_id}` not found.", ephemeral=True)
            icon = await roblox_get_group_icon(session, group_id)
        owner = details.get("owner")
        owner_str = f"`{owner.get('username')}`" if isinstance(owner, dict) else "`None (Unowned)`"
        claim = is_claimable(details, 0)
        emb = discord.Embed(
            title=f"{'🟢 CLAIMABLE' if claim else '🔴 NOT CLAIMABLE'} — {details.get('name')}",
            description=(
                f"🆔 **ID:** `{group_id}` • 👥 **Members:** `{details.get('memberCount', 0):,}`\n"
                f"👑 **Owner:** {owner_str}\n"
                f"🚪 **Public Entry:** `{details.get('publicEntryAllowed')}` • 🔒 **Locked:** `{details.get('isLocked', False)}`"
            ),
            color=discord.Color.brand_green() if claim else discord.Color.red(),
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
    
