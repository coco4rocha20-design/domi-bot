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

intents = discord.Intents.default()
intents.message_content = True


def load_saved_boards() -> dict:
    if not DATA_FILE.exists():
        return {}
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return {}
        cleaned = {}
        for msg_id, info in raw.items():
            if not isinstance(info, dict):
                continue
            users = []
            seen = set()
            for u in info.get("users", []):
                uid = str(u)
                if uid not in seen:
                    seen.add(uid)
                    users.append(uid)
            cleaned[str(msg_id)] = {
                "channel_id": int(info["channel_id"]),
                "kind": str(info.get("kind", "reserve")),
                "title": str(info.get("title", "Board")),
                "date": str(info.get("date", "")),
                "time": str(info.get("time", "")),
                "notes": str(info.get("notes", "")),
                "image_url": str(info.get("image_url", "")),
                "slots": max(1, min(60, int(info.get("slots", 60)))),
                "users": users,
            }
        return cleaned
    except Exception:
        return {}


def save_boards(boards: dict) -> None:
    DATA_FILE.write_text(
        json.dumps(boards, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


boards_data: dict = load_saved_boards()


def format_participants(users: list[str], slots: int) -> str:
    if not users:
        return f"*(No participants yet — 0/{slots})*"
    lines = [f"`{idx + 1}.` <@{uid}>" for idx, uid in enumerate(users)]
    return "\n".join(lines)


def build_embed(info: dict) -> discord.Embed:
    kind = info.get("kind", "reserve")
    title_text = info.get("title", "Untitled")
    date_text = info.get("date", "").strip()
    time_text = info.get("time", "").strip()
    notes_text = info.get("notes", "").strip()
    image_url = info.get("image_url", "").strip()
    slots = int(info.get("slots", 60))
    users = info.get("users", [])

    if kind == "event":
        header = f"✨ **DOMINION MM — EVENT**\n🎉 **{title_text}**"
        color = discord.Color.from_rgb(212, 175, 55)
    elif kind == "calendar":
        header = f"🗓️ **DOMINION MM — SCHEDULE**\n🕯️ **{title_text}**"
        color = discord.Color.from_rgb(138, 120, 220)
    else:
        header = f"🎟️ **DOMINION MM — RESERVATION**\n🖤 **{title_text}**"
        color = discord.Color.from_rgb(45, 45, 52)

    embed = discord.Embed(description=header, color=color)

    meta_lines = []
    if date_text:
        meta_lines.append(f"📅 **Date:** {date_text}")
    if time_text:
        meta_lines.append(f"🕒 **Time:** {time_text}")
    if kind == "reserve":
        meta_lines.append(f"👥 **Slots:** {len(users)} / {slots}")

    if meta_lines:
        embed.add_field(name="Details", value="\n".join(meta_lines), inline=False)

    if notes_text:
        embed.add_field(name="Notes", value=notes_text, inline=False)

    if kind == "reserve":
        embed.add_field(
            name="Participants",
            value=format_participants(users, slots),
            inline=False,
        )

    if image_url:
        embed.set_image(url=image_url)

    embed.set_footer(text="DOMINION MM")
    return embed


class ReserveView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Join",
        style=discord.ButtonStyle.success,
        custom_id="dominion_reserve_join",
    )
    async def join_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        msg_id = str(interaction.message.id)
        info = boards_data.get(msg_id)
        if not info or info.get("kind") != "reserve":
            await interaction.response.send_message(
                "ဒီ board အချက်အလက်ကို မတွေ့တော့ပါဘူး။", ephemeral=True
            )
            return

        uid = str(interaction.user.id)
        users = info["users"]
        slots = int(info["slots"])

        if uid in users:
            await interaction.response.send_message(
                "နေရာယူပြီးသား ဖြစ်နေပါတယ် (တစ်ယောက်တစ်နေရာပဲ ရပါတယ်)။",
                ephemeral=True,
            )
            return

        if len(users) >= slots:
            await interaction.response.send_message(
                f"နေရာအကုန် ပြည့်သွားပါပြီ ({slots}/{slots})။",
                ephemeral=True,
            )
            return

        users.append(uid)
        save_boards(boards_data)
        await interaction.message.edit(embed=build_embed(info), view=self)
        await interaction.response.send_message(
            f"နေရာ နံပါတ် **{len(users)}** ရရှိပါပြီ။", ephemeral=True
        )

    @discord.ui.button(
        label="Leave",
        style=discord.ButtonStyle.secondary,
        custom_id="dominion_reserve_leave",
    )
    async def leave_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        msg_id = str(interaction.message.id)
        info = boards_data.get(msg_id)
        if not info or info.get("kind") != "reserve":
            await interaction.response.send_message(
                "ဒီ board အချက်အလက်ကို မတွေ့တော့ပါဘူး။", ephemeral=True
            )
            return

        uid = str(interaction.user.id)
        users = info["users"]

        if uid not in users:
            await interaction.response.send_message(
                "စာရင်းထဲမှာ နေရာမယူထားသေးပါဘူး။", ephemeral=True
            )
            return

        users.remove(uid)
        save_boards(boards_data)
        await interaction.message.edit(embed=build_embed(info), view=self)
        await interaction.response.send_message(
            "နေရာမှ ထွက်လိုက်ပါပြီ။", ephemeral=True
        )


class DomiBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(ReserveView())
        await self.tree.sync()


bot = DomiBot()


async def resolve_image_url(
    interaction: discord.Interaction,
    image: Optional[discord.Attachment],
    image_url: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    if image is not None:
        if not (image.content_type and image.content_type.startswith("image/")):
            return None, "ပုံဖိုင် (JPG, PNG, WEBP စသည်) ကိုသာ ရွေးပေးပါ။"
        return image.url, None

    if image_url and image_url.strip():
        cleaned = image_url.strip()
        if cleaned.startswith("https://") or cleaned.startswith("http://"):
            return cleaned, None
        return None, "ပုံ link သည် `https://` ဖြင့် စရပါမည်။"

    return "", None


async def post_board(
    interaction: discord.Interaction,
    kind: str,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    slots: int = 60,
    channel: Optional[discord.TextChannel] = None,
):
    target_channel = channel or interaction.channel
    if not isinstance(target_channel, discord.TextChannel):
        await interaction.response.send_message(
            "Text channel တစ်ခုထဲမှာပဲ တင်လို့ရပါမယ်။", ephemeral=True
        )
        return

    resolved_url, err = await resolve_image_url(interaction, image, image_url)
    if err:
        await interaction.response.send_message(err, ephemeral=True)
        return

    clamped_slots = max(1, min(60, int(slots)))
    info = {
        "channel_id": target_channel.id,
        "kind": kind,
        "title": title.strip(),
        "date": (date or "").strip(),
        "time": (time or "").strip(),
        "notes": (notes or "").strip(),
        "image_url": resolved_url or "",
        "slots": clamped_slots,
        "users": [],
    }

    embed = build_embed(info)
    view = ReserveView() if kind == "reserve" else None

    if view is not None:
        sent_msg = await target_channel.send(embed=embed, view=view)
    else:
        sent_msg = await target_channel.send(embed=embed)

    boards_data[str(sent_msg.id)] = info
    save_boards(boards_data)

    await interaction.response.send_message(
        f"{target_channel.mention} ထဲမှာ တင်ပြီးပါပြီ။", ephemeral=True
    )


@bot.tree.command(name="reserve", description="Create a game reservation board (1-60 slots)")
@app_commands.describe(
    title="Game or session title",
    slots="Number of spots (1 to 60)",
    date="Date (optional)",
    time="Time (optional)",
    notes="Extra notes (optional)",
    image="Upload an image directly from your device (optional)",
    image_url="Or paste an image URL (optional)",
    channel="Target channel (defaults to current channel)",
)
async def reserve_cmd(
    interaction: discord.Interaction,
    title: str,
    slots: app_commands.Range[int, 1, 60] = 10,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await post_board(
        interaction=interaction,
        kind="reserve",
        title=title,
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=slots,
        channel=channel,
    )


@bot.tree.command(name="event", description="Post an event announcement (no slot buttons)")
@app_commands.describe(
    title="Event title",
    date="Date (optional)",
    time="Time (optional)",
    notes="Event details or notes (optional)",
    image="Upload an image directly from your device (optional)",
    image_url="Or paste an image URL (optional)",
    channel="Target channel (defaults to current channel)",
)
async def event_cmd(
    interaction: discord.Interaction,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await post_board(
        interaction=interaction,
        kind="event",
        title=title,
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=60,
        channel=channel,
    )


@bot.tree.command(name="calendar", description="Post a schedule update (no slot buttons)")
@app_commands.describe(
    title="Schedule or game title",
    date="Date (optional)",
    time="Time (optional)",
    notes="Schedule notes (optional)",
    image="Upload an image directly from your device (optional)",
    image_url="Or paste an image URL (optional)",
    channel="Target channel (defaults to current channel)",
)
async def calendar_cmd(
    interaction: discord.Interaction,
    title: str,
    date: Optional[str] = None,
    time: Optional[str] = None,
    notes: Optional[str] = None,
    image: Optional[discord.Attachment] = None,
    image_url: Optional[str] = None,
    channel: Optional[discord.TextChannel] = None,
):
    await post_board(
        interaction=interaction,
        kind="calendar",
        title=title,
        date=date,
        time=time,
        notes=notes,
        image=image,
        image_url=image_url,
        slots=60,
        channel=channel,
    )


@bot.tree.command(name="delete_board", description="Delete a bot board by message ID")
@app_commands.describe(
    message_id="The message ID of the board to delete",
    channel="Channel containing the message (defaults to current channel)",
)
async def delete_board_cmd(
    interaction: discord.Interaction,
    message_id: str,
    channel: Optional[discord.TextChannel] = None,
):
    msg_id_clean = message_id.strip()
    if not msg_id_clean.isdigit():
        await interaction.response.send_message(
            "Message ID မှန်ကန်စွာ ထည့်ပေးပါ။", ephemeral=True
        )
        return

    target_channel = channel or interaction.channel
    deleted_msg = False
    if isinstance(target_channel, discord.TextChannel):
        try:
            msg = await target_channel.fetch_message(int(msg_id_clean))
            await msg.delete()
            deleted_msg = True
        except Exception:
            deleted_msg = False

    removed_data = boards_data.pop(msg_id_clean, None) is not None
    if removed_data:
        save_boards(boards_data)

    if deleted_msg or removed_data:
        await interaction.response.send_message("Board ကို ဖျက်ပြီးပါပြီ။", ephemeral=True)
    else:
        await interaction.response.send_message(
            "ဖျက်ရမယ့် message ကို မတွေ့ပါဘူး။", ephemeral=True
        )


@bot.command(name="sync")
@commands.has_permissions(administrator=True)
async def sync_prefix(ctx: commands.Context):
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


def run_web():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), KeepAliveHandler)
    server.serve_forever()


threading.Thread(target=run_web, daemon=True).start()

TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing.")

bot.run(TOKEN)
