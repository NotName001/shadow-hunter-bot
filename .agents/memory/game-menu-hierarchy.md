---
name: Game menu hierarchy
description: The durable navigation structure for the bot menu.
---

The `!منيو` and `!قائمة` main menu is game-first: Shadow Hunter, MM2 soon, then server and game settings. Shadow Hunter contains its start action, store/points/abilities, and guide/maps. The start role is global for all games; Shadow Hunter-specific admin switches, such as store blocking, are labeled accordingly in settings.

**Why:** Separating game features from server administration keeps the player flow simple and prevents settings for one game from looking global or belonging to another game.

**How to apply:** Add future game features inside their game section; reserve the final main-menu section for server/game administration, and classify new settings as global or game-specific.