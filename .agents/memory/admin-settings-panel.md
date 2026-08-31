---
name: Admin settings panel
description: The interaction pattern for changing Shadow Hunter server settings.
---

Administrative configuration is presented through one `!إعدادات` select-menu
panel. Actions that need extra input open the smallest native Discord control
needed: a modal for numbers and a role picker for the start role.

**Why:** A single menu is easier for server managers to discover than memorizing
several subcommands, while native controls validate and collect the required
values.

**How to apply:** Keep every setting action in the main panel, enforce the
manager permission again inside interaction callbacks, and preserve the old
text subcommands for compatibility.