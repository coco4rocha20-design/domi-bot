import asyncio
import json
import os
import threading
import time
import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask

# ==========================================
# 1. FLASK SERVER (RENDER WEB SERVICE PORT)
# ==========================================
app = Flask(__name__)


@app.route("/")
def home():
    return "DOMINION MM Bot is running 24/7!"


@app.route("/health")
def health():
    return "OK", 200


# ==========================================
# 2. BOT SETUP & INTENTS
# ==========================================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ==========================================
# 3. DATA STORAGE (SLOTS & CALENDAR)
# ==========================================
DATA_FILE = "dominion_data.json"
DB_LOCK = threading.Lock()


def load_data():
    with DB_LOCK:
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        data.setdefault("slots", {})
                        data.setdefault("events", [])
                        return data
            except Exception as e:
                print(f"[DATA] Load error, resetting default: {e}")
        return {"slots": {}, "events": []}


def save_data(data):
    with DB_LOCK:
        tmp_file = f"{DATA_FILE}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, DATA_FILE)


db = load_data()


# ==========================================
# 4. TICKET SYSTEM VIEWS (PERSISTENT)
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
            except Exception as e:
                print(f"[TICKET] Delete error: {e}")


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
        if guild is None:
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
# 5. BOT READY EVENT
# ==========================================
@bot.event
async def on_ready():
    bot.add_view(OpenTicketView())
    bot.add_view(CloseTicketView())
    try:
        synced = await bot.tree.sync()
        print(f"[BOT] Logged in as {bot.user} | Synced {len(synced)} commands.")
    except Exception as e:
        print(f"[BOT] Sync error: {e}")


# ==========================================
# 6. SLOT RESERVATION (1-60, LOCKED)
# ==========================================
@bot.tree.command(name="reserve", description="နေရာလုရန် (1-60၊ တစ်ခါလုပြီး ပြန်ထွက်/ပြောင်းလို့မရပါ)")
@app_commands.describe(slot="ယူလိုသော နံပါတ် (1 - 60)")
async def reserve(interaction: discord.Interaction, slot: app_commands.Range[int, 1, 60]):
    slots = db["slots"]
    user_id = str(interaction.user.id)
    slot_key = str(slot)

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


@bot.tree.command(name="slots", description="လက်ရှိ နေရာလုထားသော စာရင်း (1-60) ကြည့်ရန်")
async def slots_list(interaction: discord.Interaction):
    slots = db["slots"]
    if not slots:
        await interaction.response.send_message("📋 လက်ရှိ နေရာလုထားသူ မရှိသေးပါ။", ephemeral=True)
        return

    sorted_slots = sorted(slots.items(), key=lambda x: int(x[0]))
    lines = [f"✦ **#{k}** — <@{v}>" for k, v in sorted_slots]
    embed = discord.Embed(
        title=f"👑 DOMINION MM • SLOTS ({len(slots)}/60)",
        description="\n".join(lines)[:4000],
        color=0xC0C0C0,
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="reset_slots", description="Slot စာရင်းအားလုံး ပြန်ရှင်းရန် (Admin)")
@app_commands.checks.has_permissions(administrator=True)
async def reset_slots(interaction: discord.Interaction):
    db["slots"] = {}
    save_data(db)
    await interaction.response.send_message("♻️ Slot စာရင်းအားလုံး ပြန်ရှင်းပြီးပါပြီ။", ephemeral=True)


# ==========================================
# 7. EVENT & CALENDAR (WITH IMAGE SUPPORT)
# ==========================================
@bot.tree.command(name="event", description="Event အသစ်တင်ရန် (ပုံထည့်လို့ရသည်)")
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
    image_file: discord.Attachment = None,
    image_url: str = None,
):
    img = image_file.url if image_file else image_url

    event_data = {
        "title": title,
        "date": date,
        "description": description,
        "image": img,
    }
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


