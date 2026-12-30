import asyncio
import json
import os
import subprocess
import sys
import threading
import time


def ensure_runtime_packages():
    """Fallback in case Render's runtime environment missed requirements.txt."""
    missing = []
    try:
        import discord  # noqa: F401
    except ImportError:
        missing.append("discord.py")

    try:
        import flask  # noqa: F401
    except ImportError:
        missing.append("flask")

    if missing:
        print(f"[BOOT] Missing runtime modules detected: {missing}. Installing...", flush=True)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", *missing])


ensure_runtime_packages()

import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask, jsonify

# ==========================================
# 1. FLASK SERVER (RENDER WEB SERVICE PORT)
# ==========================================
app = Flask(__name__)
BOT_STATUS = {
    "started_at": int(time.time()),
    "bot_ready": False,
    "bot_user": None,
    "bot_id": None,
    "last_error": None,
    "restart_count": 0,
    "commands_synced": False,
}
STATUS_LOCK = threading.Lock()


def set_bot_status(**kwargs):
    with STATUS_LOCK:
        BOT_STATUS.update(kwargs)


def get_bot_status():
    with STATUS_LOCK:
        return dict(BOT_STATUS)


@app.route("/")
def home():
    status = get_bot_status()
    return (
        f"DOMINION MM Bot running | ready={status['bot_ready']} "
        f"user={status['bot_user']} restarts={status['restart_count']}"
    )


@app.route("/health")
def health():
    return jsonify(get_bot_status()), 200


# ==========================================
# 2. DATA STORAGE (THREAD-SAFE JSON)
# ==========================================
DATA_FILE = "dominion_data.json"
DB_LOCK = threading.Lock()


def normalize_db(raw):
    if not isinstance(raw, dict):
        return {"slots": {}, "events": []}
    slots = raw.get("slots")
    events = raw.get("events")
    if not isinstance(slots, dict):
        slots = {}
    if not isinstance(events, list):
        events = []
    clean_slots = {str(k): str(v) for k, v in slots.items()}
    return {"slots": clean_slots, "events": events}


def load_data():
    with DB_LOCK:
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    return normalize_db(json.load(f))
            except Exception as exc:
                print(f"[DATA] Load error, using default: {exc}", flush=True)
        return {"slots": {}, "events": []}


def save_data(data):
    with DB_LOCK:
        normalized = normalize_db(data)
        tmp_file = f"{DATA_FILE}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(normalized, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, DATA_FILE)


db = load_data()


# ==========================================
# 3. TICKET SYSTEM VIEWS (PERSISTENT)
# ==========================================
class CloseTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Close Ticket",
        style=discord.ButtonStyle.danger,
        emoji="🔒",
        custom_id="dominion_close_ticket",
    )
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("🔒 Closing ticket...", ephemeral=True)
        if interaction.channel:
            try:
                await interaction.channel.delete(reason=f"Closed by {interaction.user}")
            except Exception as exc:
                print(f"[TICKET] Delete error: {exc}", flush=True)


class OpenTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Open Ticket",
        style=discord.ButtonStyle.secondary,
        emoji="📩",
        custom_id="dominion_open_ticket",
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = interaction.user
        if guild is None or guild.me is None:
            return

        safe_name = "".join(c for c in user.name.lower() if c.isalnum() or c in "-_")
        channel_name = f"ticket-{safe_name or user.id}"

        existing = discord.utils.get(guild.text_channels, name=channel_name)
        if existing:
            await interaction.response.send_message(
                f"📩 ဖွင့်ထားပြီးသား Ticket ရှိပါတယ်: {existing.mention}",
                ephemeral=True,
            )
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(
                read_messages=True,
                send_messages=True,
                attach_files=True,
            ),
            guild.me: discord.PermissionOverwrite(
                read_messages=True,
                send_messages=True,
                manage_channels=True,
            ),
        }

        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            overwrites=overwrites,
            reason=f"Ticket created by {user}",
        )

        embed = discord.Embed(
            title="🖤 DOMINION MM • SUPPORT TICKET",
            description=(
                f"မင်္ဂလာပါ {user.mention}။\n"
                "လိုအပ်တဲ့ အချက်အလက်ကို ဒီမှာ ရေးပေးထားပါ။ Admin ဘက်က ပြန်လည်ဆက်သွယ်ပေးပါမယ်။"
            ),
            color=0xC0C0C0,
        )
        await ticket_channel.send(content=user.mention, embed=embed, view=CloseTicketView())
        await interaction.response.send_message(
            f"✅ Ticket ဖွင့်ပြီးပါပြီ: {ticket_channel.mention}",
            ephemeral=True,
        )


