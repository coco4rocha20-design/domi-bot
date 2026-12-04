import asyncio
import os
from aiohttp import web
import discord
from discord import app_commands

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

web_server_started = False


async def health_check(request):
    return web.Response(text="Domi is alive")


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


async def keep_awake_loop():
    await asyncio.sleep(300)


# -------------------------
# RESERVE DROPDOWN SYSTEM
# -------------------------
# Key: message_id -> dict holding reservation state
RESERVATIONS: dict[int, dict] = {}


def build_reserve_embed(data: dict) -> discord.Embed:
    game = data["game"]
    label = data["label"]
    empty_text = data["empty_text"]
    slots: list[int | None] = data["slots"]
    note = data.get("note")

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
        title=f"🎮 {game} — Reservation Board",
        description=description,
        color=discord.Color.blurple(),
    )
    if note:
        embed.add_field(name="Info / Time", value=note, inline=False)
    embed.add_field(name="Available", value=f"{available_count}/{total}", inline=True)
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

        placeholder = (
            f"Select the slot you want to reserve ({start_idx + 1}-{end_idx})..."
            if total_slots > 25
            else "Select the slot you want to reserve..."
        )

        super().__init__(
            custom_id=f"reserve_select:{message_id}:p{page}",
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        msg_id = interaction.message.id if interaction.message else self.message_id
        data = RESERVATIONS.get(msg_id)

        if not data:
            await interaction.response.send_message(
                "⚠️ This reservation board state is no longer in memory (e.g. after a restart). Please run `/reserve` again or keep the bot running.",
                ephemeral=True,
            )
            return

        slot_index = int(self.values[0])
        slots: list[int | None] = data["slots"]
        label: str = data["label"]
        user_id = interaction.user.id
        current_owner = slots[slot_index]

        # Check if this user already owns a slot on this board
        existing_slot_index = next((i for i, uid in enumerate(slots) if uid == user_id), None)

        if existing_slot_index is not None:
            if existing_slot_index == slot_index:
                await interaction.response.send_message(
                    f"🔒 **{label} {slot_index + 1}** is already locked to you! You cannot release a claimed slot.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"❌ You already claimed **{label} {existing_slot_index + 1}**. One person can only claim **1 slot**!",
                    ephemeral=True,
                )
            return

        if current_owner is not None:
            await interaction.response.send_message(
                f"❌ **{label} {slot_index + 1}** is already taken by <@{current_owner}>.",
                ephemeral=True,
            )
            return

        # Claim the slot permanently (no release)
        slots[slot_index] = user_id
        new_embed = build_reserve_embed(data)
        await interaction.response.edit_message(embed=new_embed, view=self.view)
        await interaction.followup.send(
            f"✅ You claimed **{label} {slot_index + 1}**! (Locked — cannot be released)",
            ephemeral=True,
        )


class PageToggleButton(discord.ui.Button):
    def __init__(self, message_id: int, current_page: int):
        next_page = 1 if current_page == 0 else 0
        button_label = "Slots 26–30 ▶" if current_page == 0 else "◀ Slots 1–25"
        super().__init__(
            style=discord.ButtonStyle.secondary,
            label=button_label,
            custom_id=f"reserve_page:{message_id}:{next_page}",
        )
        self.message_id = message_id
        self.next_page = next_page

    async def callback(self, interaction: discord.Interaction):
        msg_id = interaction.message.id if interaction.message else self.message_id
        data = RESERVATIONS.get(msg_id)
        if not data:
            await interaction.response.send_message(
                "⚠️ Board state not found. Create a new `/reserve` board.",
                ephemeral=True,
            )
            return

        new_view = ReserveView(
            message_id=msg_id,
            total_slots=len(data["slots"]),
            label=data["label"],
            page=self.next_page,
        )
        await interaction.response.edit_message(view=new_view)


class ReserveView(discord.ui.View):
    def __init__(self, message_id: int, total_slots: int, label: str, page: int = 0):
        super().__init__(timeout=None)
        self.add_item(SlotSelect(message_id=message_id, page=page, total_slots=total_slots, label=label))
        if total_slots > 25:
            self.add_item(PageToggleButton(message_id=message_id, current_page=page))


# -------------------------
# SLASH COMMANDS
# -------------------------
@tree.command(name="reserve", description="Create an interactive slot reservation board (1-30 slots)")
@app_commands.describe(
    game="Game name (e.g. MLBB, NTE)",
    slots="Number of slots (1 to 30)",
    label="Slot label prefix (default: Player, or type Model, Role, etc.)",
    empty_text="Text for vacant slots (default: Nobody)",
    note="Optional time or match note",
)
async def reserve(
    interaction: discord.Interaction,
    game: str,
    slots: app_commands.Range[int, 1, 30],
    label: str = "Player",
    empty_text: str = "Nobody",
    note: str | None = None,
):
    clean_label = label.strip()[:30] if label.strip() else "Player"
    clean_empty = empty_text.strip()[:30] if empty_text.strip() else "Nobody"

    placeholder_data = {
        "game": game.strip(),
        "label": clean_label,
        "empty_text": clean_empty,
        "slots": [None] * slots,
        "note": note.strip() if note else None,
    }

    temp_view = ReserveView(message_id=0, total_slots=slots, label=clean_label, page=0)
    await interaction.response.send_message(
        embed=build_reserve_embed(placeholder_data),
        view=temp_view,
    )
    msg = await interaction.original_response()

    RESERVATIONS[msg.id] = placeholder_data
    final_view = ReserveView(message_id=msg.id, total_slots=slots, label=clean_label, page=0)
    client.add_view(final_view, message_id=msg.id)
    await msg.edit(view=final_view)


@tree.command(name="event", description="Announce a server event")
@app_commands.describe(title="Event title", details="Event details")
async def event(interaction: discord.Interaction, title: str, details: str):
    embed = discord.Embed(
        title=f"📢 {title}",
        description=details,
        color=discord.Color.gold(),
    )
    await interaction.response.send_message(embed=embed)


@tree.command(name="calendar", description="Post a game schedule / calendar note")
@app_commands.describe(schedule="Schedule details")
async def calendar(interaction: discord.Interaction, schedule: str):
    embed = discord.Embed(
        title="🗓️ Game Calendar",
        description=schedule,
        color=discord.Color.green(),
    )
    await interaction.response.send_message(embed=embed)


@client.event
async def on_ready():
    await start_keep_alive_server()
    asyncio.create_task(keep_awake_loop())
    await tree.sync()
    print(f"Logged in as {client.user}")


token = os.environ.get("DISCORD_TOKEN")
if not token:
    raise RuntimeError("DISCORD_TOKEN environment variable is not set.")

client.run(token)
                