@bot.tree.command(name="calendar", description="Event Calendar ကြည့်ရန်")
async def calendar(interaction: discord.Interaction):
    events = db["events"]
    if not events:
        await interaction.response.send_message("🗓 လက်ရှိ Event မရှိသေးပါ။", ephemeral=True)
        return

    embeds = []
    for ev in events[-5:]:
        embed = discord.Embed(
            title=f"🗓 {ev['title']}",
            description=f"**Date:** {ev['date']}\n{ev['description']}",
            color=0xC0C0C0,
        )
        if ev.get("image"):
            embed.set_image(url=ev["image"])
        embeds.append(embed)

    await interaction.response.send_message(embeds=embeds)


@bot.tree.command(name="clear_events", description="Calendar Event အားလုံး ရှင်းရန် (Admin)")
@app_commands.checks.has_permissions(administrator=True)
async def clear_events(interaction: discord.Interaction):
    db["events"] = []
    save_data(db)
    await interaction.response.send_message("🗑️ Calendar Event အားလုံး ရှင်းပြီးပါပြီ။", ephemeral=True)


# ==========================================
# 8. ADMIN & UTILITY COMMANDS
# ==========================================
@bot.tree.command(name="ticket", description="Ticket Panel ပို့ရန် (Admin)")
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


@bot.tree.command(name="embed", description="Card ပုံစံ စာပို့ရန် (Staff)")
@app_commands.checks.has_permissions(manage_messages=True)
async def custom_embed(
    interaction: discord.Interaction,
    title: str,
    description: str,
    image_file: discord.Attachment = None,
    image_url: str = None,
):
    embed = discord.Embed(title=f"✦ {title}", description=description, color=0xC0C0C0)
    img = image_file.url if image_file else image_url
    if img:
        embed.set_image(url=img)
    if interaction.channel:
        await interaction.channel.send(embed=embed)
    await interaction.response.send_message("✅ Embed ပို့ပြီးပါပြီ။", ephemeral=True)


@bot.tree.command(name="announce", description="ကြေညာချက်ပို့ရန် (Admin)")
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
    image_file: discord.Attachment = None,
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


@bot.tree.command(name="say", description="Bot နာမည်နဲ့ စာပို့ရန် (Staff)")
@app_commands.checks.has_permissions(manage_messages=True)
async def say(interaction: discord.Interaction, message: str):
    if interaction.channel:
        await interaction.channel.send(message)
    await interaction.response.send_message("✅ ပို့ပြီးပါပြီ။", ephemeral=True)


@bot.tree.command(name="clear", description="စာဟောင်းများ ဖျက်ရန် (Staff)")
@app_commands.checks.has_permissions(manage_messages=True)
async def clear(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount) if interaction.channel else []
    await interaction.followup.send(f"🧹 စာ **{len(deleted)}** စောင် ဖျက်ပြီးပါပြီ။", ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "⛔ Admin/Staff permission လိုအပ်ပါတယ်။"
    else:
        msg = f"⚠️ Error: {error}"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


# ==========================================
# 9. RUN BOT (WITH AUTO-RETRY) + FLASK PORT
# ==========================================
def run_discord_bot(token: str):
    backoff = 5
    while True:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            print("[BOT] Starting Discord client...")
            bot.run(token)
            backoff = 5
        except discord.LoginFailure as e:
            print(f"[BOT] Invalid token (LoginFailure): {e}")
            time.sleep(60)
        except Exception as e:
            print(f"[BOT] Crashed, retrying in {backoff}s: {e}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
        finally:
            try:
                loop.close()
            except Exception:
                pass


if __name__ == "__main__":
    token = (os.environ.get("TOKEN") or os.environ.get("DISCORD_TOKEN") or "").strip()
    if not token:
        print("[ERROR] Missing TOKEN or DISCORD_TOKEN environment variable.")
        raise SystemExit(1)

    bot_thread = threading.Thread(target=run_discord_bot, args=(token,), daemon=True)
    bot_thread.start()

    port = int(os.environ.get("PORT", 8080))
    print(f"[WEB] Binding Flask server on 0.0.0.0:{port}")
    app.run(host="0.0.0.0", port=port, use_reloader=False)
