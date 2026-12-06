import asyncio
import os
import traceback
from aiohttp import web
import discord
from discord import app_commands

intents = discord.Intents.default()
intents.message_content = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

web_server_started = False
synced_once = False

# message_id -> dict
RESERVATIONS: dict[int, dict] = {}
EVENTS: list[dict] = []
CALENDAR_ITEMS: list[dict] = []


async def health_check(request):
    return web.Response(text="Domi bot is alive")


async def start_keep_alive_server():
    global web_server_started
    if web_server_started:
        return
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    web_server_started = True
    print(f"Web health server listening on port {port}", flush=True)


# ---------------------------------------------------------
# RESERVATION SYSTEM
# ---------------------------------------------------------
def build_reserve_embed(data: dict) -> discord.Embed:
    game = data["game"]
    slots: list[int | None] = data["slots"]
    note = data.get("note", "")

    total = len(slots)
    available_count = sum(1 for u in slots if u is None)

    lines = []
    for idx, user_id in enumerate(slots, start=1):
        if user_id is None:
            lines.append(f"`{idx:02d}.` *Available*")
        else:
            lines.append(f"`{idx:02d}.` <@{user_id}>")

    description = "\n".join(lines)
    if len(description) > 3900:
        description = description[:3880] + "\n..."

    embed = discord.Embed(
        title=f"{game} - Reservation Board",
        description=description,
        color=discord.Color.blurple(),
    )
    if note:
        embed.add_field(name="Info / Time", value=note, inline=False)
    embed.add_field(
        name="Available",
        value=f"{available_count}/{total}",
        inline=False,
    )
    return embed


class SlotSelect(discord.ui.Select):
    def __init__(self, message_id: int, page: int, slots: list[int | None]):
        self.message_id = message_id
        self.page = page
        per_page = 25
        start_idx = page * per_page
        end_idx = min(start_idx + per_page, len(slots))

        options = []
        for idx in range(start_idx, end_idx):
            user_id = slots[idx]
            label = f"Slot {idx + 1}" + (" (Taken)" if user_id is not None else " (Free)")
            options.append(
                discord.SelectOption(
                    label=label,
                    value=str(idx),
                )
            )

        super().__init__(
            placeholder="Select the slot you want to reserve...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id=f"slot_select:{message_id}:{page}",
        )

    async def callback(self, interaction: discord.Interaction):
        data = RESERVATIONS.get(self.message_id)
        if not data:
            await interaction.response.send_message(
                "Reservation board data not found. Please run /reserve again.",
                ephemeral=True,
            )
            return

        slot_index = int(self.values[0])
        slots = data["slots"]
        current_owner = slots[slot_index]
        user_id = interaction.user.id

        if current_owner is None:
            slots[slot_index] = user_id
            msg = f"Reserved **Slot {slot_index + 1}**."
        elif current_owner == user_id:
            slots[slot_index] = None
            msg = f"Released **Slot {slot_index + 1}**."
        else:
            await interaction.response.send_message(
                f"Slot {slot_index + 1} is already taken by <@{current_owner}>.",
                ephemeral=True,
            )
            return

        await interaction.response.edit_message(embed=build_reserve_embed(data))
        await interaction.followup.send(msg, ephemeral=True)


class ReserveView(discord.ui.View):
    def __init__(self, message_id: int, slots: list[int | None]):
        super().__init__(timeout=None)
        self.message_id = message_id
        total_pages = max(1, (len(slots) + 24) // 25)
        for p in range(min(total_pages, 4)):
            self.add_item(SlotSelect(message_id=message_id, page=p, slots=slots))


@tree.command(name="reserve", description="Create a slot reservation board")
@app_commands.describe(
    game="Event or game name",
    slots="Number of slots (1-50)",
    note="Optional time or info note",
)
async def reserve_cmd(
    interaction: discord.Interaction,
    game: str,
    slots: app_commands.Range[int, 1, 50],
    note: str = "",
):
    data = {
        "game": game,
        "slots": [None] * slots,
        "note": note,
    }
    embed = build_reserve_embed(data)
    await interaction.response.send_message(embed=embed)
    sent_msg = await interaction.original_response()
    RESERVATIONS[sent_msg.id] = data
    view = ReserveView(message_id=sent_msg.id, slots=data["slots"])
    await sent_msg.edit(view=view)


# ---------------------------------------------------------
# EVENTS & CALENDAR
# ---------------------------------------------------------
@tree.command(name="event", description="Add or list events")
@app_commands.describe(title="Event title (leave empty to list events)")
async def event_cmd(interaction: discord.Interaction, title: str = ""):
    if not title.strip():
        if not EVENTS:
            await interaction.response.send_message("No events scheduled yet.", ephemeral=True)
            return
        desc = "\n".join(f"• **{e['title']}** (by <@{e['by']}>)" for e in EVENTS[-20:])
        embed = discord.Embed(title="Events", description=desc, color=discord.Color.gold())
        await interaction.response.send_message(embed=embed)
        return

    EVENTS.append({"title": title.strip(), "by": interaction.user.id})
    await interaction.response.send_message(f"Added event: **{title.strip()}**")


@tree.command(name="calendar", description="Add or view calendar schedule items")
@app_commands.describe(item="Schedule item (leave empty to view calendar)")
async def calendar_cmd(interaction: discord.Interaction, item: str = ""):
    if not item.strip():
        if not CALENDAR_ITEMS:
            await interaction.response.send_message("Calendar is empty.", ephemeral=True)
            return
        desc = "\n".join(f"• {c['item']} (<@{c['by']}>)" for c in CALENDAR_ITEMS[-20:])
        embed = discord.Embed(title="Calendar", description=desc, color=discord.Color.teal())
        await interaction.response.send_message(embed=embed)
        return

    CALENDAR_ITEMS.append({"item": item.strip(), "by": interaction.user.id})
    await interaction.response.send_message(f"Added to calendar: **{item.strip()}**")


# ---------------------------------------------------------
# EVENTS & RUN LOOP
# ---------------------------------------------------------
@client.event
async def on_ready():
    print(f"Logged in as {client.user} (ID: {client.user.id})", flush=True)


@client.event
async def on_message(message: discord.Message):
    global synced_once
    if message.author.bot:
        return
    if message.content.strip() == "!sync":
        try:
            synced = await tree.sync()
            synced_once = True
            await message.channel.send(f"Synced {len(synced)} slash commands.")
        except Exception as e:
            await message.channel.send(f"Sync failed: `{e}`")


async def main():
    # Start HTTP server FIRST so Render detects an open port immediately
    await start_keep_alive_server()

    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        print("ERROR: DISCORD_TOKEN environment variable is missing!", flush=True)
        while True:
            await asyncio.sleep(60)

    while True:
        try:
            print("Starting Discord client...", flush=True)
            await client.start(token)
        except discord.HTTPException as e:
            if e.status == 429:
                print("Hit Discord 429 rate limit. Waiting 120s before retry...", flush=True)
                await asyncio.sleep(120)
            else:
                print(f"Discord HTTPException ({e.status}): {e}. Retrying in 30s...", flush=True)
                await asyncio.sleep(30)
        except Exception:
            print("Unexpected error in bot loop:", flush=True)
            traceback.print_exc()
            await asyncio.sleep(30)


if __name__ == "__main__":
    asyncio.run(main())
