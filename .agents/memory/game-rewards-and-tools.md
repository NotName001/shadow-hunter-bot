---
name: Game rewards and tools
description: Durable rules for the Shadow Hunter points wallet and purchasable abilities.
---

Player points and purchased tools are intentionally stored in a local JSON wallet
rather than the game-state memory, so a bot restart does not erase earned
progress without requiring a new database integration.

**Why:** The game state is short-lived, but rewards and purchases are player
progress that should survive production restarts while keeping the bot lightweight.

**How to apply:** Award hunters per actual capture and surviving hiders per
round. Activation arms only one owned tool at a time; tools are role-specific
and are consumed when their first applicable in-game effect occurs.