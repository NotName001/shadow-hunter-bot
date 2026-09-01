"""Lightweight Murder Mystery 2 game for the Shadow Hunter Discord bot."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import discord
from discord.ext import commands
from discord.ui import Button, View

if TYPE_CHECKING:
    from discord.ext.commands import Bot


MM2_MIN_PLAYERS = 3
MM2_MAX_PLAYERS = 12
MM2_JOIN_SECONDS = 30
MM2_ACTION_SECONDS = 90


async def disable_view(view: View | None, message: discord.Message | None) -> None:
    if view is None:
        return
    for item in view.children:
        if isinstance(item, Button):
            item.disabled = True
    if message is None:
        return
    try:
        await message.edit(view=view)
    except (discord.NotFound, discord.HTTPException):
        return


class MM2ActionView(View):
    """Private action buttons for the killer or sheriff."""

    def __init__(
        self,
        game: MM2Game,
        player: discord.Member,
        role: str,
    ) -> None:
        super().__init__(timeout=MM2_ACTION_SECONDS)
        self.game = game
        self.player = player
        self.role = role
        self.message: discord.Message | None = None

        for target in game.alive_players():
            if target.id == player.id:
                continue
            if role == "killer":
                label = f"🔪 {target.display_name}"
                custom_id = f"mm2:kill:{target.id}"
                style = discord.ButtonStyle.danger
            else:
                label = f"🔫 {target.display_name}"
                custom_id = f"mm2:shoot:{target.id}"
                style = discord.ButtonStyle.primary
            button = Button(label=label[:80], style=style, custom_id=custom_id)
            button.callback = self._make_callback(target)
            self.add_item(button)

    def _make_callback(
        self,
        target: discord.Member,
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message(
                    "هذه اللوحة ليست مخصصة لك.",
                    ephemeral=True,
                )
                return

            if self.role == "killer":
                await self.game.kill_player(interaction, self.player, target, self)
            else:
                await self.game.sheriff_shoot(
                    interaction,
                    self.player,
                    target,
                    self,
                )

        return callback

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class MM2RoleAccessView(View):
    """Public button that reveals a player's MM2 role privately."""

    def __init__(self, game: MM2Game) -> None:
        super().__init__(timeout=MM2_ACTION_SECONDS)
        self.game = game
        self.message: discord.Message | None = None
        self.private_views: dict[int, View | None] = {}
        self.private_embeds: dict[int, discord.Embed] = {}

    @discord.ui.button(
        label="إعادة فتح دورك",
        style=discord.ButtonStyle.primary,
        custom_id="mm2:reveal-role",
    )
    async def reveal(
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

        if interaction.user.id not in self.game.player_ids:
            await interaction.response.send_message(
                "هذه اللوحة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        player_id = interaction.user.id
        is_first_reveal = player_id not in self.private_views
        embed, private_view = self.get_private_panel(interaction.user)

        if private_view is None:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=embed,
                view=private_view,
                ephemeral=True,
            )
            private_view.message = await interaction.original_response()

        if is_first_reveal:
            await self.game.register_private_view(
                interaction.user,
                private_view,
            )

    def get_private_panel(
        self,
        player: discord.Member,
    ) -> tuple[discord.Embed, View | None]:
        if player.id not in self.private_views:
            embed, private_view = self.game.build_private_panel(player)
            self.private_embeds[player.id] = embed
            self.private_views[player.id] = private_view
        return self.private_embeds[player.id], self.private_views[player.id]

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class MM2SheriffDeathView(View):
    """A public one-click confirmation for the sheriff's death."""

    def __init__(self) -> None:
        super().__init__(timeout=MM2_ACTION_SECONDS)
        self.message: discord.Message | None = None
        self.confirmed = False

    @discord.ui.button(
        label="تأكيد مقتل الشريف",
        style=discord.ButtonStyle.danger,
        custom_id="mm2:confirm-sheriff-death",
    )
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if self.confirmed:
            await interaction.response.send_message(
                "تم تأكيد مقتل الشريف مسبقاً.",
                ephemeral=True,
            )
            return

        self.confirmed = True
        button.disabled = True
        await interaction.response.edit_message(
            content=(
                f"{interaction.message.content if interaction.message else ''}\n\n"
                f"✅ تم تأكيد مقتل الشريف بواسطة {interaction.user.mention}."
            ),
            view=self,
        )
        self.stop()

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class MM2JoinView(View):
    """Registration panel for one MM2 game."""

    def __init__(
        self,
        ctx: commands.Context[Bot],
        release_game: Callable[[], Awaitable[None]],
    ) -> None:
        super().__init__(timeout=MM2_JOIN_SECONDS)
        self.ctx = ctx
        self.release_game = release_game
        self.players: list[discord.Member] = []
        self.player_interactions: dict[int, discord.Interaction] = {}
        self.message: discord.Message | None = None
        self.started = False
        self.cancelled = False

    def build_embed(self) -> discord.Embed:
        participants = (
            "\n".join(
                f"{index}. {player.mention}"
                for index, player in enumerate(self.players, start=1)
            )
            or "لا يوجد مشاركون حتى الآن."
        )
        return discord.Embed(
            title="🔫 MM2 — قاتل، شريف، وأبرياء",
            description=(
                f"اضغط الانضمام خلال **{MM2_JOIN_SECONDS} ثانية**.\n"
                f"تحتاج اللعبة إلى {MM2_MIN_PLAYERS} لاعبين على الأقل.\n"
                "بعد التسجيل يكشف كل لاعب دوره لنفسه فقط."
            ),
            color=discord.Color.red(),
        ).add_field(
            name=f"المشاركون ({len(self.players)}/{MM2_MAX_PLAYERS})",
            value=participants,
            inline=False,
        ).add_field(
            name="القواعد السريعة",
            value=(
                "🔪 القاتل يحاول قتل لاعب.\n"
                "🔫 الشريف يملك طلقة واحدة ويحاول إصابة القاتل.\n"
                "🧍 الأبرياء يفوزون إذا أصاب الشريف القاتل."
            ),
            inline=False,
        )

    @discord.ui.button(
        label="انضمام 👥",
        style=discord.ButtonStyle.success,
        custom_id="mm2:join",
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
        if self.started or self.cancelled:
            await interaction.response.send_message(
                "انتهى التسجيل.",
                ephemeral=True,
            )
            return
        if interaction.user in self.players:
            await interaction.response.send_message(
                "أنت مشارك بالفعل.",
                ephemeral=True,
            )
            return
        if len(self.players) >= MM2_MAX_PLAYERS:
            await interaction.response.send_message(
                "اكتمل الحد الأقصى للاعبين.",
                ephemeral=True,
            )
            return

        self.players.append(interaction.user)
        self.player_interactions[interaction.user.id] = interaction
        await interaction.response.send_message(
            f"تم انضمامك إلى MM2 ({len(self.players)}/{MM2_MAX_PLAYERS}).",
            ephemeral=True,
        )
        if self.message is not None:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except (discord.NotFound, discord.HTTPException):
                return

    @discord.ui.button(
        label="خروج 🚪",
        style=discord.ButtonStyle.secondary,
        custom_id="mm2:leave",
    )
    async def leave(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذا الخيار متاح داخل السيرفر فقط.",
                ephemeral=True,
            )
            return
        if interaction.user not in self.players:
            await interaction.response.send_message(
                "أنت لست مشاركاً في هذه اللعبة.",
                ephemeral=True,
            )
            return

        self.players.remove(interaction.user)
        self.player_interactions.pop(interaction.user.id, None)
        await interaction.response.send_message(
            "خرجت من لعبة MM2 ويمكنك الانضمام مرة أخرى.",
            ephemeral=True,
        )
        if self.message is not None:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except (discord.NotFound, discord.HTTPException):
                return

    @discord.ui.button(
        label="إيقاف ⛔",
        style=discord.ButtonStyle.danger,
        custom_id="mm2:stop",
    )
    async def stop_game(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                "فقط صاحب الأمر يستطيع إيقاف تسجيل MM2.",
                ephemeral=True,
            )
            return
        if self.started or self.cancelled:
            await interaction.response.send_message(
                "انتهى التسجيل بالفعل.",
                ephemeral=True,
            )
            return

        self.cancelled = True
        self.started = True
        self.stop()
        await disable_view(self, self.message)
        if self.message is not None:
            try:
                await self.message.edit(
                    content="⛔ تم إيقاف تسجيل MM2.",
                    embed=None,
                    view=self,
                )
            except (discord.NotFound, discord.HTTPException):
                pass
        await self.release_game()

    async def finish_registration(self) -> None:
        if self.started or self.cancelled:
            return
        self.started = True
        self.stop()
        await disable_view(self, self.message)
        if self.message is not None:
            try:
                await self.message.edit(
                    embed=discord.Embed(
                        title="🔫 MM2",
                        description="⏰ انتهى التسجيل. يتم توزيع الأدوار الآن.",
                        color=discord.Color.red(),
                    ),
                    view=self,
                )
            except (discord.NotFound, discord.HTTPException):
                pass

        if len(self.players) < MM2_MIN_PLAYERS:
            await self.ctx.send(
                f"❌ أُلغيت لعبة MM2، يجب توفر {MM2_MIN_PLAYERS} لاعبين على الأقل."
            )
            await self.release_game()
            return
        await run_mm2_game(
            self.ctx,
            self.players,
            self.release_game,
            self.player_interactions,
        )

    async def on_timeout(self) -> None:
        await self.finish_registration()


@dataclass
class MM2Game:
    ctx: commands.Context[Bot]
    players: list[discord.Member]
    release_game: Callable[[], Awaitable[None]]
    player_interactions: dict[int, discord.Interaction] | None = None

    def __post_init__(self) -> None:
        if self.player_interactions is None:
            self.player_interactions = {}
        self.player_ids = {player.id for player in self.players}
        self.killer, self.sheriff = random.sample(self.players, 2)
        self.alive: set[discord.Member] = set(self.players)
        self.killer_action_used = False
        self.sheriff_action_used = False
        self.game_over = False
        self.role_access: MM2RoleAccessView | None = None
        self.role_access_message: discord.Message | None = None
        self.private_views: dict[int, View] = {}
        self.private_view_messages: dict[int, discord.Message] = {}
        self.action_task: asyncio.Task[None] | None = None
        self.lock = asyncio.Lock()

    def alive_players(self) -> list[discord.Member]:
        return [player for player in self.players if player in self.alive]

    def role_for(self, player: discord.Member) -> str:
        if player.id == self.killer.id:
            return "killer"
        if player.id == self.sheriff.id:
            return "sheriff"
        return "innocent"

    def build_private_panel(
        self,
        player: discord.Member,
    ) -> tuple[discord.Embed, View | None]:
        role = self.role_for(player)
        if role == "killer":
            embed = discord.Embed(
                title="🔪 دورك: القاتل",
                description=(
                    "مهمتك قتل لاعب واحد قبل أن يكتشفك الشريف.\n"
                    "اختر هدفاً من أزرار القتل أدناه."
                ),
                color=discord.Color.dark_red(),
            )
            return embed, MM2ActionView(self, player, role)
        if role == "sheriff":
            embed = discord.Embed(
                title="🔫 دورك: الشريف",
                description=(
                    "معك سلاح وطلقة واحدة فقط.\n"
                    "اختر لاعباً واحداً لإطلاق النار عليه. إذا أصبت القاتل "
                    "يفوز الأبرياء."
                ),
                color=discord.Color.blue(),
            )
            return embed, MM2ActionView(self, player, role)
        return (
            discord.Embed(
                title="🧍 دورك: بريء",
                description=(
                    "لا تملك سلاحاً. حاول معرفة ما يحدث وابقَ على قيد الحياة."
                ),
                color=discord.Color.green(),
            ),
            None,
        )

    async def register_private_view(
        self,
        player: discord.Member,
        view: View | None,
    ) -> None:
        if view is not None:
            self.private_views[player.id] = view
            if isinstance(view, MM2ActionView):
                self.private_view_messages.pop(player.id, None)

    async def start(self) -> None:
        self.role_access = MM2RoleAccessView(self)
        self.role_access_message = await self.ctx.send(
            embed=discord.Embed(
                title="🔫 MM2 — الأدوار سرية",
                description=(
                    "تم إرسال دور كل لاعب له تلقائياً برسالة **Only you see this** "
                    "داخل نفس الروم.\n"
                    "إذا اختفت رسالتك، استخدم زر **إعادة فتح دورك**.\n"
                    "لا تكشف دورك لبقية اللاعبين."
                ),
                color=discord.Color.red(),
            ),
            view=self.role_access,
        )
        self.role_access.message = self.role_access_message
        await self.send_initial_roles()
        self.action_task = asyncio.create_task(self._action_timeout())

    async def send_initial_roles(self) -> None:
        """Send each role privately through the player's join interaction."""

        if self.role_access is None:
            return
        for player in self.players:
            interaction = self.player_interactions.get(player.id)
            if interaction is None:
                continue
            embed, private_view = self.role_access.get_private_panel(player)
            try:
                if private_view is None:
                    await interaction.followup.send(
                        embed=embed,
                        ephemeral=True,
                    )
                else:
                    private_view.message = await interaction.followup.send(
                        embed=embed,
                        view=private_view,
                        ephemeral=True,
                        wait=True,
                    )
                await self.register_private_view(player, private_view)
            except discord.HTTPException:
                continue

    async def _action_timeout(self) -> None:
        try:
            await asyncio.sleep(MM2_ACTION_SECONDS)
            await self.finish(
                "⏰ انتهى وقت MM2 دون حسم. فاز القاتل لأنه بقي على قيد الحياة."
            )
        except asyncio.CancelledError:
            return

    async def _finish_locked(self, message: str) -> None:
        if self.game_over:
            return
        self.game_over = True
        if self.action_task is not None:
            current_task = asyncio.current_task()
            if self.action_task is not current_task:
                self.action_task.cancel()
        await disable_view(self.role_access, self.role_access_message)
        if self.role_access is not None:
            self.role_access.stop()
        for view in self.private_views.values():
            await disable_view(view, getattr(view, "message", None))
            view.stop()
        await self.ctx.send(message)
        await self.release_game()

    async def finish(self, message: str) -> None:
        async with self.lock:
            await self._finish_locked(message)

    async def announce_sheriff_death(self, reason: str) -> None:
        view = MM2SheriffDeathView()
        view.message = await self.ctx.send(
            content=(
                "🚨 **تم قتل الشريف!**\n"
                f"{reason}\n"
                "اضغط الزر لتأكيد الخبر، وسيُغلق بعد أول ضغطة."
            ),
            view=view,
        )

    async def kill_player(
        self,
        interaction: discord.Interaction,
        killer: discord.Member,
        target: discord.Member,
        view: MM2ActionView,
    ) -> None:
        async with self.lock:
            if self.game_over:
                await interaction.response.send_message(
                    "انتهت اللعبة.",
                    ephemeral=True,
                )
                return
            if killer.id != self.killer.id:
                await interaction.response.send_message(
                    "لا تملك صلاحية القتل.",
                    ephemeral=True,
                )
                return
            if self.killer_action_used:
                await interaction.response.send_message(
                    "استخدمت محاولة القتل بالفعل.",
                    ephemeral=True,
                )
                return
            if target not in self.alive:
                await interaction.response.send_message(
                    "هذا اللاعب خرج من اللعبة.",
                    ephemeral=True,
                )
                return

            self.killer_action_used = True
            self.alive.remove(target)
            await interaction.response.edit_message(
                content=f"🔪 اخترت هدفك: **{target.display_name}**.",
                view=view,
            )
            view.stop()
            await disable_view(view, view.message)
            if target.id == self.sheriff.id:
                await self.announce_sheriff_death(
                    f"تم إسقاط الشريف بواسطة القاتل."
                )
                await self._finish_locked("🏆 فاز القاتل بعد مقتل الشريف.")
            else:
                await self.ctx.send(
                    f"💥 تم قتل لاعب في MM2: {target.mention}."
                )
                await self.ctx.send(
                    "🔎 ما زالت فرصة الشريف قائمة. استخدم سلاحك إذا كنت الشريف."
                )

    async def sheriff_shoot(
        self,
        interaction: discord.Interaction,
        sheriff: discord.Member,
        target: discord.Member,
        view: MM2ActionView,
    ) -> None:
        async with self.lock:
            if self.game_over:
                await interaction.response.send_message(
                    "انتهت اللعبة.",
                    ephemeral=True,
                )
                return
            if sheriff.id != self.sheriff.id:
                await interaction.response.send_message(
                    "لا تملك صلاحية استخدام هذا السلاح.",
                    ephemeral=True,
                )
                return
            if self.sheriff_action_used:
                await interaction.response.send_message(
                    "استخدمت طلقتك بالفعل.",
                    ephemeral=True,
                )
                return
            if target not in self.alive:
                await interaction.response.send_message(
                    "هذا اللاعب خرج من اللعبة.",
                    ephemeral=True,
                )
                return

            self.sheriff_action_used = True
            await interaction.response.edit_message(
                content=f"🔫 اخترت هدفك: **{target.display_name}**.",
                view=view,
            )
            view.stop()
            await disable_view(view, view.message)
            if target.id == self.killer.id:
                self.alive.remove(target)
                await self.ctx.send(
                    f"🎯 أصاب الشريف القاتل ({target.mention})!\n"
                    "🏆 فاز الشريف والأبرياء."
                )
                await self._finish_locked("✅ انتهت لعبة MM2 بفوز الشريف والأبرياء.")
            else:
                self.alive.remove(target)
                await self.announce_sheriff_death(
                    "أطلق الشريف النار على بريء، فخسر حياته."
                )
                await self._finish_locked("🏆 فاز القاتل بعد مقتل الشريف.")


async def run_mm2_game(
    ctx: commands.Context[Bot],
    players: list[discord.Member],
    release_game: Callable[[], Awaitable[None]],
    player_interactions: dict[int, discord.Interaction] | None = None,
) -> None:
    game = MM2Game(ctx, players, release_game, player_interactions)
    await game.start()


def setup_mm2(
    bot: Bot,
    blocked_guilds: set[int] | None = None,
    can_start_game: Callable[[discord.Member], bool] | None = None,
    register_menu_option: Callable[
        [discord.SelectOption, Callable[[discord.Interaction, discord.Member], Awaitable[None]]],
        None,
    ]
    | None = None,
) -> None:
    """Register the !mm2 command on the existing bot."""

    if getattr(bot, "_mm2_registered", False):
        return

    active_mm2_guilds: set[int] = set()
    blocked_guilds = blocked_guilds if blocked_guilds is not None else set()

    if register_menu_option is not None:
        async def show_mm2_menu_notice(
            interaction: discord.Interaction,
            player: discord.Member,
        ) -> None:
            await interaction.response.send_message(
                "🔫 لعبة MM2 ستتوفر قريباً في القائمة. يمكنك تشغيلها حالياً "
                "بالأمر `!mm2`.",
                ephemeral=True,
            )

        register_menu_option(
            discord.SelectOption(
                label="MM2 — قريباً",
                value="mm2_soon",
                description="لعبة القاتل والشريف قيد التجهيز",
                emoji="🔫",
            ),
            show_mm2_menu_notice,
        )

    @bot.command(name="mm2")
    @commands.guild_only()
    async def start_mm2(ctx: commands.Context[Bot]) -> None:
        if ctx.guild is None:
            return
        if (
            can_start_game is not None
            and isinstance(ctx.author, discord.Member)
            and not can_start_game(ctx.author)
        ):
            await ctx.send(
                "❌ لا تملك صلاحية بدء الألعاب. تحتاج إلى رتبة بدء الألعاب "
                "المحددة في إعدادات السيرفر."
            )
            return
        if ctx.guild.id in active_mm2_guilds or ctx.guild.id in blocked_guilds:
            await ctx.send("⚠️ توجد لعبة جارية بالفعل في هذا السيرفر.")
            return

        active_mm2_guilds.add(ctx.guild.id)
        blocked_guilds.add(ctx.guild.id)

        async def release_game() -> None:
            active_mm2_guilds.discard(ctx.guild.id)
            blocked_guilds.discard(ctx.guild.id)

        join_view = MM2JoinView(ctx, release_game)
        try:
            join_view.message = await ctx.send(
                embed=join_view.build_embed(),
                view=join_view,
            )
        except Exception:
            active_mm2_guilds.discard(ctx.guild.id)
            raise

    @start_mm2.error
    async def start_mm2_error(
        ctx: commands.Context[Bot],
        error: commands.CommandError,
    ) -> None:
        if isinstance(error, commands.NoPrivateMessage):
            await ctx.send("❌ الأمر `!mm2` متاح داخل السيرفر فقط.")
            return
        raise error

    bot._mm2_registered = True