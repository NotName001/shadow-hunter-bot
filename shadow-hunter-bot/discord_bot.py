"""Shadow Hunter, a small Arabic-language Discord hide-and-seek game.

The bot intentionally keeps game state in memory: a round belongs to one
Discord server and is discarded when it ends or the process restarts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
from collections.abc import Awaitable, Callable
from typing import Final

import discord
from discord.ext import commands
from discord.ui import Button, View


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("shadow-hunter")

MAX_PLAYERS: Final = 10
MIN_PLAYERS: Final = 2
JOIN_SECONDS: Final = 15
HIDE_SECONDS: Final = 20
HUNT_SECONDS: Final = 45
HUNT_ATTEMPTS: Final = 3

MAP_LOCATIONS: Final[dict[str, str]] = {
    "المطبخ 🍳": "سمعت صوت أواني تتصادم ورائحة طعام...",
    "الحديقة 🌿": "سمعت صوت حفيف أوراق الشجر وزقزقة عصفور...",
    "العلية 🏚️": "سمعت صرير خشب قديم وصوت خطوات ثقيلة...",
    "المكتبة 📚": "تشعر بصمت مريب ورائحة أوراق قديمة...",
    "القبو 🗝️": "سمعت قطرات ماء تتساقط ورطوبة عالية...",
}

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)
active_guilds: set[int] = set()


async def disable_view(view: View, message: discord.Message | None) -> None:
    """Disable controls and reflect their final state in Discord."""

    for item in view.children:
        if isinstance(item, Button):
            item.disabled = True

    if message is not None:
        try:
            await message.edit(view=view)
        except (discord.NotFound, discord.HTTPException):
            logger.debug("Could not update an expired game message", exc_info=True)


class HideView(View):
    def __init__(self, players: list[discord.Member]) -> None:
        super().__init__(timeout=HIDE_SECONDS)
        self.players = set(players)
        self.hiding_spots: dict[discord.Member, str] = {}
        self.message: discord.Message | None = None

        for location in MAP_LOCATIONS:
            button = Button(
                label=location,
                style=discord.ButtonStyle.secondary,
                custom_id=f"hide:{location}",
            )
            button.callback = self._make_callback(location)
            self.add_item(button)

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user not in self.players:
                await interaction.response.send_message(
                    "أنت لست مشاركاً في هذه الجولة!",
                    ephemeral=True,
                )
                return

            self.hiding_spots[interaction.user] = location
            await interaction.response.send_message(
                f"اختبأت بنجاح في **{location}**! 🤫",
                ephemeral=True,
            )

        return callback

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class HuntView(View):
    def __init__(
        self,
        hunter: discord.Member,
        hiding_spots: dict[discord.Member, str],
    ) -> None:
        super().__init__(timeout=HUNT_SECONDS)
        self.hunter = hunter
        self.hiding_spots = hiding_spots
        self.attempts_left = HUNT_ATTEMPTS
        self.caught_players: set[discord.Member] = set()
        self.message: discord.Message | None = None
        self.finished = False

        for location in MAP_LOCATIONS:
            button = Button(
                label=location,
                style=discord.ButtonStyle.danger,
                custom_id=f"hunt:{location}",
            )
            button.callback = self._make_callback(location)
            self.add_item(button)

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user != self.hunter:
                await interaction.response.send_message(
                    "وحدها العين الكاشفة (الصائد) يمكنها التفتيش!",
                    ephemeral=True,
                )
                return

            if self.finished:
                await interaction.response.send_message(
                    "انتهت هذه الجولة بالفعل.",
                    ephemeral=True,
                )
                return

            self.attempts_left -= 1
            found = {
                player
                for player, player_location in self.hiding_spots.items()
                if player_location == location
                and player not in self.caught_players
            }

            if found:
                self.caught_players.update(found)
                names = ", ".join(player.mention for player in found)
                content = (
                    f"💥 **تم العثور عليك!** الصائد قُبض على {names} في **{location}**!"
                )
            else:
                content = (
                    f"❌ **مكان فارغ!** فتّش الصائد في **{location}** ولم يجد أحداً. "
                    f"المتبقي: {self.attempts_left} محاولات."
                )

            remaining = set(self.hiding_spots) - self.caught_players
            if not remaining:
                content += "\n\n🎉 **فاز الصائد!** لقد تم الإمساك بجميع المختبئين!"
                await self._finish()
            elif self.attempts_left <= 0:
                survivors = ", ".join(player.mention for player in remaining)
                content += (
                    f"\n\n🏆 **انتهت المحاولات!** فاز المختبئون الناجون: {survivors}"
                )
                await self._finish()

            await interaction.response.edit_message(content=content, view=self)

        return callback

    async def _finish(self) -> None:
        self.finished = True
        await disable_view(self, self.message)
        self.stop()

    async def on_timeout(self) -> None:
        if not self.finished:
            self.finished = True
            remaining = set(self.hiding_spots) - self.caught_players
            survivors = ", ".join(player.mention for player in remaining)
            content = (
                "⏰ **انتهى وقت الصيد!** "
                f"فاز المختبئون الناجون: {survivors or 'لا أحد'}"
            )
            await disable_view(self, self.message)
            if self.message is not None:
                try:
                    await self.message.edit(content=content, view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.debug("Could not publish hunt timeout", exc_info=True)


class JoinView(View):
    def __init__(
        self,
        ctx: commands.Context[commands.Bot],
        on_round_finished: Callable[[], Awaitable[None]],
    ) -> None:
        super().__init__(timeout=JOIN_SECONDS)
        self.ctx = ctx
        self.players: list[discord.Member] = []
        self.message: discord.Message | None = None
        self.on_round_finished = on_round_finished
        self.round_started = False

    @discord.ui.button(
        label="انضمام للعبة 👥",
        style=discord.ButtonStyle.success,
        custom_id="join:shadow-hunter",
    )
    async def join(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذه اللعبة متاحة داخل السيرفر فقط.",
                ephemeral=True,
            )
            return

        if len(self.players) >= MAX_PLAYERS:
            await interaction.response.send_message(
                "اكتمل عدد اللاعبين المسموح به!",
                ephemeral=True,
            )
            return

        if interaction.user in self.players:
            await interaction.response.send_message(
                "أنت مضاف بالفعل!",
                ephemeral=True,
            )
            return

        self.players.append(interaction.user)
        await interaction.response.send_message(
            f"تم انضمامك بنجاح! ({len(self.players)}/{MAX_PLAYERS})",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)

        if self.round_started:
            return
        self.round_started = True

        if len(self.players) < MIN_PLAYERS:
            await self.ctx.send("❌ تم إلغاء اللعبة، يجب توفر لاعبين اثنين على الأقل.")
            await self.on_round_finished()
            return

        await run_round(self.ctx, self.players, self.on_round_finished)


async def run_round(
    ctx: commands.Context[commands.Bot],
    players: list[discord.Member],
    on_round_finished: Callable[[], Awaitable[None]],
) -> None:
    """Run the hide, clue, and hunt phases, then release the guild lock."""

    try:
        hunter = random.choice(players)
        hiders = [player for player in players if player != hunter]

        await ctx.send(
            f"👹 الصائد في هذه الجولة هو: {hunter.mention}!\n"
            f"👀 يا مختبئون ({', '.join(player.mention for player in hiders)})، "
            f"لديكم {HIDE_SECONDS} ثانية للاختباء!"
        )

        hide_view = HideView(hiders)
        hide_message = await ctx.send(
            "اختر مكان اختبائك بحذر:",
            view=hide_view,
        )
        hide_view.message = hide_message
        await hide_view.wait()

        if not hide_view.hiding_spots:
            await ctx.send("لم يختبئ أحد! انتهت اللعبة.")
            return

        silent_players = set(hiders) - set(hide_view.hiding_spots)
        if silent_players:
            names = ", ".join(player.mention for player in silent_players)
            await ctx.send(f"خرج هؤلاء اللاعبين من الجولة لعدم اختيار مكان: {names}")

        used_locations = list(set(hide_view.hiding_spots.values()))
        clue_location = random.choice(used_locations)
        clue = MAP_LOCATIONS[clue_location]
        await ctx.send(
            f"🕯️ **تلميح للصائد:** *\"{clue}\"*\n\n"
            f"يا {hunter.mention} لديك {HUNT_ATTEMPTS} محاولات للتفتيش:"
        )

        hunt_view = HuntView(hunter, hide_view.hiding_spots)
        hunt_message = await ctx.send(
            "اختر مكاناً للتفتيش فيه:",
            view=hunt_view,
        )
        hunt_view.message = hunt_message
        await hunt_view.wait()
    finally:
        await on_round_finished()


@bot.event
async def on_ready() -> None:
    if bot.user is not None:
        logger.info("Logged in as %s (%s)", bot.user, bot.user.id)


@bot.command(name="صائد")
@commands.guild_only()
async def start_game(ctx: commands.Context[commands.Bot]) -> None:
    """Start one Shadow Hunter round in the current server."""

    if ctx.guild is None:
        return

    if ctx.guild.id in active_guilds:
        await ctx.send("⚠️ توجد لعبة جارية بالفعل في هذا السيرفر.")
        return

    active_guilds.add(ctx.guild.id)

    async def release_guild() -> None:
        active_guilds.discard(ctx.guild.id)

    join_view = JoinView(ctx, release_guild)
    try:
        join_view.message = await ctx.send(
            "🎮 **بدأت لعبة صائد الظلال!**\n"
            f"اضغط على الزر خلال {JOIN_SECONDS} ثانية للانضمام للمواجهة!",
            view=join_view,
        )
    except Exception:
        active_guilds.discard(ctx.guild.id)
        raise


@start_game.error
async def start_game_error(
    ctx: commands.Context[commands.Bot],
    error: commands.CommandError,
) -> None:
    if isinstance(error, commands.NoPrivateMessage):
        await ctx.send("❌ الأمر ده متاح بس جوه السيرفر، مش في الرسائل الخاصة.")
        return
    logger.error("Command error in %s", ctx.command, exc_info=error)


def get_token() -> str:
    token = os.environ.get("DISCORD_BOT_TOKEN") or os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit(
            "DISCORD_BOT_TOKEN is missing. Add it through Replit Secrets "
            "before starting the bot."
        )
    return token


if __name__ == "__main__":
    bot.run(get_token())