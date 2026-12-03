import os
import discord
from discord import app_commands

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


@client.event
async def on_ready():
    await tree.sync()
    print(f"Domi is online as {client.user}")


@tree.command(name="reserve", description="DOMINION MM High-Fashion Reservation")
async def reserve(interaction: discord.Interaction, slot: str, note: str = "None"):
    embed = discord.Embed(
        title="DOMINION MM — RESERVATION",
        description="Cold precision. Sharp silhouette. Slot confirmed.",
        color=0x111111,
    )
    embed.add_field(name="Member", value=interaction.user.mention, inline=True)
    embed.add_field(name="Slot", value=slot, inline=True)
    embed.add_field(name="Note", value=note, inline=False)
    embed.set_footer(text="DOMINION MM • Domi")
    await interaction.response.send_message(embed=embed)


@tree.command(name="event", description="DOMINION MM Runway / Event Card")
async def event(interaction: discord.Interaction, title: str, schedule: str, theme: str):
    embed = discord.Embed(
        title=f"DOMINION MM — {title.upper()}",
        description="Arrival on time. Presence unmistakable.",
        color=0xE5E5E5,
    )
    embed.add_field(name="Schedule", value=schedule, inline=True)
    embed.add_field(name="Theme", value=theme, inline=True)
    embed.set_footer(text="DOMINION MM • Domi")
    await interaction.response.send_message(embed=embed)


@tree.command(name="calendar", description="DOMINION MM Runway / Event Calendar")
async def calendar(interaction: discord.Interaction, date: str, event_name: str, note: str = "None"):
    embed = discord.Embed(
        title="DOMINION MM — CALENDAR",
        description="Scheduled date. Locked in.",
        color=0x111111,
    )
    embed.add_field(name="Date", value=date, inline=True)
    embed.add_field(name="Event", value=event_name, inline=True)
    embed.add_field(name="Note", value=note, inline=False)
    embed.set_footer(text="DOMINION MM • Domi")
    await interaction.response.send_message(embed=embed)


client.run(os.environ["DISCORD_TOKEN"])
