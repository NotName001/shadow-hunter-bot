---
name: MM2 game
description: Durable rules for the lightweight MM2 mode.
---

MM2 is a separate lightweight game mode: one killer, one sheriff with one shot, and innocent players. Roles and action controls stay private in the same channel; sheriff-death confirmation is public and one-click.

**Why:** The mode is intentionally simpler than Shadow Hunter and should not inherit its maps, points, shop, or multi-round flow.

**How to apply:** Keep MM2 state and registration independent, preserve role secrecy through ephemeral responses, and ensure terminal actions disable their controls.