import os
import json
import threading
import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask

# ==========================================
# 1. 24/7 KEEP-ALIVE SERVER (FOR RENDER)
# ==========================================
app = Flask(__name__)

@app.route("/")
def home():
    return "DOMINION MM Bot is running 24/7!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def keep_alive():
    t = threading.Thread(target=run_web)
    t.daemon = True
    t.start()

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

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"slots": {}, "events": []}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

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
        custom_id="dominion_close_ticket"
    )
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Closing ticket...", ephemeral=True)
        await interaction.channel.delete(reason=f"Closed by {interaction.user}")

class OpenTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Open Ticket",
        style=discord.ButtonStyle.secondary,
        custom_id="dominion_open_ticket"
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = interaction.user
        channel_name = f"ticket-{user.name.lower().replace(' ', '-')}"

        existing = discord.utils.get(guild.text_channels, name=channel_name)
        if existing:
            await interaction.response.send_message(
                f"Open ticket exists: {existing.mention}", ephemeral=True
            )
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }

        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            overwrites=overwrites,
            reason=f"Ticket created by {user}"
        )

        embed = discord.Embed(
            title="DOMINION MM - SUPPORT TICKET",
            description=f"Hello {user.mention}. Please write your request here. Admin will reply soon.",
            color=0xC0C0C0
        )
        await ticket_channel.send(content=user.mention, embed=embed, view=CloseTicketView())
        await interaction.response.send_message(
            f"Ticket opened: {ticket_channel.mention}", ephemeral=True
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
        print(f"Logged in as {bot.user} | Synced {len(synced)} commands.")
    except Exception as e:
        print(f"Sync error: {e}")

# ==========================================
# 6. SLOT RESERVATION (1-60, LOCKED)
# ==========================================
@bot.tree.command(name="reserve", description="Reserve slot 1-60 (locked, no exit or change)")
@app_commands.describe(slot="Slot number (1 - 60)")
async def reserve(interaction: discord.Interaction, slot: app_commands.Range[int, 1, 60]):
    slots = db["slots"]
    user_id = str(interaction.user.id)
    slot_key = str(slot)

    for existing_slot, owner_id in slots.items():
        if owner_id == user_id:
            await interaction.response.send_message(
                f"{interaction.user.mention} already reserved Slot #{existing_slot}. Exit or change is not allowed.",
                ephemeral=True
            )
            return

    if slot_key in slots:
        await interaction.response.send_message(
            f"Slot #{slot} is already taken by <@{slots[slot_key]}>.",
            ephemeral=True
        )
        return

    slots[slot_key] = user_id
    save_data(db)

    embed = discord.Embed(
        title="DOMINION MM - SLOT RESERVED",
        description=f"{interaction.user.mention} reserved Slot #{slot}. (Locked)",
        color=0xC0C0C0
    )
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="slots", description="View reserved slots (1-60)")
async def slots_list(interaction: discord.Interaction):
    slots = db["slots"]
    if not slots:
        await interaction.response.send_message("No slots reserved yet.", ephemeral=True)
        return

    sorted_slots = sorted(slots.items(), key=lambda x: int(x[0]))
    lines = [f"#{k} - <@{v}>" for k, v in sorted_slots]
    embed = discord.Embed(
        title=f"DOMINION MM - SLOTS ({len(slots)}/60)",
        description="\n".join(lines)[:4000],
        color=0xC0C0C0
    )
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="reset_slots", description="Reset all slots (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
async def reset_slots(interaction: discord.Interaction):
    db["slots"] = {}
    save_data(db)
    await interaction.response.send_message("All slots reset.", ephemeral=True)

