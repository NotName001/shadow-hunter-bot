---
name: Hunt round windows
description: The private hunter-panel behavior between successive search attempts.
---

After a relocation opportunity, each hunter receives a new private search-only window. The previous panel is closed, while attempts, radar uses, and other round state remain unchanged.

**Why:** A fresh panel makes the transition clear and prevents the hunter from confusing the prior search result with the next attempt.

**How to apply:** Reuse the current hunt state when creating or sending the next panel; do not restart the hunter's counters or role reveal.