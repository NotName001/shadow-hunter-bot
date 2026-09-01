"""Production entry point that assembles the bot's independent game modules."""

import runpy

from mm2_game import setup_mm2


def load_app():
    """Load Shadow Hunter, then attach independent game modules."""

    app = runpy.run_path(
        "shadow-hunter-bot/discord_bot.py",
        run_name="shadow_hunter_runtime",
    )

    def can_start_any_game(member):
        settings = app["get_guild_settings"](member.guild.id)
        return app["can_start_game"](member, settings)

    setup_mm2(
        app["bot"],
        app["active_guilds"],
        can_start_any_game,
        app["register_game_menu_option"],
    )
    return app


def main():
    app = load_app()
    app["start_health_server"]()
    app["bot"].run(app["get_token"]())


if __name__ == "__main__":
    main()