# ==========================================
# 4. BOT FACTORY (FRESH INSTANCE PER RUN)
# ==========================================
def create_bot():
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True

    client = commands.Bot(command_prefix="!", intents=intents)
    sync_lock = asyncio.Lock()
    synced_flag = {"done": False}

    @client.event
    async def on_ready():
        client.add_view(OpenTicketView())
        client.add_view(CloseTicketView())

        set_bot_status(
            bot_ready=True,
            bot_user=str(client.user),
            bot_id=client.user.id if client.user else None,
            last_error=None,
        )
        print(f"[BOT] ONLINE as {client.user} (ID: {client.user.id if client.user else 'unknown'})", flush=True)

        async with sync_lock:
            if not synced_flag["done"]:
                try:
                    synced = await client.tree.sync()
                    synced_flag["done"] = True
                    set_bot_status(commands_synced=True)
                    print(f"[BOT] Synced {len(synced)} slash commands.", flush=True)
                except Exception as exc:
                    msg = f"Command sync error: {exc}"
                    print(f"[BOT] {msg}", flush=True)
                    set_bot_status(last_error=msg)

    @client.tree.command(name="reserve", description="နေရာလုရန် (1-60၊ တစ်ခါလုပြီး ပြန်ထွက်/ပြောင်းလို့မရပါ)")
    @app_commands.describe(slot="ယူလိုသော နံပါတ် (1 - 60)")
    async def reserve(interaction: discord.Interaction, slot: app_commands.Range[int, 1, 60]):
        user_id = str(interaction.user.id)
        slot_key = str(slot)

        with DB_LOCK:
            slots = db["slots"]
            for existing_slot, owner_id in slots.items():
                if owner_id == user_id:
                    await interaction.response.send_message(
                        f"🔒 {interaction.user.mention} သင်က **Slot #{existing_slot}** ကို လုပြီးသားပါ။ ပြန်ထွက်/ပြောင်းလို့ မရပါ။",
                        ephemeral=True,
                    )
                    return

            if slot_key in slots:
                await interaction.response.send_message(
                    f"⛔ **Slot #{slot}** ကို <@{slots[slot_key]}> ယူထားပြီးသားပါ။",
                    ephemeral=True,
                )
                return

            slots[slot_key] = user_id
            save_data(db)

        embed = discord.Embed(
            title="👑 DOMINION MM • SLOT RESERVED",
            description=(
                f"✦ {interaction.user.mention} သည် **Slot #{slot}** ကို ရယူလိုက်ပါပြီ။\n"
                "🔒 *Locked — ပြန်ထွက်/ပြောင်းလဲခွင့် မရှိပါ။*"
            ),
            color=0xC0C0C0,
        )
        await interaction.response.send_message(embed=embed)

    @client.tree.command(name="slots", description="လက်ရှိ နေရာလုထားသော စာရင်း (1-60) ကြည့်ရန်")
    async def slots_list(interaction: discord.Interaction):
        with DB_LOCK:
            slots_copy = dict(db["slots"])

        if not slots_copy:
            await interaction.response.send_message("📋 လက်ရှိ နေရာလုထားသူ မရှိသေးပါ။", ephemeral=True)
            return

        sorted_slots = sorted(slots_copy.items(), key=lambda x: int(x[0]))
        lines = [f"✦ **#{k}** — <@{v}>" for k, v in sorted_slots]
        embed = discord.Embed(
            title=f"👑 DOMINION MM • SLOTS ({len(slots_copy)}/60)",
            description="\n".join(lines)[:4000],
            color=0xC0C0C0,
        )
        await interaction.response.send_message(embed=embed)

    @client.tree.command(name="reset_slots", description="Slot စာရင်းအားလုံး ပြန်ရှင်းရန် (Admin)")
    @app_commands.checks.has_permissions(administrator=True)
    async def reset_slots(interaction: discord.Interaction):
        with DB_LOCK:
            db["slots"] = {}
            save_data(db)
        await interaction.response.send_message("♻️ Slot စာရင်းအားလုံး ပြန်ရှင်းပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="event", description="Event အသစ်တင်ရန် (ပုံထည့်လို့ရသည်)")
    @app_commands.describe(
        title="Event နာမည်",
        date="ရက်စွဲနှင့် အချိန်",
        description="အသေးစိတ်",
        image_file="ပုံဖိုင် တင်ရန် (optional)",
        image_url="ပုံ Link ထည့်ရန် (optional)",
    )
    async def create_event(
        interaction: discord.Interaction,
        title: str,
        date: str,
        description: str,
        image_file: discord.Attachment | None = None,
        image_url: str | None = None,
    ):
        img = image_file.url if image_file else image_url
        event_data = {
            "title": title,
            "date": date,
            "description": description,
            "image": img,
        }

        with DB_LOCK:
            db["events"].append(event_data)
            save_data(db)

        embed = discord.Embed(
            title=f"🖤 DOMINION MM • {title}",
            description=f"🗓 **Date:** {date}\n\n{description}",
            color=0xC0C0C0,
        )
        if img:
            embed.set_image(url=img)

        await interaction.response.send_message(embed=embed)

    @client.tree.command(name="calendar", description="Event Calendar ကြည့်ရန်")
    async def calendar(interaction: discord.Interaction):
        with DB_LOCK:
            recent_events = list(db["events"][-5:])

        if not recent_events:
            await interaction.response.send_message("🗓 လက်ရှိ Event မရှိသေးပါ။", ephemeral=True)
            return

        embeds = []
        for ev in recent_events:
            embed = discord.Embed(
                title=f"🗓 {ev['title']}",
                description=f"**Date:** {ev['date']}\n{ev['description']}",
                color=0xC0C0C0,
            )
            if ev.get("image"):
                embed.set_image(url=ev["image"])
            embeds.append(embed)

        await interaction.response.send_message(embeds=embeds)

    @client.tree.command(name="clear_events", description="Calendar Event အားလုံး ရှင်းရန် (Admin)")
    @app_commands.checks.has_permissions(administrator=True)
    async def clear_events(interaction: discord.Interaction):
        with DB_LOCK:
            db["events"] = []
            save_data(db)
        await interaction.response.send_message("🗑️ Calendar Event အားလုံး ရှင်းပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="ticket", description="Ticket Panel ပို့ရန် (Admin)")
    @app_commands.checks.has_permissions(administrator=True)
    async def ticket_panel(interaction: discord.Interaction):
        embed = discord.Embed(
            title="🖤 DOMINION MM • SUPPORT",
            description="Admin နဲ့ သီးသန့် ဆက်သွယ်လိုပါက **Open Ticket** ခလုတ်ကို နှိပ်ပါ။",
            color=0xC0C0C0,
        )
        if interaction.channel:
            await interaction.channel.send(embed=embed, view=OpenTicketView())
        await interaction.response.send_message("✅ Ticket Panel တင်ပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="embed", description="Card ပုံစံ စာပို့ရန် (Staff)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def custom_embed(
        interaction: discord.Interaction,
        title: str,
        description: str,
        image_file: discord.Attachment | None = None,
        image_url: str | None = None,
    ):
        embed = discord.Embed(title=f"✦ {title}", description=description, color=0xC0C0C0)
        img = image_file.url if image_file else image_url
        if img:
            embed.set_image(url=img)
        if interaction.channel:
            await interaction.channel.send(embed=embed)
        await interaction.response.send_message("✅ Embed ပို့ပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="announce", description="ကြေညာချက်ပို့ရန် (Admin)")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(
        ping=[
            app_commands.Choice(name="No Ping", value="none"),
            app_commands.Choice(name="@everyone", value="everyone"),
            app_commands.Choice(name="@here", value="here"),
        ]
    )
    async def announce(
        interaction: discord.Interaction,
        title: str,
        message: str,
        ping: app_commands.Choice[str],
        image_file: discord.Attachment | None = None,
    ):
        ping_text = ""
        if ping.value == "everyone":
            ping_text = "@everyone"
        elif ping.value == "here":
            ping_text = "@here"

        embed = discord.Embed(title=f"📣 DOMINION MM • {title}", description=message, color=0xC0C0C0)
        if image_file:
            embed.set_image(url=image_file.url)

        if interaction.channel:
            await interaction.channel.send(content=ping_text or None, embed=embed)
        await interaction.response.send_message("✅ Announcement ပို့ပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="say", description="Bot နာမည်နဲ့ စာပို့ရန် (Staff)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def say(interaction: discord.Interaction, message: str):
        if interaction.channel:
            await interaction.channel.send(message)
        await interaction.response.send_message("✅ ပို့ပြီးပါပြီ။", ephemeral=True)

    @client.tree.command(name="clear", description="စာဟောင်းများ ဖျက်ရန် (Staff)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def clear(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount) if interaction.channel else []
        await interaction.followup.send(f"🧹 စာ **{len(deleted)}** စောင် ဖျက်ပြီးပါပြီ။", ephemeral=True)

    @client.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "⛔ Admin/Staff permission လိုအပ်ပါတယ်။"
        else:
            msg = f"⚠️ Error: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    return client


# ==========================================
# 5. RUN BOT (SAFE BACKOFF + FRESH CLIENT)
# ==========================================
def run_discord_bot(token: str):
    backoff = 30
    restarts = 0
    while True:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            print("[BOT] Starting Discord client...", flush=True)
            set_bot_status(bot_ready=False, last_error=None)
            client = create_bot()
            client.run(token, log_handler=None)
            backoff = 30
        except discord.PrivilegedIntentsRequired as exc:
            msg = f"PrivilegedIntentsRequired: Enable Message Content & Server Members intents. ({exc})"
            print(f"[BOT] {msg}", flush=True)
            set_bot_status(bot_ready=False, last_error=msg)
            time.sleep(120)
        except discord.LoginFailure as exc:
            msg = f"Invalid token (LoginFailure): {exc}"
            print(f"[BOT] {msg}", flush=True)
            set_bot_status(bot_ready=False, last_error=msg)
            time.sleep(120)
        except Exception as exc:
            restarts += 1
            msg = f"Crashed: {exc}"
            print(f"[BOT] {msg} | retrying in {backoff}s", flush=True)
            set_bot_status(bot_ready=False, last_error=msg, restart_count=restarts)
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)
        finally:
            try:
                loop.close()
            except Exception:
                pass


if __name__ == "__main__":
    token = (os.environ.get("TOKEN") or os.environ.get("DISCORD_TOKEN") or "").strip()
    if not token:
        print("[ERROR] Missing TOKEN or DISCORD_TOKEN environment variable.", flush=True)
        raise SystemExit(1)

    bot_thread = threading.Thread(target=run_discord_bot, args=(token,), daemon=True)
    bot_thread.start()

    port = int(os.environ.get("PORT", 8080))
    print(f"[WEB] Binding Flask server on 0.0.0.0:{port}", flush=True)
    app.run(host="0.0.0.0", port=port, use_reloader=False)
