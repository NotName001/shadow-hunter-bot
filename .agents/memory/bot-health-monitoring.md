---
name: Bot health monitoring
description: Durable guidance for exposing a health check from a long-running bot in this shared Replit workspace.
---

The Discord bot should expose a small HTTP health endpoint for uptime monitors, using Replit's assigned `PORT` in deployment and a fallback when the shared development workspace already has that port occupied.

**Why:** The workspace can run the bot alongside another artifact service that already owns the default HTTP port, while a published bot deployment runs in its own process and needs the assigned port for public routing.

**How to apply:** External monitors must use the published public URL plus `/health`, never localhost or the development domain. A Reserved VM is the appropriate deployment target for a continuously running Discord bot; UptimeRobot is a monitor, not the primary process supervisor.