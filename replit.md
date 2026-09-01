# Shadow Hunter Bot

لعبة Discord عربية للاختباء والمطاردة، مبنية باستخدام `discord.py`.

## Run & Operate

- `pnpm --filter @workspace/api-server run dev` — run the API server (port 5000)
- `python main.py` — run the Discord bot
- `pnpm run typecheck` — full typecheck across all packages
- `pnpm run build` — typecheck + build all packages
- `pnpm --filter @workspace/api-spec run codegen` — regenerate API hooks and Zod schemas from the OpenAPI spec
- `pnpm --filter @workspace/db run push` — push DB schema changes (dev only)
- Required env: `DATABASE_URL` — Postgres connection string
- Required secret: `DISCORD_BOT_TOKEN` — Discord bot token

## Stack

- pnpm workspaces, Node.js 24, TypeScript 5.9
- API: Express 5
- DB: PostgreSQL + Drizzle ORM
- Validation: Zod (`zod/v4`), `drizzle-zod`
- API codegen: Orval (from OpenAPI spec)
- Build: esbuild (CJS bundle)

## Where things live

- `shadow-hunter-bot/discord_bot.py` — Shadow Hunter game phases, views, settings, and commands
- `mm2_game.py` — independent MM2 game, registration, roles, actions, and public announcements
- `main.py` — composition entrypoint that registers the independent game modules and their menu entries
- `shadow-hunter-bot/requirements.txt` — Python dependency

## Architecture decisions

- One active round per Discord server prevents overlapping games and confusing button interactions. The registration panel shows a live countdown and lets the original starter cancel it, or any member with the configured start role when one is set.
- Active round state and server settings are intentionally in memory; restarting the process clears them.
- Player points and purchased tools are persisted in a local JSON file, so the reward wallet survives bot restarts without adding database setup.
- All user-facing actions are exposed through the `!منيو`/`!قائمة` hub in the order Shadow Hunter, MM2 soon, then server and game settings. Shadow Hunter contains its store, points, abilities, and guide; `!صائد` remains the direct start shortcut.
- `DISCORD_BOT_TOKEN` is read at startup from Replit Secrets; `DISCORD_TOKEN` remains a legacy fallback for compatibility.
- Role instructions and location confirmations use Discord ephemeral responses in the same channel; public game boards show location names and buttons without revealing any player's selected location, and the bot does not send game instructions by DM.
- Server settings are held in memory per guild. The start role is global for every game, including Shadow Hunter and MM2; Shadow Hunter-only settings are explicitly labeled and cover the player cap, 1–5 hunters, random spot assignment, and the store/points switch.
- Each hunt result opens an 8-second public relocation board for surviving hiders; their new location is confirmed privately, then the public hunter location board stays available for the next attempt.
- Registration capacity expands only within the current game when full: it adds up to 5 player slots and one hunter, capped by the configured limits; the second round uses the same expanded roster and hunter count without changing guild settings.
- MM2 is registered as a separate lightweight game with `!mm2`: one killer, one sheriff with one shot, and innocents. Roles are sent automatically through ephemeral same-channel follow-ups when registration ends; a public re-open button remains available, and sheriff-death confirmation is a public one-click button.

## Product

Players open `!منيو`, choose **بدء لعبة**, then join with a button and play two rounds on the palace and farm maps in random order. Hiders choose hidden Arabic map locations, while randomly selected hunters receive a clue, two search attempts, and one radar use per round. Hunters earn 20 points per catch; surviving hiders earn 50 points per round. The tools and points section sells role-specific tools and arms one owned tool at a time.

## User preferences

_Populate as you build — explicit user instructions worth remembering across sessions._

## Gotchas

_Populate as you build — sharp edges, "always run X before Y" rules._

## Pointers

- See the `pnpm-workspace` skill for workspace structure, TypeScript setup, and package details
