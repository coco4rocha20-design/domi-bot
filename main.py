import json
import os
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("reservations_data.json")

intents = discord.Intents.default()
intents.message_content = True


def load_saved_boards() -> dict:
    if not DATA_FILE.exists():
        return {}
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_boards_data(data: dict) -> None:
    DATA_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def clamp_slots(slots: int | None) -> int:
    if slots is None or slots <= 0:
        return 60
    return max(1, min(60, slots))


def build_board_embed(board: dict) -> discord.Embed:
    kind = board.get("kind", "reservation")
    title = board.get("title") or "DOMINION MM"
    max_slots = clamp_slots(board.get("slots", 60))

    unique_players: list[int] = []
    for uid in board.get("players", []):
        try:
            uid_int = int(uid)
            if uid_int not in unique_players:
                unique_players.append(uid_int)
        except (ValueError, TypeError):
            continue
    board["players"] = unique_players[:max_slots]

    lines: list[str] = []
    if board.get("date"):
        lines.append(f"Date: {board['date']}")
    if board.get("time"):
        lines.append(f"Time: {board['time']}")
    if board.get("notes"):
        lines.append(f"Note: {board['notes']}")

    lines.append(f"Slots: {len(board['players'])}/{max_slots}")
    lines.append("")

    if board["players"]:
        for idx, uid in enumerate(board["players"], start=1):
            lines.append(f"`{idx:02d}.` <@{uid}>")
    else:
        lines.append("_Empty_")

    color_map = {
        "event": discord.Color.from_rgb(120, 80, 220),
        "calendar": discord.Color.from_rgb(45, 130, 210),
        "reservation": discord.Color.from_rgb(43, 45, 49),
    }

    embed = discord.Embed(
        title=title,
        description="\n".join(lines),
        color=color_map.get(kind, discord.Color.from_rgb(43, 45, 49)),
    )

    image_url = (board.get("image_url") or "").strip()
    if image_url.startswith(("http://", "https://")):
        embed.set_image(url=image_url)

    embed.set_footer(text="DOMINION MM • 1 spot per user")
    return embed


