"""Production entry point for the Shadow Hunter Discord bot."""

import runpy


def main():
    runpy.run_path("shadow-hunter-bot/discord_bot.py", run_name="__main__")


if __name__ == "__main__":
    main()