# ==========================================
# 7. EVENT & CALENDAR (WITH IMAGE SUPPORT)
# ==========================================
@bot.tree.command(name="event", description="Create event with optional image")
@app_commands.describe(
    title="Event title",
    date="Date and time",
    description="Event details",
    image_file="Upload image file (optional)",
    image_url="Image URL (optional)"
)
async def create_event(
    interaction: discord.Interaction,
    title: str,
    date: str,
    description: str,
    image_file: discord.Attachment = None,
    image_url: str = None
):
    img = image_file.url if image_file else image_url

    event_data = {
        "title": title,
        "date": date,
        "description": description,
        "image": img
    }
    db["events"].append(event_data)
    save_data(db)

    embed = discord.Embed(
        title=f"DOMINION MM - {title}",
        description=f"Date: {date}\n\n{description}",
        color=0xC0C0C0
    )
    if img:
        embed.set_image(url=img)

    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="calendar", description="View event calendar")
async def calendar(interaction: discord.Interaction):
    events = db["events"]
    if not events:
        await interaction.response.send_message("No events found.", ephemeral=True)
        return

    embeds = []
    for ev in events[-5:]:
        embed = discord.Embed(
            title=f"EVENT: {ev['title']}",
            description=f"Date: {ev['date']}\n{ev['description']}",
            color=0xC0C0C0
        )
        if ev.get("image"):
            embed.set_image(url=ev["image"])
        embeds.append(embed)

    await interaction.response.send_message(embeds=embeds)

@bot.tree.command(name="clear_events", description="Clear all calendar events (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
async def clear_events(interaction: discord.Interaction):
    db["events"] = []
    save_data(db)
    await interaction.response.send_message("All events cleared.", ephemeral=True)

# ==========================================
# 8. ADMIN & UTILITY COMMANDS
# ==========================================
@bot.tree.command(name="ticket", description="Send ticket panel (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
async def ticket_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="DOMINION MM - SUPPORT",
        description="Click Open Ticket to contact admin privately.",
        color=0xC0C0C0
    )
    await interaction.channel.send(embed=embed, view=OpenTicketView())
    await interaction.response.send_message("Ticket panel sent.", ephemeral=True)

@bot.tree.command(name="embed", description="Send custom embed (Staff only)")
@app_commands.checks.has_permissions(manage_messages=True)
async def custom_embed(
    interaction: discord.Interaction,
    title: str,
    description: str,
    image_file: discord.Attachment = None,
    image_url: str = None
):
    embed = discord.Embed(title=title, description=description, color=0xC0C0C0)
    img = image_file.url if image_file else image_url
    if img:
        embed.set_image(url=img)
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("Embed sent.", ephemeral=True)

@bot.tree.command(name="announce", description="Send announcement (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(ping=[
    app_commands.Choice(name="No Ping", value="none"),
    app_commands.Choice(name="@everyone", value="everyone"),
    app_commands.Choice(name="@here", value="here"),
])
async def announce(
    interaction: discord.Interaction,
    title: str,
    message: str,
    ping: app_commands.Choice[str],
    image_file: discord.Attachment = None
):
    ping_text = ""
    if ping.value == "everyone":
        ping_text = "@everyone"
    elif ping.value == "here":
        ping_text = "@here"

    embed = discord.Embed(title=f"DOMINION MM - {title}", description=message, color=0xC0C0C0)
    if image_file:
        embed.set_image(url=image_file.url)

    await interaction.channel.send(content=ping_text or None, embed=embed)
    await interaction.response.send_message("Announcement sent.", ephemeral=True)

@bot.tree.command(name="say", description="Send message as bot (Staff only)")
@app_commands.checks.has_permissions(manage_messages=True)
async def say(interaction: discord.Interaction, message: str):
    await interaction.channel.send(message)
    await interaction.response.send_message("Message sent.", ephemeral=True)

@bot.tree.command(name="clear", description="Delete recent messages (Staff only)")
@app_commands.checks.has_permissions(manage_messages=True)
async def clear(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"Deleted {len(deleted)} messages.", ephemeral=True)

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("Admin/Staff permission required.", ephemeral=True)
    else:
        msg = f"Error: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

# ==========================================
# 9. RUN BOT
# ==========================================
if __name__ == "__main__":
    keep_alive()
    token = os.environ.get("TOKEN") or os.environ.get("DISCORD_TOKEN")
    if not token:
        raise ValueError("Environment variable TOKEN (or DISCORD_TOKEN) is missing.")
    bot.run(token)