class ReservationView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Join",
        style=discord.ButtonStyle.success,
        emoji="✅",
        custom_id="dominion_claim_spot_v1",
    )
    async def claim_spot(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = load_saved_boards()
        msg_id = str(interaction.message.id)
        board = data.get(msg_id)

        if not isinstance(board, dict):
            await interaction.response.send_message("Board not found.", ephemeral=True)
            return

        max_slots = clamp_slots(board.get("slots", 60))
        board["slots"] = max_slots
        players: list[int] = [int(x) for x in board.get("players", [])]
        user_id = interaction.user.id

        if user_id in players:
            spot_num = players.index(user_id) + 1
            await interaction.response.send_message(
                f"Already in slot #{spot_num}.",
                ephemeral=True,
            )
            return

        if len(players) >= max_slots:
            await interaction.response.send_message("Slots are full.", ephemeral=True)
            return

        players.append(user_id)
        board["players"] = players
        data[msg_id] = board
        save_boards_data(data)

        await interaction.response.edit_message(embed=build_board_embed(board), view=self)

    @discord.ui.button(
        label="Leave",
        style=discord.ButtonStyle.secondary,
        emoji="✖️",
        custom_id="dominion_leave_spot_v1",
    )
    async def leave_spot(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = load_saved_boards()
        msg_id = str(interaction.message.id)
        board = data.get(msg_id)

        if not isinstance(board, dict):
            await interaction.response.send_message("Board not found.", ephemeral=True)
            return

        players: list[int] = [int(x) for x in board.get("players", [])]
        user_id = interaction.user.id

        if user_id not in players:
            await interaction.response.send_message("Not in the list.", ephemeral=True)
            return

        players.remove(user_id)
        board["players"] = players
        data[msg_id] = board
        save_boards_data(data)

        await interaction.response.edit_message(embed=build_board_embed(board), view=self)


class DominionBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(ReservationView())
        await self.tree.sync()


bot = DominionBot()


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


async def create_board_message(
    interaction: discord.Interaction,
    kind: str,
    title: str,
    date: str = "",
    time: str = "",
    slots: int = 60,
    notes: str = "",
    image_url: str = "",
    target_channel: discord.TextChannel | None = None,
):
    safe_slots = clamp_slots(slots)
    board = {
        "kind": kind,
        "title": title.strip() or "DOMINION MM",
        "date": date.strip(),
        "time": time.strip(),
        "slots": safe_slots,
        "notes": notes.strip(),
        "image_url": image_url.strip(),
        "players": [],
    }

    embed = build_board_embed(board)
    view = ReservationView()

    if target_channel and isinstance(target_channel, discord.TextChannel):
        sent_msg = await target_channel.send(embed=embed, view=view)
        await interaction.response.send_message(
            f"Posted in {target_channel.mention} (`{sent_msg.id}`)",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(embed=embed, view=view)
        sent_msg = await interaction.original_response()

    data = load_saved_boards()
    data[str(sent_msg.id)] = board
    save_boards_data(data)


@bot.tree.command(name="reserve", description="Create a reservation board (1-60)")
async def reserve_cmd(
    interaction: discord.Interaction,
    title: str,
    slots: int = 20,
    date: str = "",
    time: str = "",
    notes: str = "",
    image_url: str = "",
    channel: discord.TextChannel | None = None,
):
    await create_board_message(
        interaction=interaction,
        kind="reservation",
        title=title,
        date=date,
        time=time,
        slots=slots,
        notes=notes,
        image_url=image_url,
        target_channel=channel,
    )


@bot.tree.command(name="event", description="Create an event post")
async def event_cmd(
    interaction: discord.Interaction,
    title: str,
    date: str = "",
    time: str = "",
    slots: int = 60,
    notes: str = "",
    image_url: str = "",
    channel: discord.TextChannel | None = None,
):
    await create_board_message(
        interaction=interaction,
        kind="event",
        title=title,
        date=date,
        time=time,
        slots=slots,
        notes=notes,
        image_url=image_url,
        target_channel=channel,
    )


@bot.tree.command(name="calendar", description="Create a calendar schedule post")
async def calendar_cmd(
    interaction: discord.Interaction,
    title: str,
    date: str = "",
    time: str = "",
    slots: int = 60,
    notes: str = "",
    image_url: str = "",
    channel: discord.TextChannel | None = None,
):
    await create_board_message(
        interaction=interaction,
        kind="calendar",
        title=title,
        date=date,
        time=time,
        slots=slots,
        notes=notes,
        image_url=image_url,
        target_channel=channel,
    )


@bot.tree.command(name="delete_board", description="Delete a board cleanly by message ID")
async def delete_board_cmd(interaction: discord.Interaction, message_id: str):
    msg_id_clean = message_id.strip()
    data = load_saved_boards()

    removed = False
    if msg_id_clean in data:
        del data[msg_id_clean]
        save_boards_data(data)
        removed = True

    deleted = False
    if msg_id_clean.isdigit() and interaction.channel:
        try:
            msg = await interaction.channel.fetch_message(int(msg_id_clean))
            await msg.delete()
            deleted = True
        except Exception:
            deleted = False

    if removed or deleted:
        await interaction.response.send_message(f"Deleted `{msg_id_clean}`.", ephemeral=True)
    else:
        await interaction.response.send_message(f"Board `{msg_id_clean}` not found.", ephemeral=True)


@bot.command(name="sync")
@commands.has_permissions(administrator=True)
async def sync_prefix(ctx: commands.Context):
    bot.tree.copy_global_to(guild=ctx.guild)
    synced = await bot.tree.sync(guild=ctx.guild)
    await ctx.send(f"Synced {len(synced)} slash commands.")


TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")

bot.run(TOKEN)
