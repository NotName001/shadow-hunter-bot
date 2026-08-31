---
name: Public location flow
description: The privacy and pacing rules for Shadow Hunter location choices.
---

Location names and action buttons are intentionally public, but every player's selected location and confirmation must remain ephemeral. Public boards should stay reusable for other eligible players instead of being disabled after one click.

**Why:** Players need a shared, discoverable game surface without exposing hidden positions or making a button disappear for everyone after one player's interaction.

**How to apply:** Keep hider and hunter authorization checks inside callbacks. After each non-terminal hunter result, give surviving hiders a short public relocation window with private confirmations, then restore the hunter controls for the next attempt.