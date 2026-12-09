import os
import discord
from discord import app_commands
from discord.ext import commands

intents = discord.Intents.default()


class DominionBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        await self.tree.sync()


bot = DominionBot()


class ReserveSelect(discord.ui.Select):
    def __init__(self, board_title: str, total_slots: int = 10):
        self.board_title = board_title
        self.slots = {i: None for i in range(1, total_slots + 1)}
        options = [
            discord.SelectOption(label=f"Slot {i:02d}", value=str(i))
            for i in range(1, total_slots + 1)
        ]
        super().__init__(
            placeholder="Select the slot you want to reserve...",
            options=options,
        )

    def build_embed(self) -> discord.Embed:
        lines = []
        available_count = 0
        for num, user in self.slots.items():
            if user is None:
                lines.append(f"`{num:02d}.` *Available*")
                available_count += 1
            else:
                lines.append(f"`{num:02d}.` {user.mention}")

        embed = discord.Embed(
            title=f"{self.board_title} - Reservation Board",
            description="\n".join(lines),
            color=0x2B2D31,
        )
        embed.add_field(
            name="Available",
            value=f"{available_count}/{len(self.slots)}",
            inline=False,
        )
        return embed

    async def callback(self, interaction: discord.Interaction):
        chosen_slot = int(self.values[0])
        user = interaction.user

        occupant_of_chosen = self.slots[chosen_slot]
        if occupant_of_chosen is not None and occupant_of_chosen.id != user.id:
            await interaction.response.send_message(
                f"Slot {chosen_slot:02d} is already taken by {occupant_of_chosen.mention}.",
                ephemeral=True,
            )
            return

        for slot_num, occupant in self.slots.items():
            if occupant is not None and occupant.id == user.id:
                await interaction.response.send_message(
                    f"You already reserved Slot {slot_num:02d}. Only one slot per player is allowed.",
                    ephemeral=True,
                )
                return

        self.slots[chosen_slot] = user
        await interaction.message.edit(embed=self.build_embed())
        await interaction.response.send_message(
            f"Reserved Slot {chosen_slot:02d}.",
            ephemeral=True,
        )


class ReserveView(discord.ui.View):
    def __init__(self, board_title: str, total_slots: int = 10):
        super().__init__(timeout=None)
        self.add_item(ReserveSelect(board_title, total_slots))


@bot.tree.command(name="reserve", description="Create a reservation board")
@app_commands.describe(
    title="Game or event name",
    slots="Number of slots (default 10)",
)
async def reserve(
    interaction: discord.Interaction,
    title: str,
    slots: int = 10,
):
    if slots < 1 or slots > 25:
        await interaction.response.send_message(
            "Slots must be between 1 and 25.",
            ephemeral=True,
        )
        return

    view = ReserveView(title, slots)
    embed = view.children[0].build_embed()
    await interaction.response.send_message(embed=embed, view=view)


@bot.tree.command(name="calendar", description="Post schedule with optional image")
@app_commands.describe(
    schedule="Schedule details (use \\n for new line)",
    image="Upload an image (optional)",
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
    image="Upload an event image (optional)",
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
