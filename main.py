import json
import os
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("reservations_data.json")
intents = discord.Intents.default()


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
    DATA_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def build_board_embed(board: dict) -> discord.Embed:
    lines = []
    if board.get("time"):
        lines.append(f"**Time:** {board['time']}")
    if lines:
        lines.append("")

    available_count = 0
    slots = board.get("slots", {})
    total_slots = int(board.get("total_slots", 30))

    for num in range(1, total_slots + 1):
        user_id = slots.get(str(num))
        if user_id is None:
            lines.append(f"`{num:02d}.` *Available*")
            available_count += 1
        else:
            lines.append(f"`{num:02d}.` <@{user_id}>")

    embed = discord.Embed(
        title=f"{board['title']} - Reservation Board",
        description="\n".join(lines),
        color=0x2B2D31,
    )
    embed.add_field(
        name="Available",
        value=f"{available_count}/{total_slots}",
        inline=False,
    )
    return embed


class SlotSelect(discord.ui.Select):
    def __init__(self, board_id: str, start_num: int, end_num: int, placeholder: str, custom_id: str):
        self.board_id = board_id
        options = [
            discord.SelectOption(label=f"Slot {i:02d}", value=str(i))
            for i in range(start_num, end_num + 1)
        ]
        super().__init__(placeholder=placeholder, options=options, custom_id=custom_id)

    async def callback(self, interaction: discord.Interaction):
        chosen_slot = self.values[0]
        user = interaction.user

        all_data = load_saved_boards()
        board = all_data.get(self.board_id)
        if not board:
            await interaction.response.send_message(
                "This reservation board no longer exists.",
                ephemeral=True,
            )
            return

        slots = board["slots"]
        occupant_id = slots.get(chosen_slot)

        if occupant_id is not None and int(occupant_id) != user.id:
            await interaction.response.send_message(
                f"Slot {int(chosen_slot):02d} is already taken by <@{occupant_id}>.",
                ephemeral=True,
            )
            return

        for slot_num, uid in slots.items():
            if uid is not None and int(uid) == user.id:
                await interaction.response.send_message(
                    f"You already reserved Slot {int(slot_num):02d}. Only one slot per player is allowed.",
                    ephemeral=True,
                )
                return

        slots[chosen_slot] = user.id
        save_boards_data(all_data)

        updated_view = ReserveView(self.board_id)
        await interaction.message.edit(embed=build_board_embed(board), view=updated_view)
        await interaction.response.send_message(
            f"Reserved Slot {int(chosen_slot):02d}.",
            ephemeral=True,
        )


class CancelButton(discord.ui.Button):
    def __init__(self, board_id: str):
        self.board_id = board_id
        super().__init__(
            label="Cancel My Slot",
            style=discord.ButtonStyle.secondary,
            custom_id=f"cancel_slot:{board_id}",
        )

    async def callback(self, interaction: discord.Interaction):
        user = interaction.user
        all_data = load_saved_boards()
        board = all_data.get(self.board_id)
        if not board:
            await interaction.response.send_message(
                "This reservation board no longer exists.",
                ephemeral=True,
            )
            return

        freed_slot = None
        for slot_num, uid in board["slots"].items():
            if uid is not None and int(uid) == user.id:
                freed_slot = int(slot_num)
                board["slots"][slot_num] = None
                break

        if freed_slot is None:
            await interaction.response.send_message(
                "You have not reserved a slot on this board.",
                ephemeral=True,
            )
            return

        save_boards_data(all_data)
        updated_view = ReserveView(self.board_id)
        await interaction.message.edit(embed=build_board_embed(board), view=updated_view)
        await interaction.response.send_message(
            f"Cancelled your reservation for Slot {freed_slot:02d}.",
            ephemeral=True,
        )


class ReserveView(discord.ui.View):
    def __init__(self, board_id: str):
        super().__init__(timeout=None)
        board = load_saved_boards().get(board_id, {})
        total = int(board.get("total_slots", 30))

        if total > 0:
            first_end = min(total, 25)
            self.add_item(
                SlotSelect(
                    board_id=board_id,
                    start_num=1,
                    end_num=first_end,
                    placeholder="Select Slot 01 - 25..." if total > 25 else "Select the slot you want to reserve...",
                    custom_id=f"slot_sel_1:{board_id}",
                )
            )

        if total > 25:
            second_end = min(total, 50)
            self.add_item(
                SlotSelect(
                    board_id=board_id,
                    start_num=26,
                    end_num=second_end,
                    placeholder=f"Select Slot 26 - {second_end:02d}...",
                    custom_id=f"slot_sel_2:{board_id}",
                )
            )

        self.add_item(CancelButton(board_id))


class DominionBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        saved = load_saved_boards()
        for board_id in saved:
            self.add_view(ReserveView(board_id))
        await self.tree.sync()


bot = DominionBot()


@bot.tree.command(name="reserve", description="Create a game reservation board")
@app_commands.describe(
    title="Game name (e.g. Survive the Killer!)",
    slots="Number of player slots (default 30)",
    time="Game time (optional, e.g. Tonight 9:40 PM)",
)
async def reserve(
    interaction: discord.Interaction,
    title: str,
    slots: int = 30,
    time: str | None = None,
):
    if slots < 1 or slots > 50:
        await interaction.response.send_message(
            "Slots must be between 1 and 50.",
            ephemeral=True,
        )
        return

    board_id = str(interaction.id)
    board_data = {
        "title": title,
        "time": time,
        "total_slots": slots,
        "slots": {str(i): None for i in range(1, slots + 1)},
    }

    all_data = load_saved_boards()
    all_data[board_id] = board_data
    save_boards_data(all_data)

    view = ReserveView(board_id)
    embed = build_board_embed(board_data)
    await interaction.response.send_message(embed=embed, view=view)


@bot.tree.command(name="calendar", description="Post game schedule with optional image")
@app_commands.describe(
    schedule="Schedule details (use \\n for new line)",
    image="Upload game image (optional)",
)
async def calendar(
    interaction: discord.Interaction,
    schedule: str,
    image: discord.Attachment | None = None,
):
    formatted_schedule = schedule.replace("\\n", "\n")

    embed = discord.Embed(
        title="DOMINION MM - SCHEDULE",
        description=formatted_schedule,
        color=0x2B2D31,
    )
    if image is not None:
        embed.set_image(url=image.url)

    await interaction.response.send_message(content="@everyone", embed=embed)


@bot.tree.command(name="event", description="Announce a server event with optional image")
@app_commands.describe(
    title="Event title",
    details="Event details (use \\n for new line)",
    image="Upload event image (optional)",
)
async def event(
    interaction: discord.Interaction,
    title: str,
    details: str,
    image: discord.Attachment | None = None,
):
    formatted_details = details.replace("\\n", "\n")

    embed = discord.Embed(
        title=title,
        description=formatted_details,
        color=0x2B2D31,
    )
    if image is not None:
        embed.set_image(url=image.url)

    await interaction.response.send_message(content="@everyone", embed=embed)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


TOKEN = os.getenv("DISCORD_TOKEN", "YOUR_BOT_TOKEN_HERE")
bot.run(TOKEN)
