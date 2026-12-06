import asyncio
import os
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
    web_server_started = True

    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


def build_reserve_embed(data: dict) -> discord.Embed:
    game = data["game"]
    label = data["label"]
    empty_text = data["empty_text"]
    slots: list[int | None] = data["slots"]
    note = data.get("note", "")

    total = len(slots)
    available_count = sum(1 for u in slots if u is None)

    lines = []
    for idx, user_id in enumerate(slots, start=1):
        assignee = empty_text if user_id is None else f"<@{user_id}>"
        lines.append(f"**{label} {idx}** - {assignee}")

    description = "\n".join(lines)
    if len(description) > 3900:
        description = description[:3880] + "\n..."

    embed = discord.Embed(
        title=f"{game} — Reservation Board",
        description=description,
        color=discord.Color.blurple(),
    )
    if note:
        embed.add_field(name="Info / Time", value=note, inline=False)
    embed.add_field(name="Available", value=f"{available_count}/{total}", inline=False)
    return embed


class SlotSelect(discord.ui.Select):
    def __init__(self, message_id: int, page: int, total_slots: int, label: str):
        self.message_id = message_id
        self.page = page

        start_idx = page * 25
        end_idx = min(start_idx + 25, total_slots)

        options = [
            discord.SelectOption(
                label=f"{label} {i}",
                value=str(i - 1),
                description=f"Claim {label} {i}",
            )
            for i in range(start_idx + 1, end_idx + 1)
        ]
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

        slot_idx = int(self.values[0])
        slots = data["slots"]
        user_id = interaction.user.id

        if slots[slot_idx] == user_id:
            slots[slot_idx] = None
            msg = f"Removed your reservation from **{data['label']} {slot_idx + 1}**."
        elif slots[slot_idx] is None:
            for i, u in enumerate(slots):
                if u == user_id:
                    slots[i] = None
            slots[slot_idx] = user_id
            msg = f"Reserved **{data['label']} {slot_idx + 1}**."
        else:
            await interaction.response.send_message(
                f"**{data['label']} {slot_idx + 1}** is already taken.",
                ephemeral=True,
            )
            return

        new_embed = build_reserve_embed(data)
        await interaction.response.edit_message(embed=new_embed, view=self.view)
        await interaction.followup.send(msg, ephemeral=True)


class ReserveView(discord.ui.View):
    def __init__(self, message_id: int, total_slots: int, label: str, page: int = 0):
        super().__init__(timeout=None)
        self.message_id = message_id
        self.total_slots = total_slots
        self.label = label
        self.page = page
        self.add_item(SlotSelect(message_id, page, total_slots, label))


@tree.command(name="reserve", description="Create a slot reservation board")
@app_commands.describe(
    game="Game or session name",
    slots="Number of slots (1-25)",
    label="Slot label (default: Player)",
    note="Optional info or time",
)
async def reserve_cmd(
    interaction: discord.Interaction,
    game: str,
    slots: app_commands.Range[int, 1, 25] = 5,
    label: str = "Player",
    note: str = "",
):
    data = {
        "game": game,
        "label": label,
        "empty_text": "Nobody",
        "slots": [None] * slots,
        "note": note,
    }
    temp_embed = build_reserve_embed(data)
    msg = await interaction.response.send_message(embed=temp_embed)
    sent = await interaction.original_response()

    data["message_id"] = sent.id
    RESERVATIONS[sent.id] = data
    view = ReserveView(sent.id, slots, label, page=0)
    await sent.edit(embed=build_reserve_embed(data), view=view)


@tree.command(name="event", description="Add or list events for #events")
@app_commands.describe(
    title="Event title",
    time="Event date and time",
)
async def event_cmd(interaction: discord.Interaction, title: str, time: str = ""):
    entry = {"title": title, "time": time, "by": interaction.user.display_name}
    EVENTS.append(entry)

    embed = discord.Embed(title="Events List", color=discord.Color.green())
    for idx, ev in enumerate(EVENTS[-10:], start=1):
        val = f"Time: {ev['time']}" if ev["time"] else "Time: TBD"
        embed.add_field(name=f"{idx}. {ev['title']}", value=f"{val} • Host: {ev['by']}", inline=False)

    await interaction.response.send_message(embed=embed)


@tree.command(name="calendar", description="Add or view schedule items for #calendar")
@app_commands.describe(
    date="Date (e.g. Dec 7)",
    item="Schedule item",
)
async def calendar_cmd(interaction: discord.Interaction, date: str, item: str):
    CALENDAR_ITEMS.append({"date": date, "item": item})

    embed = discord.Embed(title="Calendar Schedule", color=discord.Color.gold())
    for idx, cal in enumerate(CALENDAR_ITEMS[-15:], start=1):
        embed.add_field(name=f"{cal['date']} — {cal['item']}", value=f"Schedule #{idx}", inline=False)

    await interaction.response.send_message(embed=embed)


@client.event
async def on_ready():
    global synced_once
    await start_keep_alive_server()
    print(f"Logged in as {client.user} (ID: {client.user.id})")


@client.event
async def on_message(message: discord.Message):
    global synced_once
    if message.author.bot:
        return
    if message.content.strip() == "!sync" and not synced_once:
        synced_once = True
        await tree.sync()
        await message.channel.send("Slash commands synced.")


async def main():
    token = os.environ.get("DISCORD_TOKEN") or os.environ.get("TOKEN")
    if not token:
        raise RuntimeError("Missing DISCORD_TOKEN environment variable in Render.")

    while True:
        try:
            async with client:
                await client.start(token)
        except discord.HTTPException as e:
            if e.status == 429:
                print("Hit Discord 429 rate limit. Sleeping 120s before retry...")
                await asyncio.sleep(120)
            else:
                print(f"HTTPException: {e}. Retrying in 30s...")
                await asyncio.sleep(30)
        except Exception as e:
            print(f"Unexpected error: {e}. Retrying in 20s...")
            await asyncio.sleep(20)


if __name__ == "__main__":
    asyncio.run(main())
