"""Neutral menu hub shared by all Discord games."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import discord
from discord.ext import commands
from discord.ui import Select, View


GameMenuHandler = Callable[
    [discord.Interaction, discord.Member],
    Awaitable[None],
]
_game_menu_options: list[discord.SelectOption] = []
_game_menu_handlers: dict[str, GameMenuHandler] = {}


def register_game_menu_option(
    option: discord.SelectOption,
    handler: GameMenuHandler,
) -> None:
    """Register or replace one game's entry in the shared menu."""

    for index, current in enumerate(_game_menu_options):
        if current.value == option.value:
            _game_menu_options[index] = option
            break
    else:
        _game_menu_options.append(option)
    _game_menu_handlers[option.value] = handler


class MainMenuView(View):
    """Shared menu that is populated by the registered game modules."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=300)
        self.player = player
        self.message: discord.Message | None = None

        options = [
            *_game_menu_options,
            discord.SelectOption(
                label="إعدادات السيرفر والألعاب",
                value="server_games",
                description="إعدادات الألعاب المسجلة في هذا السيرفر",
                emoji="⚙️",
            ),
        ]
        select = Select(
            placeholder="اختر لعبة أو إعدادات السيرفر والألعاب",
            options=options,
            custom_id="menu:main",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه القائمة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر قسماً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        action = select.values[0]
        handler = _game_menu_handlers.get(action)
        if handler is not None:
            await handler(interaction, self.player)
            return

        await interaction.response.send_message(
            "إعدادات السيرفر والألعاب متاحة من لوحة الإدارة.",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.HTTPException):
                pass


def build_main_menu_embed() -> discord.Embed:
    return discord.Embed(
        title="🎮 قائمة الألعاب",
        description=(
            "اختر اللعبة من القائمة، أو افتح إعدادات السيرفر والألعاب.\n"
            "كل لعبة تضيف خياراتها من ملفها المستقل."
        ),
        color=discord.Color.dark_purple(),
    )


def setup_game_menu(bot: commands.Bot) -> None:
    """Register the shared !منيو/!قائمة command on the assembled bot."""

    if getattr(bot, "_game_menu_registered", False):
        return

    @bot.command(name="منيو", aliases=["قائمة"])
    @commands.guild_only()
    async def main_menu(ctx: commands.Context[commands.Bot]) -> None:
        if not isinstance(ctx.author, discord.Member):
            return
        view = MainMenuView(ctx.author)
        view.message = await ctx.send(
            embed=build_main_menu_embed(),
            view=view,
        )

    bot._game_menu_registered = True