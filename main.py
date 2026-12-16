import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("reservations_data.json")
MAX_SLOTS = 25

intents = discord.Intents.default()
intents.message_content = True


def load_boards() -> dict:
    if not DATA_FILE.exists():
        return {}
    try:
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        boards = {}
        for msg_id, item in raw.items():
            if not isinstance(item, dict):
                continue
            total = max(1, min(MAX_SLOTS, int(item.get("slots", 5))))
            slots_map: dict[str, Optional[str]] = {str(i): None for i in range(1, total + 1)}
            saved_slots = item.get("slots_map")
            if isinstance(saved_slots, dict):
                for k, v in saved_slots.items():
                    if str(k) in slots_map and v:
                        slots_map[str(k)] = str(v)
            boards[str(msg_id)] = {
                "channel_id": int(item["channel_id"]),
                "kind": str(item.get("kind", "reserve")),
                "title": str(item.get("title", "Game")),
                "date": str(item.get("date", "")),
                "time": str(item.get("time", "")),
                "notes": str(item.get("notes", "")),
                "image_url": str(item.get("image_url", "")),
                "slots": total,
                "slots_map": slots_map,
            }
        return boards
    except Exception:
        return {}


def save_boards(boards: dict) -> None:
    DATA_FILE.write_text(
        json.dumps(boards, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


boards = load_boards()


def user_slot(slots_map: dict[str, Optional[str]], uid: str) -> Optional[str]:
    for slot_num, occupant in slots_map.items():
        if occupant == uid:
            return slot_num
    return None


def format_slots(slots_map: dict[str, Optional[str]], total: int) -> str:
    lines = []
    for i in range(1, total + 1):
        uid = slots_map.get(str(i))
        lines.append(f"**Player {i} -** <@{uid}>" if uid else f"**Player {i} - Nobody**")
    return "\n".join(lines)


def build_embed(item: dict) -> discord.Embed:
    kind = item["kind"]
    title = item["title"].strip() or "Game"
    date = item["date"].strip()
    time = item["time"].strip()
    notes = item["notes"].strip()
    image_url = item["image_url"].strip()
    total = int(item["slots"])
    slots_map = item["slots_map"]

    if kind == "event":
        embed = discord.Embed(
            title=f"✨ {title} — Event",
            color=discord.Color.from_rgb(212, 175, 55),
        )
    elif kind == "calendar":
        embed = discord.Embed(
            title=f"🗓️ {title} — Schedule",
            color=discord.Color.from_rgb(100, 120, 240),
        )
    else:
        embed = discord.Embed(
            title="🎮 Game — Reservation Board",
            description=format_slots(slots_map, total),
            color=discord.Color.from_rgb(88, 101, 242),
        )

    details = []
    if date:
        details.append(f"📅 **Date:** {date}")
    if time:
        details.append(f"🕒 **Time:** {time}")
    if details:
        embed.add_field(name="Details", value="\n".join(details), inline=False)

    if notes:
        embed.add_field(name="Notes", value=notes, inline=False)

    if kind == "reserve":
        taken = sum(1 for i in range(1, total + 1) if slots_map.get(str(i)))
        available = total - taken
        embed.add_field(name="Available", value=f"**{available}/{total}**", inline=False)

    if image_url:
        embed.set_image(url=image_url)

    embed.set_footer(text="DOMINION MM")
    return embed


class SlotDropdown(discord.ui.Select):
    def __init__(self, total: int):
        options = [
            discord.SelectOption(
                label=f"Player {i}",
                value=str(i),
                description=f"Reserve Player {i}",
            )
            for i in range(1, max(1, min(MAX_SLOTS, total)) + 1)
        ]
        super().__init__(
            placeholder="Select the slot you want to reserve...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="dominion_slot_dropdown",
        )

    async def callback(self, interaction: discord.Interaction):
        msg_id = str(interaction.message.id)
        item = boards.get(msg_id)
        if not item or item.get("kind") != "reserve":
            await interaction.response.send_message(
                "ဒီ board အချက်အလက်ကို မတွေ့တော့ပါဘူး။", ephemeral=True
            )
            return

        chosen = self.values[0]
        uid = str(interaction.user.id)
        slots_map: dict[str, Optional[str]] = item["slots_map"]
        occupant = slots_map.get(chosen)
        existing_slot = user_slot(slots_map, uid)

        # Already claimed a slot: cannot leave and cannot claim another slot
        if existing_slot is not None:
            if occupant == uid:
                await interaction.response.send_message(
                    f"**Player {existing_slot}** နေရာကို ယူပြီးသား ဖြစ်တဲ့အတွက် ပြန်ထွက်လို့ မရပါဘူး။",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"**Player {existing_slot}** နေရာကို ယူပြီးသား ဖြစ်တဲ့အတွက် ထပ်လုလို့ မရပါဘူး။",
                    ephemeral=True,
                )
            return

        # Slot is already taken by someone else
        if occupant is not None:
            await interaction.response.send_message(
                f"**Player {chosen}** နေရာကို အခြားသူ ယူထားပြီးသား ဖြစ်ပါတယ်။",
                ephemeral=True,
            )
            return

        # Claim the slot permanently (no leave / no re-claim)
        slots_map[chosen] = uid
        save_boards(boards)
        await interaction.message.edit(embed=build_embed(item), view=self.view)
        await interaction.response.send_message(
            f"**Player {chosen}** နေရာ ရရှိပါပြီ။", ephemeral=True
        )


class ReserveBoardView(discord.ui.View):
    def __init__(self, total: int = MAX_SLOTS):
        super().__init__(timeout=None)
        self.add_item(SlotDropdown(total))


class DominionBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(ReserveBoardView(MAX_SLOTS))
        await self.tree.sync()


bot = DominionBot()


def resolve_image(
    image: Optional[discord.Attachment],
    image_url: Optional[str],
) -> tuple[str, Optional[str]]:
    if image is not None:
        if not (image.content_type and image.content_type.startswith("image/")):
            return "", "ပုံဖိုင် (JPG, PNG, WEBP စသည်) ကိုသာ ရွေးပေးပါ။"
        return image.url, None

    if image_url and image_url.strip():
        url = image_url.strip()
        if url.startswith("https://") or url.startswith("http://"):
            return url, None
        return "", "ပုံ link သည် `https://` ဖြင့် စရပါမည်။"

    return "", None


async def create_board(
    interaction: discord.Interaction,
    kind: str,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    slots: int = 5,
    channel: Optional[discord.TextChannel] = None,
):
    await interaction.response.defer(ephemeral=True)

    target = channel or interaction.channel
    if not isinstance(target, discord.TextChannel):
        await interaction.followup.send(
            "Text channel တစ်ခုထဲမှာပဲ တင်လို့ရပါမယ်။", ephemeral=True
        )
        return

    resolved_url, err = resolve_image(image, image_url)
    if err:
        await interaction.followup.send(err, ephemeral=True)
        return

    total = max(1, min(MAX_SLOTS, int(slots)))
    item = {
        "channel_id": target.id,
        "kind": kind,
        "title": title.strip() or "Game",
        "date": (date or "").strip(),
        "time": (time or "").strip(),
        "notes": (notes or "").strip(),
        "image_url": resolved_url,
        "slots": total,
        "slots_map": {str(i): None for i in range(1, total + 1)},
    }

    embed = build_embed(item)
    if kind == "reserve":
        sent = await target.send(embed=embed, view=ReserveBoardView(total))
    else:
        sent = await target.send(embed=embed)

    boards[str(sent.id)] = item
    save_boards(boards)

    await interaction.followup.send(f"{target.mention} ထဲမှာ တင်ပြီးပါပြီ။", ephemeral=True)


@bot.tree.command(name="reserve", description="Create a Game reservation board (1-25)")
@app_commands.describe(
    slots="Number of slots (1 to 25)",
    date="Date (optional)",
    time="Time (optional)",
    notes="Notes (optional)",
    image="Upload image from device (optional)",
    image_url="Or image URL (optional)",
    channel="Target channel (optional)",
)
async def reserve(
    interaction: discord.Interaction,
    slots: app_commands.Range[int, 1, MAX_SLOTS],
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await create_board(
        interaction=interaction,
        kind="reserve",
        title="Game",
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=slots,
        channel=channel,
    )


@bot.tree.command(name="event", description="Post an event announcement")
@app_commands.describe(
    title="Event title",
    date="Date (optional)",
    time="Time (optional)",
    notes="Notes (optional)",
    image="Upload image from device (optional)",
    image_url="Or image URL (optional)",
    channel="Target channel (optional)",
)
async def event(
    interaction: discord.Interaction,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await create_board(
        interaction=interaction,
        kind="event",
        title=title,
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=5,
        channel=channel,
    )


@bot.tree.command(name="calendar", description="Post a schedule update")
@app_commands.describe(
    title="Schedule title",
    date="Date (optional)",
    time="Time (optional)",
    notes="Notes (optional)",
    image="Upload image from device (optional)",
    image_url="Or image URL (optional)",
    channel="Target channel (optional)",
)
async def calendar(
    interaction: discord.Interaction,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await create_board(
        interaction=interaction,
        kind="calendar",
        title=title,
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=5,
        channel=channel,
    )


@bot.tree.command(name="delete_board", description="Delete a board by message ID")
@app_commands.describe(
    message_id="Message ID of the board",
    channel="Channel of the board (optional)",
)
async def delete_board(
    interaction: discord.Interaction,
    message_id: str,
    channel: Optional[discord.TextChannel] = None,
):
    await interaction.response.defer(ephemeral=True)
    msg_id = message_id.strip()
    if not msg_id.isdigit():
        await interaction.followup.send("Message ID မှန်ကန်စွာ ထည့်ပေးပါ။", ephemeral=True)
        return

    target = channel or interaction.channel
    deleted = False
    if isinstance(target, discord.TextChannel):
        try:
            msg = await target.fetch_message(int(msg_id))
            await msg.delete()
            deleted = True
        except Exception:
            deleted = False

    removed = boards.pop(msg_id, None) is not None
    if removed:
        save_boards(boards)

    if deleted or removed:
        await interaction.followup.send("Board ကို ဖျက်ပြီးပါပြီ။", ephemeral=True)
    else:
        await interaction.followup.send("ဖျက်ရမယ့် message ကို မတွေ့ပါဘူး။", ephemeral=True)


@bot.command(name="sync")
@commands.has_permissions(administrator=True)
async def sync_cmd(ctx: commands.Context):
    bot.tree.copy_global_to(guild=ctx.guild)
    synced = await bot.tree.sync(guild=ctx.guild)
    await ctx.send(f"Synced {len(synced)} slash commands.")


class KeepAliveHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Domi bot is alive!")

    def log_message(self, format, *args):
        pass


def start_web():
    port = int(os.environ.get("PORT", 8080))
    HTTPServer(("0.0.0.0", port), KeepAliveHandler).serve_forever()


threading.Thread(target=start_web, daemon=True).start()

TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing.")

bot.run(TOKEN)
