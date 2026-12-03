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
    return web.Response(text="Domi is alive and online.")


async def start_keep_alive_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Keep-alive web server started on port {port}")


async def keep_awake_loop():
    await client.wait_until_ready()
    target_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip()

    if not target_url:
        return

    ping_url = target_url.rstrip("/") + "/health"

    while not client.is_closed():
        await asyncio.sleep(240)
        try:
            async with client.http._HTTPClient__session.get(ping_url, timeout=15) as resp:
                print(f"Self-ping response: {resp.status}")
        except Exception as e:
            print(f"Self-ping error: {e}")


@client.event
async def on_ready():
    global web_server_started
    if not web_server_started:
        await start_keep_alive_server()
        client.loop.create_task(keep_awake_loop())
        web_server_started = True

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

