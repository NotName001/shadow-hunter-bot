---
name: Registration timeout
description: The reliable handoff from registration to the first game round.
---

Registration must transition to the game from the bot-owned countdown task when it reaches zero. The Discord View timeout is only a fallback, and both paths must be idempotent.

**Why:** Message edits and Discord component timeout callbacks are separate lifecycles; relying only on the View timeout can leave a registration panel expired without starting the game.

**How to apply:** Keep one guarded finish-registration method, mark the view as started before launching the game, and ignore later timeout or button events.