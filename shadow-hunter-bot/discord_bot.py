"""Shadow Hunter, a small Arabic-language Discord hide-and-seek game."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord.ext import commands
from discord.ui import Button, Modal, RoleSelect, Select, TextInput, View

from mm2_game import setup_mm2


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("shadow-hunter")

MAX_PLAYERS: Final = 10
MIN_PLAYERS: Final = 2
MAX_CONFIGURED_PLAYERS: Final = 25
MAX_CONFIGURED_HUNTERS: Final = 5
JOIN_SECONDS: Final = 30
HIDE_SECONDS: Final = 30
HUNT_SECONDS: Final = 90
HUNT_ATTEMPTS: Final = 2
TRAVEL_SECONDS: Final = 5
RELOCATE_SECONDS: Final = 8
BLOCKED_PATH_CHANCE: Final = 0.10
ESCAPE_SUCCESS_CHANCE: Final = 0.40
HUNTER_CATCH_POINTS: Final = 20
HIDER_SURVIVAL_POINTS: Final = 50
PLAYER_DATA_PATH: Final = Path(__file__).with_name("player_data.json")


@dataclass(frozen=True)
class ShopItem:
    name: str
    cost: int
    role: str
    description: str


SHOP_ITEMS: Final[dict[str, ShopItem]] = {
    "decoy": ShopItem(
        name="مجسم تمويه",
        cost=2250,
        role="hider",
        description="ينقذك من أول تفتيش مباشر ناجح لمكانك في الجولة.",
    ),
    "cloak": ShopItem(
        name="عباءة الإخفاء",
        cost=2400,
        role="hider",
        description="تخفيك من أول استخدام للرادار في موقعك خلال الجولة.",
    ),
    "reinforced_radar": ShopItem(
        name="رادار معزز",
        cost=2300,
        role="hunter",
        description="يمنح الصائد استخداماً إضافياً للرادار في الجولة.",
    ),
    "path_shield": ShopItem(
        name="درع الطريق",
        cost=2350,
        role="hunter",
        description="يلغي أول تعطل طريق يتعرض له الصائد في الجولة.",
    ),
}


@dataclass
class PlayerStats:
    points: int = 0
    inventory: dict[str, int] = field(default_factory=dict)

MAPS: Final[dict[str, dict[str, str]]] = {
    "القصر 🏰": {
        "البهو الملكي 👑": "صدى خطوات واسعة ورائحة شموع قديمة...",
        "قاعة العرش 🪑": "صوت قماش ثقيل يتحرك ونسمة باردة...",
        "الممر السري 🕯️": "هواء بارد يمر من بين الجدران وحجر يتحرك...",
        "غرفة المرآة 🪞": "سمعت زجاجاً يهتز وهمسة خلفك...",
        "المطبخ الملكي 🍽️": "صوت أوانٍ معدنية ورائحة خبز ساخن...",
        "البرج 🗼": "صفير رياح قوية وصرير درج حلزوني...",
        "الحديقة المسوّرة 🌹": "حفيف شجيرات وأغصان تخدش الحجارة...",
    },
    "المزرعة 🌾": {
        "الحظيرة 🐄": "خوار بعيد وقش يتحرك تحت الأقدام...",
        "الإسطبل 🐎": "صهيل مكتوم ورائحة جلد رطب...",
        "الحقل 🌾": "حفيف سنابل طويل وصوت غراب...",
        "البئر 💧": "صوت قطرات عميقة وحبل يتأرجح...",
        "المخزن 🧺": "أكياس تتحرك ورائحة حبوب قديمة...",
        "البيت الريفي 🏡": "نافذة تصطدم وصوت أرضية خشبية...",
    },
}


@dataclass
class GuildSettings:
    max_players: int = MAX_PLAYERS
    hunter_count: int = 1
    start_role_id: int | None = None
    auto_assign_random_spot: bool = True
    store_points_enabled: bool = True


intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
active_guilds: set[int] = set()
guild_settings: dict[int, GuildSettings] = {}
player_stats: dict[int, PlayerStats] = {}
armed_abilities: dict[int, str] = {}


def load_player_stats() -> None:
    """Load the points wallet and purchased items from local persistent data."""

    if not PLAYER_DATA_PATH.exists():
        return

    try:
        raw_data = json.loads(PLAYER_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not load player stats")
        return

    if not isinstance(raw_data, dict):
        logger.error("Player stats file has an invalid format")
        return

    for user_id_text, raw_stats in raw_data.items():
        if not isinstance(raw_stats, dict):
            continue
        try:
            user_id = int(user_id_text)
            points = max(0, int(raw_stats.get("points", 0)))
        except (TypeError, ValueError):
            continue

        raw_inventory = raw_stats.get("inventory", {})
        inventory: dict[str, int] = {}
        if isinstance(raw_inventory, dict):
            for item_id, raw_quantity in raw_inventory.items():
                if item_id not in SHOP_ITEMS:
                    continue
                try:
                    quantity = int(raw_quantity)
                except (TypeError, ValueError):
                    continue
                if quantity > 0:
                    inventory[item_id] = quantity
        player_stats[user_id] = PlayerStats(points=points, inventory=inventory)


def save_player_stats() -> None:
    """Persist player stats atomically so a partial write cannot corrupt data."""

    payload = {
        str(user_id): {
            "points": stats.points,
            "inventory": stats.inventory,
        }
        for user_id, stats in player_stats.items()
    }
    temporary_path = PLAYER_DATA_PATH.with_suffix(".json.tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(PLAYER_DATA_PATH)
    except OSError:
        logger.exception("Could not save player stats")
        raise


def get_player_stats(user_id: int) -> PlayerStats:
    return player_stats.setdefault(user_id, PlayerStats())


def award_points(user_id: int, amount: int) -> None:
    if amount <= 0:
        return
    get_player_stats(user_id).points += amount
    save_player_stats()


def inventory_count(user_id: int, item_id: str) -> int:
    return get_player_stats(user_id).inventory.get(item_id, 0)


def add_inventory_item(user_id: int, item_id: str, quantity: int = 1) -> None:
    stats = get_player_stats(user_id)
    stats.inventory[item_id] = stats.inventory.get(item_id, 0) + quantity
    save_player_stats()


def consume_inventory_item(user_id: int, item_id: str) -> None:
    stats = get_player_stats(user_id)
    quantity = stats.inventory.get(item_id, 0)
    if quantity <= 0:
        raise ValueError(f"Player {user_id} does not own {item_id}")
    if quantity == 1:
        stats.inventory.pop(item_id)
    else:
        stats.inventory[item_id] = quantity - 1
    save_player_stats()


def role_label(role: str) -> str:
    return "للمختبئ" if role == "hider" else "للصائد"


def inventory_text(user_id: int) -> str:
    stats = get_player_stats(user_id)
    owned = [
        f"• **{SHOP_ITEMS[item_id].name}** ×{quantity}"
        for item_id, quantity in stats.inventory.items()
        if quantity > 0 and item_id in SHOP_ITEMS
    ]
    return "\n".join(owned) or "لا تملك أدوات حتى الآن."


load_player_stats()


class HealthHandler(BaseHTTPRequestHandler):
    """Tiny public health endpoint for Replit and uptime monitors."""

    def do_GET(self) -> None:
        if self.path.rstrip("/") not in {"", "/health"}:
            self.send_error(404)
            return

        payload = json.dumps(
            {"status": "ok", "service": "shadow-hunter-bot"}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        logger.info("Health check: %s", format % args)


def start_health_server() -> ThreadingHTTPServer:
    """Start the HTTP health server on Replit's assigned port."""

    requested_port = int(os.environ.get("PORT", "8080"))
    ports_to_try = [requested_port]
    if requested_port != 8099:
        ports_to_try.append(8099)

    server: ThreadingHTTPServer | None = None
    for port in ports_to_try:
        try:
            server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
            break
        except OSError as error:
            if port == ports_to_try[-1]:
                raise
            logger.warning(
                "Port %s is busy; trying fallback health port %s: %s",
                port,
                ports_to_try[-1],
                error,
            )

    if server is None:
        raise RuntimeError("Could not start the health server")

    thread = threading.Thread(
        target=server.serve_forever,
        name="health-server",
        daemon=True,
    )
    thread.start()
    logger.info("Health endpoint listening on port %s", port)
    return server


def get_guild_settings(guild_id: int) -> GuildSettings:
    return guild_settings.setdefault(guild_id, GuildSettings())


def can_start_game(member: discord.Member, settings: GuildSettings) -> bool:
    if member.guild_permissions.manage_guild:
        return True
    return settings.start_role_id is None or any(
        role.id == settings.start_role_id for role in member.roles
    )


def can_start_any_game(member: discord.Member) -> bool:
    """Apply the shared server start-role rule to every registered game."""

    return can_start_game(member, get_guild_settings(member.guild.id))


setup_mm2(bot, active_guilds, can_start_any_game)


async def disable_view(view: View, message: discord.Message | None) -> None:
    """Disable controls and reflect their final state in Discord."""

    for item in view.children:
        if isinstance(item, (Button, Select)):
            item.disabled = True

    if message is not None:
        try:
            await message.edit(view=view)
        except (discord.NotFound, discord.HTTPException):
            logger.debug("Could not update an expired game message", exc_info=True)


async def disable_view_buttons_only(
    view: View,
    buttons: list[Button[View]],
    message: discord.Message | None,
) -> None:
    """Disable a subset of buttons without hiding the rest of a private panel."""

    for button in buttons:
        button.disabled = True

    if message is not None:
        try:
            await message.edit(view=view)
        except (discord.NotFound, discord.HTTPException):
            logger.debug("Could not update the private game panel", exc_info=True)


class ShopView(View):
    """One-purchase selector for the points shop."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=180)
        self.player = player
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label=item.name,
                value=item_id,
                description=f"{item.cost} نقطة | {role_label(item.role)}",
            )
            for item_id, item in SHOP_ITEMS.items()
        ]
        select = Select(
            placeholder="اختر أداة واحدة للشراء",
            options=options,
            custom_id="shop:purchase",
        )
        select.callback = self._purchase
        self.add_item(select)

    async def _purchase(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه قائمة المتجر ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر أداة من القائمة أولاً.",
                ephemeral=True,
            )
            return

        item_id = select.values[0]
        item = SHOP_ITEMS[item_id]
        stats = get_player_stats(self.player.id)
        if stats.points < item.cost:
            await interaction.response.send_message(
                f"لا تملك نقاطاً كافية. تحتاج **{item.cost - stats.points}** "
                "نقطة إضافية.",
                ephemeral=True,
            )
            return

        stats.points -= item.cost
        stats.inventory[item_id] = stats.inventory.get(item_id, 0) + 1
        save_player_stats()
        await interaction.response.send_message(
            f"تم شراء **{item.name}** بنجاح.\n"
            f"رصيدك الآن: **{stats.points}** نقطة.\n"
            f"طريقة العمل: {item.description}",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class AbilityView(View):
    """Private activation response delivered through a public menu message."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=180)
        self.player = player
        self.message: discord.Message | None = None
        owned_items = [
            (item_id, item)
            for item_id, item in SHOP_ITEMS.items()
            if inventory_count(player.id, item_id) > 0
        ]
        options = [
            discord.SelectOption(
                label=item.name,
                value=item_id,
                description=(
                    f"{role_label(item.role)} | تملك "
                    f"{inventory_count(player.id, item_id)}"
                ),
            )
            for item_id, item in owned_items
        ]
        select = Select(
            placeholder="اختر قدرة واحدة لتفعيلها",
            options=options,
            max_values=1,
            custom_id="abilities:activate",
        )
        select.callback = self._activate
        self.add_item(select)

    async def _activate(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه قائمة قدرات ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر قدرة من القائمة أولاً.",
                ephemeral=True,
            )
            return

        item_id = select.values[0]
        item = SHOP_ITEMS[item_id]
        if inventory_count(self.player.id, item_id) <= 0:
            await interaction.response.send_message(
                "لم تعد هذه الأداة موجودة في مخزونك.",
                ephemeral=True,
            )
            return
        if self.player.id in armed_abilities:
            armed_item = SHOP_ITEMS[armed_abilities[self.player.id]]
            await interaction.response.send_message(
                f"لديك قدرة مفعلة بالفعل: **{armed_item.name}**. "
                "استخدمها في الجولة القادمة أو انتظر استخدامها.",
                ephemeral=True,
            )
            return

        consume_inventory_item(self.player.id, item_id)
        armed_abilities[self.player.id] = item_id
        await interaction.response.send_message(
            f"تم تفعيل **{item.name}**.\n"
            "ستُستخدم تلقائياً في أول جولة مناسبة لدورك. "
            "يمكنك تفعيل قدرة واحدة فقط في كل مرة.",
            ephemeral=True,
        )
        await disable_view(self, self.message)
        self.stop()

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class SettingsNumberModal(Modal):
    """Modal used by the settings menu for numeric configuration values."""

    def __init__(
        self,
        settings_view: "SettingsView",
        setting_name: str,
        title: str,
        label: str,
        placeholder: str,
    ) -> None:
        super().__init__(title=title, timeout=180)
        self.settings_view = settings_view
        self.setting_name = setting_name
        self.value_input = TextInput(
            label=label,
            placeholder=placeholder,
            min_length=1,
            max_length=2,
            required=True,
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.settings_view.apply_number(
            interaction,
            self.setting_name,
            str(self.value_input.value),
        )


class RoleSettingsView(View):
    """Role picker opened from the main settings select menu."""

    def __init__(self, settings_view: "SettingsView") -> None:
        super().__init__(timeout=180)
        self.settings_view = settings_view
        self.message: discord.Message | None = None
        role_select = RoleSelect(
            placeholder="اختر الرتبة المسموح لها ببدء اللعبة",
            min_values=1,
            max_values=1,
            custom_id="settings:role",
        )
        role_select.callback = self._select_role
        self.add_item(role_select)

    async def _select_role(self, interaction: discord.Interaction) -> None:
        if not self.settings_view.is_authorized(interaction):
            await interaction.response.send_message(
                "هذه القائمة مخصصة لمدير السيرفر الذي فتح الإعدادات.",
                ephemeral=True,
            )
            return

        if self.settings_view.game_is_active():
            await interaction.response.send_message(
                "⚠️ لا يمكن تغيير الإعدادات أثناء وجود لعبة جارية.",
                ephemeral=True,
            )
            return

        role_select = self.children[0]
        if not isinstance(role_select, RoleSelect) or not role_select.values:
            await interaction.response.send_message(
                "اختر رتبة من القائمة أولاً.",
                ephemeral=True,
            )
            return

        role = role_select.values[0]
        settings = get_guild_settings(self.settings_view.guild_id)
        settings.start_role_id = role.id
        await interaction.response.send_message(
            f"✅ تم تحديد {role.mention} كرتبة مسموح لها ببدء اللعبة.",
            ephemeral=True,
        )
        await disable_view(self, self.message)
        self.stop()

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class SettingsView(View):
    """Administrative settings for the server and Shadow Hunter."""

    def __init__(self, admin: discord.Member) -> None:
        super().__init__(timeout=300)
        self.admin = admin
        self.guild_id = admin.guild.id
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label="عام — عرض إعدادات السيرفر والألعاب",
                value="show",
                description="معرفة نطاق كل إعداد وقيمته الحالية",
                emoji="📋",
            ),
            discord.SelectOption(
                label="عام — تعيين رتبة بدء جميع الألعاب",
                value="role_set",
                description="تطبق على صائد الظلال وMM2 وأي ألعاب مستقبلية",
                emoji="👑",
            ),
            discord.SelectOption(
                label="عام — إزالة رتبة بدء جميع الألعاب",
                value="role_remove",
                description="السماح لأي عضو ببدء صائد الظلال وMM2",
                emoji="🚫",
            ),
            discord.SelectOption(
                label="صائد الظلال — الحد الأقصى للاعبين",
                value="players",
                description=f"من {MIN_PLAYERS} إلى {MAX_CONFIGURED_PLAYERS} لاعباً",
                emoji="👥",
            ),
            discord.SelectOption(
                label="صائد الظلال — عدد الصيادين",
                value="hunters",
                description=f"من 1 إلى {MAX_CONFIGURED_HUNTERS} صيادين",
                emoji="👹",
            ),
            discord.SelectOption(
                label="حظر/تفعيل متجر صائد الظلال",
                value="store_points",
                description="تبديل متجر ونقاط لعبة صائد الظلال",
                emoji="🛍️",
            ),
            discord.SelectOption(
                label="صائد الظلال — المكان العشوائي",
                value="random_assignment",
                description="تعيين مكان لمن لم يختر مكاناً في الوقت المحدد",
                emoji="🎲",
            ),
            discord.SelectOption(
                label="عام — إعادة إعدادات السيرفر والألعاب",
                value="reset",
                description="إرجاع الإعدادات العامة وإعدادات صائد الظلال",
                emoji="🔄",
            ),
        ]
        select = Select(
            placeholder="اختر أمراً إدارياً من هنا",
            options=options,
            custom_id="settings:main",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    def is_authorized(self, interaction: discord.Interaction) -> bool:
        return (
            interaction.guild_id == self.guild_id
            and interaction.user.id == self.admin.id
            and isinstance(interaction.user, discord.Member)
            and interaction.user.guild_permissions.manage_guild
        )

    def game_is_active(self) -> bool:
        return self.guild_id in active_guilds

    async def _toggle_random_assignment(
        self,
        interaction: discord.Interaction,
    ) -> None:
        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "هذه النافذة مخصصة لمدير السيرفر الذي فتح الإعدادات.",
                ephemeral=True,
            )
            return
        if self.game_is_active():
            await interaction.response.send_message(
                "⚠️ لا يمكن تغيير الإعدادات أثناء وجود لعبة جارية.",
                ephemeral=True,
            )
            return

        settings = get_guild_settings(self.guild_id)
        settings.auto_assign_random_spot = not settings.auto_assign_random_spot
        state_text = (
            "مفعّل: سيحصل كل مختبئ لم يختر مكاناً على مكان عشوائي."
            if settings.auto_assign_random_spot
            else "معطّل: من لا يختار مكاناً لن يُعيَّن له مكان تلقائياً."
        )
        await interaction.response.send_message(f"✅ {state_text}", ephemeral=True)

    async def _toggle_store_points(
        self,
        interaction: discord.Interaction,
    ) -> None:
        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "هذه النافذة مخصصة لمدير السيرفر الذي فتح الإعدادات.",
                ephemeral=True,
            )
            return
        if self.game_is_active():
            await interaction.response.send_message(
                "⚠️ لا يمكن تغيير الإعدادات أثناء وجود لعبة جارية.",
                ephemeral=True,
            )
            return

        settings = get_guild_settings(self.guild_id)
        settings.store_points_enabled = not settings.store_points_enabled
        state_text = (
            "مفعّل: يمكن للاعبين فتح المتجر وعرض نقاطهم."
            if settings.store_points_enabled
            else "معطّل: تم حظر المتجر والنقاط من قائمة اللاعبين."
        )
        await interaction.response.send_message(f"✅ {state_text}", ephemeral=True)

    async def apply_number(
        self,
        interaction: discord.Interaction,
        setting_name: str,
        raw_value: str,
    ) -> None:
        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "هذه النافذة مخصصة لمدير السيرفر الذي فتح الإعدادات.",
                ephemeral=True,
            )
            return
        if self.game_is_active():
            await interaction.response.send_message(
                "⚠️ لا يمكن تغيير الإعدادات أثناء وجود لعبة جارية.",
                ephemeral=True,
            )
            return

        try:
            value = int(raw_value.strip())
        except ValueError:
            value = 0

        settings = get_guild_settings(self.guild_id)
        if setting_name == "players":
            if not MIN_PLAYERS <= value <= MAX_CONFIGURED_PLAYERS:
                await interaction.response.send_message(
                    f"❌ عدد اللاعبين يجب أن يكون بين {MIN_PLAYERS} و"
                    f"{MAX_CONFIGURED_PLAYERS}.",
                    ephemeral=True,
                )
                return
            settings.max_players = value
            if settings.hunter_count >= value:
                settings.hunter_count = max(1, value - 1)
            await interaction.response.send_message(
                f"✅ الحد الأقصى للاعبين أصبح **{value}**.",
                ephemeral=True,
            )
            return

        maximum = min(MAX_CONFIGURED_HUNTERS, settings.max_players - 1)
        if not 1 <= value <= maximum:
            await interaction.response.send_message(
                f"❌ عدد الصيادين يجب أن يكون بين 1 و{maximum} "
                "حسب إعداد اللاعبين.",
                ephemeral=True,
            )
            return
        settings.hunter_count = value
        await interaction.response.send_message(
            f"✅ سيشارك **{value}** صيادين في كل جولة.",
            ephemeral=True,
        )

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "هذه القائمة مخصصة لمدير السيرفر الذي فتح الإعدادات.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر أمراً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        action = select.values[0]
        settings = get_guild_settings(self.guild_id)
        if action == "show":
            await interaction.response.send_message(
                embed=discord.Embed(
                    title="⚙️ إعدادات السيرفر والألعاب الحالية",
                    description=(
                        "👑 **إعداد عام لكل الألعاب:** رتبة بدء اللعبة تطبق على "
                        "صائد الظلال وMM2.\n"
                        "🌑 **إعدادات صائد الظلال:** اللاعبون، الصيادون، "
                        "المتجر والنقاط، والمكان العشوائي.\n\n"
                        + settings_text(interaction.guild, settings)
                    ),
                    color=discord.Color.blurple(),
                ),
                ephemeral=True,
            )
            return

        if self.game_is_active():
            await interaction.response.send_message(
                "⚠️ لا يمكن تغيير الإعدادات أثناء وجود لعبة جارية.",
                ephemeral=True,
            )
            return

        if action == "role_set":
            role_view = RoleSettingsView(self)
            await interaction.response.send_message(
                "👑 اختر الرتبة المسموح لها ببدء **جميع الألعاب** "
                "(صائد الظلال وMM2 والألعاب المستقبلية):",
                view=role_view,
                ephemeral=True,
            )
            role_view.message = await interaction.original_response()
            return

        if action == "role_remove":
            settings.start_role_id = None
            await interaction.response.send_message(
                "✅ تم إلغاء شرط الرتبة، ويمكن لأي عضو بدء جميع الألعاب.",
                ephemeral=True,
            )
            return

        if action == "players":
            await interaction.response.send_modal(
                SettingsNumberModal(
                    self,
                    "players",
                    "تغيير عدد اللاعبين",
                    "الحد الأقصى للاعبين",
                    f"رقم من {MIN_PLAYERS} إلى {MAX_CONFIGURED_PLAYERS}",
                )
            )
            return

        if action == "hunters":
            maximum = min(MAX_CONFIGURED_HUNTERS, settings.max_players - 1)
            await interaction.response.send_modal(
                SettingsNumberModal(
                    self,
                    "hunters",
                    "تغيير عدد الصيادين",
                    "عدد الصيادين",
                    f"رقم من 1 إلى {maximum}",
                )
            )
            return

        if action == "store_points":
            await self._toggle_store_points(interaction)
            return

        if action == "random_assignment":
            await self._toggle_random_assignment(interaction)
            return

        settings = GuildSettings()
        guild_settings[self.guild_id] = settings
        await interaction.response.send_message(
            "✅ تمت إعادة إعدادات السيرفر والألعاب للوضع الافتراضي.",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class HideView(View):
    def __init__(
        self,
        player: discord.Member,
        on_spot_selected: Callable[[discord.Member, str], int],
        locations: dict[str, str],
        on_interaction: Callable[[discord.Interaction], None],
    ) -> None:
        super().__init__(timeout=HIDE_SECONDS)
        self.player = player
        self.on_spot_selected = on_spot_selected
        self.locations = locations
        self.on_interaction = on_interaction
        self.hiding_spot: str | None = None
        self.teleport_used = False
        self.teleport_mode = False
        self.location_buttons: list[Button[View]] = []
        self.message: discord.Message | None = None

        for location in self.locations:
            button = Button(
                label=location,
                style=discord.ButtonStyle.secondary,
                custom_id=f"hide:{location}",
            )
            button.callback = self._make_callback(location)
            self.location_buttons.append(button)
            self.add_item(button)

        teleport_button = Button(
            label="🌀 نقل (مرة واحدة)",
            style=discord.ButtonStyle.primary,
            custom_id="hide:teleport",
            disabled=True,
        )
        teleport_button.callback = self._teleport
        self.add_item(teleport_button)
        self.teleport_button = teleport_button

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            self.on_interaction(interaction)
            if interaction.user.id != self.player.id:
                await interaction.response.send_message(
                    "هذه الرسالة الخاصة ليست مخصصة لك.",
                    ephemeral=True,
                )
                return

            if self.hiding_spot is not None and not self.teleport_mode:
                await interaction.response.send_message(
                    "لقد اخترت مكان اختبائك بالفعل. استخدم زر **النقل** إذا أردت تغييره.",
                    ephemeral=True,
                )
                return

            self.hiding_spot = location
            companions = self.on_spot_selected(self.player, location)
            if self.teleport_mode:
                self.teleport_mode = False
                self.teleport_used = True
                result = (
                    f"🌀 تم نقلك إلى **{location}**!\n"
                    f"يوجد معك الآن **{companions}** مختبئين آخرين.\n"
                    "تم استهلاك قدرة النقل، ولن تؤثر على محاولة الصائد."
                )
            else:
                result = (
                    f"اختبأت في **{location}**! 🤫\n"
                    f"يوجد معك الآن **{companions}** مختبئين آخرين.\n"
                    "يمكنك استخدام النقل مرة واحدة قبل انتهاء الوقت."
                )
            await interaction.response.send_message(
                result,
                ephemeral=True,
            )
            self._update_controls()
            if self.teleport_used:
                await disable_view(self, self.message)
                self.stop()
            elif self.message is not None:
                try:
                    await self.message.edit(view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.debug("Could not update the hiding panel", exc_info=True)

        return callback

    async def _teleport(self, interaction: discord.Interaction) -> None:
        self.on_interaction(interaction)
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه الرسالة الخاصة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        if self.hiding_spot is None:
            await interaction.response.send_message(
                "اختر مكان اختبائك أولاً قبل استخدام النقل.",
                ephemeral=True,
            )
            return

        if self.teleport_used:
            await interaction.response.send_message(
                "استخدمت قدرة النقل بالفعل.",
                ephemeral=True,
            )
            return

        self.teleport_mode = True
        self.teleport_button.disabled = True
        for location_button in self.location_buttons:
            location_button.disabled = False

        await interaction.response.send_message(
            "🌀 اختر مكانك الجديد الآن. هذه قدرتك الوحيدة على النقل.",
            ephemeral=True,
        )
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not open the teleport controls", exc_info=True)

    def _update_controls(self) -> None:
        location_disabled = self.hiding_spot is not None and not self.teleport_mode
        for location_button in self.location_buttons:
            location_button.disabled = location_disabled
        self.teleport_button.disabled = (
            self.hiding_spot is None or self.teleport_used or self.teleport_mode
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class PrivateAccessView(View):
    """Public entry button that opens a private ephemeral game panel."""

    def __init__(
        self,
        allowed_players: list[discord.Member],
        build_private_view: Callable[
            [discord.Member], tuple[discord.Embed, View]
        ],
        on_revealed: Callable[
            [discord.Interaction, discord.Member, View], Awaitable[None]
        ],
        timeout: float,
        locations: tuple[str, ...] = (),
        on_public_location: (
            Callable[[discord.Interaction, str], Awaitable[None]] | None
        ) = None,
        on_public_radar: (
            Callable[[discord.Interaction, str], Awaitable[None]] | None
        ) = None,
        location_phase: str = "locations",
    ) -> None:
        super().__init__(timeout=timeout)
        self.allowed_player_ids = {player.id for player in allowed_players}
        self.build_private_view = build_private_view
        self.on_revealed = on_revealed
        self.message: discord.Message | None = None
        self.revealed_player_ids: set[int] = set()
        self.private_views: dict[int, View] = {}
        self.private_embeds: dict[int, discord.Embed] = {}
        self.on_public_location = on_public_location
        self.on_public_radar = on_public_radar
        for location in locations:
            location_button = Button(
                label=f"📍 {location}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"public:{location_phase}:{location}",
            )
            location_button.callback = self._make_public_location_callback(location)
            self.add_item(location_button)
        if on_public_radar is not None:
            for location in locations:
                radar_button = Button(
                    label=f"📡 {location}",
                    style=discord.ButtonStyle.primary,
                    custom_id=f"public:{location_phase}:radar:{location}",
                )
                radar_button.callback = self._make_public_radar_callback(location)
                self.add_item(radar_button)

    @discord.ui.button(
        label="فتح لوحة الدور والقدرات",
        style=discord.ButtonStyle.primary,
        custom_id="shadow-hunter:private-access",
    )
    async def reveal(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذه اللعبة متاحة داخل السيرفر فقط.",
                ephemeral=True,
            )
            return

        if interaction.user.id not in self.allowed_player_ids:
            await interaction.response.send_message(
                "هذه اللوحة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        private_view = self.private_views.get(interaction.user.id)
        private_embed = self.private_embeds.get(interaction.user.id)
        is_first_reveal = private_view is None or private_embed is None
        if is_first_reveal:
            private_embed, private_view = self.build_private_view(interaction.user)
            self.private_views[interaction.user.id] = private_view
            self.private_embeds[interaction.user.id] = private_embed
            self.revealed_player_ids.add(interaction.user.id)
        await interaction.response.send_message(
            embed=private_embed,
            view=private_view,
            ephemeral=True,
        )
        private_view.message = await interaction.original_response()
        if is_first_reveal:
            await self.on_revealed(interaction, interaction.user, private_view)

    def _make_public_location_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id not in self.allowed_player_ids:
                await interaction.response.send_message(
                    "هذه الأزرار مخصصة للمشاركين في هذه المرحلة.",
                    ephemeral=True,
                )
                return
            if self.on_public_location is None:
                await interaction.response.send_message(
                    "اختيار الأماكن غير متاح حالياً.",
                    ephemeral=True,
                )
                return
            await self.on_public_location(interaction, location)

        return callback

    def _make_public_radar_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id not in self.allowed_player_ids:
                await interaction.response.send_message(
                    "أزرار الرادار مخصصة للصيادين فقط.",
                    ephemeral=True,
                )
                return
            if self.on_public_radar is None:
                await interaction.response.send_message(
                    "الرادار غير متاح حالياً.",
                    ephemeral=True,
                )
                return
            await self.on_public_radar(interaction, location)

        return callback

    async def disable_reveal_button(self) -> None:
        """Close role-reveal without hiding the public location controls."""

        for item in self.children:
            if (
                isinstance(item, Button)
                and item.custom_id == "shadow-hunter:private-access"
            ):
                item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not disable the role reveal button", exc_info=True)

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class PublicLocationView(View):
    """Reusable public location board with private per-player confirmations."""

    def __init__(
        self,
        allowed_players: list[discord.Member],
        locations: tuple[str, ...],
        on_select: Callable[[discord.Interaction, str], Awaitable[None]],
        timeout: float,
        custom_id_prefix: str,
    ) -> None:
        super().__init__(timeout=timeout)
        self.allowed_player_ids = {player.id for player in allowed_players}
        self.on_select = on_select
        self.message: discord.Message | None = None
        for location in locations:
            button = Button(
                label=f"📍 {location}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"{custom_id_prefix}:{location}",
            )
            button.callback = self._make_callback(location)
            self.add_item(button)

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id not in self.allowed_player_ids:
                await interaction.response.send_message(
                    "هذا اللوح مخصص للمشاركين في المرحلة الحالية.",
                    ephemeral=True,
                )
                return
            await self.on_select(interaction, location)

        return callback

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class EscapeView(View):
    """One-time hidden escape controls shown to hiders under threat."""

    def __init__(
        self,
        player: discord.Member,
        current_location: str,
        locations: dict[str, str],
        on_escape: Callable[[discord.Member, str], str],
    ) -> None:
        super().__init__(timeout=TRAVEL_SECONDS)
        self.player = player
        self.current_location = current_location
        self.on_escape = on_escape
        self.message: discord.Message | None = None
        self.used = False

        for location in locations:
            if location == current_location:
                continue
            button = Button(
                label=f"غيّر إلى: {location}",
                style=discord.ButtonStyle.success,
                custom_id=f"escape:{location}",
            )
            button.callback = self._make_callback(location)
            self.add_item(button)

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message(
                    "هذه الرسالة المخفية ليست مخصصة لك.",
                    ephemeral=True,
                )
                return

            if self.used:
                await interaction.response.send_message(
                    "استخدمت قدرة تغيير المكان بالفعل.",
                    ephemeral=True,
                )
                return

            escape_result = self.on_escape(self.player, location)
            if escape_result == "unavailable":
                await interaction.response.send_message(
                    "لم تعد قدرة تغيير المكان متاحة.",
                    ephemeral=True,
                )
                return

            self.used = True
            for item in self.children:
                if isinstance(item, Button):
                    item.disabled = True
            if escape_result == "success":
                content = (
                    f"🛟 نجوت! غيّرت مكانك إلى **{location}**.\n"
                    "استخدمت قدرة تغيير المكان ولن يستهلك ذلك محاولة الصائد."
                )
            else:
                content = (
                    "💥 فشل الهروب هذه المرة! بقيت في مكانك الأصلي، "
                    f"ونسبة نجاح الهروب كانت {ESCAPE_SUCCESS_CHANCE:.0%}.\n"
                    "سيستمر الصائد في الوصول إلى الموقع."
                )
            await interaction.response.edit_message(
                content=content,
                view=self,
            )
            self.stop()

        return callback

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class HuntView(View):
    def __init__(
        self,
        hunter: discord.Member,
        hiding_spots: dict[discord.Member, str],
        locations: dict[str, str],
        on_hunter_event: Callable[[str], Awaitable[None]],
        on_hunter_departure: Callable[[str], Awaitable[None]],
        caught_players: set[discord.Member],
        on_all_hiders_found: Callable[[], Awaitable[None]],
        on_next_attempt: Callable[[], Awaitable[None]],
        on_new_search_window: (
            Callable[["HuntView"], Awaitable[None]] | None
        ) = None,
    ) -> None:
        super().__init__(timeout=HUNT_SECONDS)
        self.hunter = hunter
        self.hiding_spots = hiding_spots
        self.locations = locations
        self.on_hunter_event = on_hunter_event
        self.on_hunter_departure = on_hunter_departure
        self.attempts_left = HUNT_ATTEMPTS
        self.caught_players = caught_players
        self.on_all_hiders_found = on_all_hiders_found
        self.on_next_attempt = on_next_attempt
        self.on_new_search_window = on_new_search_window
        self.radar_uses_left = 1
        if armed_abilities.get(hunter.id) == "reinforced_radar":
            self.radar_uses_left += 1
            armed_abilities.pop(hunter.id, None)
        self.path_shield_active = armed_abilities.get(hunter.id) == "path_shield"
        self.radar_buttons: list[Button[View]] = []
        self.search_buttons: list[Button[View]] = []
        self.public_search_interactions: set[int] = set()
        self.public_radar_interactions: set[int] = set()
        self.is_traveling = False
        self.is_repositioning = False
        self.message: discord.Message | None = None
        self.finished = False

        for location in self.locations:
            button = Button(
                label=f"تفتيش: {location}",
                style=discord.ButtonStyle.danger,
                custom_id=f"hunt:search:{location}",
            )
            button.callback = self._make_callback(location)
            self.search_buttons.append(button)
            self.add_item(button)

        for location in self.locations:
            button = Button(
                label=f"رادار: {location}",
                style=discord.ButtonStyle.primary,
                custom_id=f"hunt:radar:{location}",
            )
            button.callback = self._make_radar_callback(location)
            self.radar_buttons.append(button)
            self.add_item(button)

    async def handle_public_search(
        self,
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        """Run the same hunt action from the public location board."""

        self.public_search_interactions.add(interaction.id)
        try:
            await self._make_callback(location)(interaction)
        finally:
            self.public_search_interactions.discard(interaction.id)

    async def handle_public_radar(
        self,
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        """Run the radar action from the public location board."""

        self.public_radar_interactions.add(interaction.id)
        try:
            await self._make_radar_callback(location)(interaction)
        finally:
            self.public_radar_interactions.discard(interaction.id)

    def _make_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user != self.hunter:
                await interaction.response.send_message(
                    "وحدها العين الكاشفة (الصائد) يمكنها التفتيش!",
                    ephemeral=True,
                )
                return

            if self.finished:
                await interaction.response.send_message(
                    "انتهت هذه الجولة بالفعل.",
                    ephemeral=True,
                )
                return

            if self.is_traveling:
                await interaction.response.send_message(
                    "أنت في الطريق بالفعل، انتظر حتى تصل إلى المكان.",
                    ephemeral=True,
                )
                return

            if self.is_repositioning:
                await interaction.response.send_message(
                    "⏳ انتظر حتى تنتهي فرصة تغيير أماكن المختبئين.",
                    ephemeral=True,
                )
                return

            self.is_traveling = True
            for item in self.children:
                if isinstance(item, Button):
                    item.disabled = True

            travel_message = (
                f"🧭 ضغطت على **{location}**.\n"
                f"ستصل بعد **{TRAVEL_SECONDS} ثوانٍ**. "
                "قد يحصل المختبئون على فرصة للهروب."
            )
            if interaction.id in self.public_search_interactions:
                await interaction.response.send_message(
                    travel_message,
                    ephemeral=True,
                )
            else:
                await interaction.response.edit_message(
                    content=travel_message,
                    view=self,
                )
            await self.on_hunter_event(
                f"🧭 الصائد {self.hunter.mention} ضغط زر **{location}**. "
                f"يتجه إلى هناك وسيصل بعد {TRAVEL_SECONDS} ثوانٍ."
            )
            await self.on_hunter_departure(location)
            await asyncio.sleep(TRAVEL_SECONDS)

            if self.finished:
                return

            path_blocked = random.random() < BLOCKED_PATH_CHANCE
            if path_blocked and self.path_shield_active:
                self.path_shield_active = False
                if armed_abilities.get(self.hunter.id) == "path_shield":
                    armed_abilities.pop(self.hunter.id, None)
                self.is_traveling = False
                self._restore_controls()
                await self.on_hunter_event(
                    f"🛡️ درع الطريق أنقذ الصائد {self.hunter.mention} من "
                    f"تعطل الطريق إلى **{location}**!"
                )
                await self._edit_private_panel(
                    f"🛡️ تجاهل درع الطريق تعطل الطريق إلى **{location}**.\n"
                    "وصلت إلى الموقع ولم تُستهلك محاولة التفتيش."
                )
                await self._open_next_attempt()
                return

            if path_blocked:
                self.is_traveling = False
                self._restore_controls()
                await self.on_hunter_event(
                    f"🚧 حدث شيء في طريق الصائد {self.hunter.mention}! "
                    f"لن يقدر الذهاب إلى **{location}**."
                )
                await self._edit_private_panel(
                    f"🚧 تعطل الطريق إلى **{location}**.\n"
                    "لن تقدر الذهاب هناك، ولم تُستهلك محاولة التفتيش.",
                )
                await self._open_next_attempt()
                return

            self.attempts_left -= 1
            found: set[discord.Member] = set()
            decoys_used: list[discord.Member] = []
            for player, player_location in self.hiding_spots.items():
                if (
                    player_location == location
                    and player not in self.caught_players
                ):
                    if armed_abilities.get(player.id) == "decoy":
                        armed_abilities.pop(player.id, None)
                        decoys_used.append(player)
                    else:
                        found.add(player)

            if found:
                self.caught_players.update(found)
                award_points(self.hunter.id, HUNTER_CATCH_POINTS * len(found))
                names = ", ".join(player.mention for player in found)
                content = (
                    f"💥 **تم العثور عليك!** الصائد قُبض على {names} في **{location}**!"
                )
                if decoys_used:
                    content += (
                        f"\n🪆 منع مجسم التمويه الإمساك بـ "
                        f"{', '.join(player.mention for player in decoys_used)}."
                    )
            elif decoys_used:
                content = (
                    f"🪆 **نجح التمويه!** استخدم {', '.join(player.mention for player in decoys_used)} "
                    f"مجسم التمويه في **{location}** ونجا من التفتيش."
                )
            else:
                content = (
                    f"❌ **مكان فارغ!** فتّش الصائد في **{location}** ولم يجد أحداً. "
                    f"المتبقي: {self.attempts_left} محاولات."
                )

            remaining = set(self.hiding_spots) - self.caught_players
            if not remaining:
                content += "\n\n🎉 **فاز الصائد!** لقد تم الإمساك بجميع المختبئين!"
            elif self.attempts_left <= 0:
                survivors = ", ".join(player.mention for player in remaining)
                content += (
                    f"\n\n🏆 **انتهت المحاولات!** فاز المختبئون الناجون: {survivors}"
                )
            else:
                content += (
                    f"\n\n🔁 تبقت للصائد **{self.attempts_left}** محاولات "
                    "ويمكنه تفتيش مكان آخر."
                )

            if found:
                caught_mentions = ", ".join(player.mention for player in found)
                await self.on_hunter_event(
                    f"💥 وصل الصائد {self.hunter.mention} إلى **{location}** "
                    f"وتم الإمساك بـ {caught_mentions}! "
                    f"المتبقي له: **{self.attempts_left}** محاولات."
                )
            elif decoys_used:
                await self.on_hunter_event(
                    f"🪆 وصل الصائد {self.hunter.mention} إلى **{location}**، "
                    "لكن مجسم التمويه منع الإمساك بالمختبئ."
                )
            else:
                await self.on_hunter_event(
                    f"🌫️ وصل الصائد {self.hunter.mention} إلى **{location}**، "
                    "لكن المكان كان فارغاً. "
                    f"المتبقي له: **{self.attempts_left}** محاولات."
                )

            self.is_traveling = False
            if not remaining or self.attempts_left <= 0:
                self.finished = True
                for item in self.children:
                    if isinstance(item, Button):
                        item.disabled = True
                self.stop()
                if not remaining:
                    await self.on_all_hiders_found()
            await self._edit_private_panel(content)
            if remaining and self.attempts_left > 0:
                await self._open_next_attempt()

        return callback

    async def _open_next_attempt(self) -> None:
        self.is_repositioning = True
        for item in self.children:
            if isinstance(item, Button):
                item.disabled = True
        try:
            await self.on_next_attempt()
            if not self.finished and self.on_new_search_window is not None:
                await self.on_new_search_window(self)
        finally:
            self.is_repositioning = False
            if not self.finished:
                self._restore_controls()
                if self.message is not None:
                    try:
                        await self.message.edit(view=self)
                    except (discord.NotFound, discord.HTTPException):
                        logger.debug(
                            "Could not restore the private hunt controls",
                            exc_info=True,
                        )

    async def _edit_private_panel(self, content: str) -> None:
        if self.message is not None:
            try:
                await self.message.edit(content=content, view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not update the private hunt panel", exc_info=True)

    def _restore_controls(self) -> None:
        for button in self.search_buttons:
            button.disabled = self.attempts_left <= 0
        for button in self.radar_buttons:
            button.disabled = self.radar_uses_left <= 0

    def _make_radar_callback(
        self, location: str
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user != self.hunter:
                await interaction.response.send_message(
                    "وحدها العين الكاشفة (الصائد) يمكنها استخدام الرادار!",
                    ephemeral=True,
                )
                return

            if self.finished:
                await interaction.response.send_message(
                    "انتهت هذه الجولة بالفعل.",
                    ephemeral=True,
                )
                return

            if self.radar_uses_left <= 0:
                await interaction.response.send_message(
                    "استخدمت كل مرات الرادار المتاحة.",
                    ephemeral=True,
                )
                return

            self.radar_uses_left -= 1
            for radar_button in self.radar_buttons:
                radar_button.disabled = self.radar_uses_left <= 0

            visible_players: list[discord.Member] = []
            cloaked_players: list[discord.Member] = []
            for player, player_location in self.hiding_spots.items():
                if player_location != location:
                    continue
                if armed_abilities.get(player.id) == "cloak":
                    armed_abilities.pop(player.id, None)
                    cloaked_players.append(player)
                else:
                    visible_players.append(player)
            found = bool(visible_players)
            if found:
                result = (
                    f"📡 **الرادار التقط حركة!** يوجد مختبئ واحد أو أكثر "
                    f"في **{location}**.\nتم استهلاك قدرة الرادار."
                )
            else:
                result = (
                    f"📡 **الرادار:** لا يوجد أحد هنا في **{location}**.\n"
                    "تم استهلاك قدرة الرادار."
                )
            if cloaked_players:
                result += (
                    f"\n🫥 عباءة الإخفاء أخفت "
                    f"{', '.join(player.mention for player in cloaked_players)} "
                    "من هذه النبضة."
                )
            if self.radar_uses_left:
                result += f"\nتبقت لك **{self.radar_uses_left}** استخدامات للرادار."

            await interaction.response.send_message(result, ephemeral=True)
            await disable_view_buttons_only(self, self.radar_buttons, self.message)
            await self.on_hunter_event(
                f"📡 استخدم الصائد {self.hunter.mention} الرادار على "
                f"**{location}**. {result}"
            )

        return callback

    async def on_timeout(self) -> None:
        if not self.finished:
            self.finished = True
            remaining = set(self.hiding_spots) - self.caught_players
            survivors = ", ".join(player.mention for player in remaining)
            content = (
                "⏰ **انتهى وقت الصيد!** "
                f"فاز المختبئون الناجون: {survivors or 'لا أحد'}"
            )
            await disable_view(self, self.message)
            if self.message is not None:
                try:
                    await self.message.edit(content=content, view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.debug("Could not publish hunt timeout", exc_info=True)


class JoinView(View):
    def __init__(
        self,
        ctx: commands.Context[commands.Bot],
        on_round_finished: Callable[[], Awaitable[None]],
        settings: GuildSettings,
    ) -> None:
        super().__init__(timeout=JOIN_SECONDS)
        self.ctx = ctx
        self.players: list[discord.Member] = []
        self.message: discord.Message | None = None
        self.on_round_finished = on_round_finished
        self.settings = settings
        self.registration_max_players = settings.max_players
        self.registration_hunter_count = settings.hunter_count
        self.round_started = False
        self.cancelled = False
        self.seconds_left = JOIN_SECONDS
        self.status_text: str | None = None
        self.capacity_notice: str | None = None
        self.countdown_task: asyncio.Task[None] | None = None

    def expand_registration_if_full(self) -> str | None:
        """Increase capacity only for this registration when it fills up."""

        if len(self.players) < self.registration_max_players:
            return None
        if self.registration_max_players >= MAX_CONFIGURED_PLAYERS:
            return None

        previous_max = self.registration_max_players
        self.registration_max_players = min(
            MAX_CONFIGURED_PLAYERS,
            previous_max + 5,
        )
        self.registration_hunter_count = min(
            MAX_CONFIGURED_HUNTERS,
            self.registration_hunter_count + 1,
            self.registration_max_players - 1,
        )
        self.capacity_notice = (
            f"📈 اكتملت السعة السابقة **{previous_max} لاعباً**، "
            f"فتمت زيادة التسجيل إلى **{self.registration_max_players}** "
            f"لاعباً ورفع عدد الصيادين إلى **{self.registration_hunter_count}**."
        )
        return self.capacity_notice

    def build_embed(self) -> discord.Embed:
        participants = (
            "\n".join(
                f"{index}. {player.mention}"
                for index, player in enumerate(self.players, start=1)
            )
            or "لا يوجد مشاركون حتى الآن."
        )
        description = self.status_text or (
            f"اضغط على زر الانضمام خلال **{self.seconds_left} ثانية**.\n"
            "بعدها سيختبئ اللاعبون في أماكن سرية، ويحاول الصائد العثور عليهم."
        )
        if self.capacity_notice and self.status_text is None:
            description += f"\n\n{self.capacity_notice}"

        embed = discord.Embed(
            title="🎮 صائد الظلال",
            description=description,
            color=discord.Color.dark_purple(),
        )
        embed.add_field(
            name=(
                f"المشاركون ({len(self.players)}/"
                f"{self.registration_max_players})"
            ),
            value=participants,
            inline=False,
        )
        embed.add_field(
            name="شرح اللعبة",
            value=(
                "تتكون اللعبة من جولتين، وتُختار خريطة القصر والمزرعة "
                "بترتيب عشوائي. يضغط كل لاعب الزر ليظهر دوره له وحده "
                f"في لوحة مخفية داخل نفس الروم. يختار المختبئون أماكنهم "
                f"لمدة **{HIDE_SECONDS} ثانية**، ثم يحصل الصائد على تلميح "
                f"و**{HUNT_ATTEMPTS} محاولتين** وقدرة رادار واحدة."
            ),
            inline=False,
        )
        embed.set_footer(
            text=(
                f"⏱️ المتبقي: {self.seconds_left} ثانية • "
                "لا تشارك مكان اختبائك مع أي لاعب آخر."
            )
        )
        return embed

    def can_stop_game(self, member: discord.Member) -> bool:
        if self.settings.start_role_id is None:
            return member.id == self.ctx.author.id
        return any(
            role.id == self.settings.start_role_id for role in member.roles
        )

    def start_countdown(self) -> None:
        self.countdown_task = asyncio.create_task(self._countdown_loop())

    async def _countdown_loop(self) -> None:
        try:
            for seconds_left in range(JOIN_SECONDS - 1, -1, -1):
                await asyncio.sleep(1)
                if self.round_started or self.cancelled:
                    return
                self.seconds_left = seconds_left
                if self.message is None:
                    continue
                try:
                    await self.message.edit(embed=self.build_embed(), view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.debug("Could not update the join countdown", exc_info=True)
                    return
            await self.finish_registration()
        except asyncio.CancelledError:
            return

    async def finish_registration(self) -> None:
        """Start the game once, whether the Discord timeout or countdown fires."""

        if self.cancelled or self.round_started:
            return

        self.round_started = True
        self.seconds_left = 0
        self.stop()
        await disable_view(self, self.message)
        self.status_text = "⏰ انتهى وقت التسجيل، بدأت اللعبة."
        if self.message is not None:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not update the expired join message", exc_info=True)

        if len(self.players) < MIN_PLAYERS:
            await self.ctx.send("❌ تم إلغاء اللعبة، يجب توفر لاعبين اثنين على الأقل.")
            await self.on_round_finished()
            return

        await run_game(
            self.ctx,
            self.players,
            self.registration_hunter_count,
            self.settings.auto_assign_random_spot,
            self.on_round_finished,
        )

    @discord.ui.button(
        label="انضمام للعبة 👥",
        style=discord.ButtonStyle.success,
        custom_id="join:shadow-hunter",
    )
    async def join(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذه اللعبة متاحة داخل السيرفر فقط.",
                ephemeral=True,
            )
            return

        if self.round_started or self.cancelled:
            await interaction.response.send_message(
                "انتهى وقت التسجيل ولا يمكن الانضمام الآن.",
                ephemeral=True,
            )
            return

        if len(self.players) >= self.registration_max_players:
            await interaction.response.send_message(
                "اكتمل عدد اللاعبين المسموح به!",
                ephemeral=True,
            )
            return

        if interaction.user in self.players:
            await interaction.response.send_message(
                "أنت مضاف بالفعل!",
                ephemeral=True,
            )
            return

        self.players.append(interaction.user)
        capacity_notice = self.expand_registration_if_full()
        response = (
            f"تم انضمامك بنجاح! "
            f"({len(self.players)}/{self.registration_max_players})"
        )
        if capacity_notice:
            response += f"\n{capacity_notice}"
        await interaction.response.send_message(
            response,
            ephemeral=True,
        )
        if self.message is not None:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not update the participant embed", exc_info=True)

    @discord.ui.button(
        label="خروج من اللعبة 🚪",
        style=discord.ButtonStyle.secondary,
        custom_id="join:leave",
    )
    async def leave_game(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذا الخيار متاح داخل السيرفر فقط.",
                ephemeral=True,
            )
            return

        if self.round_started or self.cancelled:
            await interaction.response.send_message(
                "انتهى وقت التسجيل ولا يمكن الخروج الآن.",
                ephemeral=True,
            )
            return

        player = next(
            (
                participant
                for participant in self.players
                if participant.id == interaction.user.id
            ),
            None,
        )
        if player is None:
            await interaction.response.send_message(
                "أنت لست مشاركاً في هذه اللعبة.",
                ephemeral=True,
            )
            return

        self.players.remove(player)
        await interaction.response.send_message(
            "🚪 خرجت من اللعبة بنجاح. يمكنك الانضمام مرة أخرى قبل انتهاء التسجيل.",
            ephemeral=True,
        )
        if self.message is not None:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except (discord.NotFound, discord.HTTPException):
                logger.debug("Could not update the participant list after leaving", exc_info=True)

    @discord.ui.button(
        label="إيقاف اللعبة ⛔",
        style=discord.ButtonStyle.danger,
        custom_id="join:stop",
    )
    async def stop_game(
        self,
        interaction: discord.Interaction,
        button: Button[View],
    ) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "هذا الخيار متاح داخل السيرفر فقط.",
                ephemeral=True,
            )
            return

        if not self.can_stop_game(interaction.user):
            if self.settings.start_role_id is None:
                message = "فقط العضو الذي بدأ اللعبة يستطيع إيقافها."
            else:
                message = "فقط من يملك رتبة بدء اللعبة يستطيع إيقافها."
            await interaction.response.send_message(message, ephemeral=True)
            return

        if self.round_started or self.cancelled:
            await interaction.response.send_message(
                "انتهى تسجيل هذه اللعبة بالفعل.",
                ephemeral=True,
            )
            return

        self.cancelled = True
        self.round_started = True
        self.status_text = "⛔ تم إيقاف اللعبة بواسطة عضو مخوّل."
        self.stop()
        if self.countdown_task is not None and not self.countdown_task.done():
            self.countdown_task.cancel()
        for item in self.children:
            if isinstance(item, Button):
                item.disabled = True

        try:
            await interaction.response.edit_message(
                embed=self.build_embed(),
                view=self,
            )
        finally:
            await self.on_round_finished()

    async def on_timeout(self) -> None:
        await self.finish_registration()


async def run_round(
    ctx: commands.Context[commands.Bot],
    players: list[discord.Member],
    hunter_count: int,
    auto_assign_random_spot: bool,
    round_number: int,
    map_name: str,
    locations: dict[str, str],
) -> None:
    """Run one hide, clue, and hunt phase on a selected map."""

    actual_hunter_count = min(hunter_count, len(players) - 1)
    hunters = random.sample(players, k=actual_hunter_count)
    hiders = [player for player in players if player not in hunters]
    hide_views: dict[discord.Member, HideView] = {}
    hiding_spots: dict[discord.Member, str] = {}
    player_interactions: dict[int, discord.Interaction] = {}
    escape_used: set[int] = set()

    async def store_hide_view(
        interaction: discord.Interaction,
        player: discord.Member,
        view: View,
    ) -> None:
        player_interactions[player.id] = interaction
        if isinstance(view, HideView):
            hide_views[player] = view
            if player in hiding_spots:
                view.hiding_spot = hiding_spots[player]
                view._update_controls()

    def record_hiding_spot(player: discord.Member, location: str) -> int:
        hiding_spots[player] = location
        return sum(
            player_location == location
            for player_location in hiding_spots.values()
        ) - 1

    def remember_hider_interaction(interaction: discord.Interaction) -> None:
        player_interactions[interaction.user.id] = interaction

    async def select_public_hider_location(
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        player = interaction.user
        if not isinstance(player, discord.Member) or player not in hiders:
            await interaction.response.send_message(
                "هذا اللوح مخصص للمختبئين في هذه الجولة.",
                ephemeral=True,
            )
            return

        remember_hider_interaction(interaction)
        if player in hiding_spots:
            await interaction.response.send_message(
                f"اخترت **{hiding_spots[player]}** بالفعل. "
                "سيظهر اختيارك لك وحدك.",
                ephemeral=True,
            )
            return

        companions = record_hiding_spot(player, location)
        private_view = hide_views.get(player)
        if private_view is not None:
            private_view.hiding_spot = location
            private_view._update_controls()
            if private_view.message is not None:
                try:
                    await private_view.message.edit(view=private_view)
                except (discord.NotFound, discord.HTTPException):
                    logger.debug("Could not sync the private hiding panel", exc_info=True)

        await interaction.response.send_message(
            f"✅ تم تسجيل اختبائك في **{location}**.\n"
            f"يوجد معك **{companions}** مختبئين آخرين.\n"
            "لن يظهر اختيارك لبقية اللاعبين.",
            ephemeral=True,
        )

    hide_access = PrivateAccessView(
        allowed_players=players,
        build_private_view=lambda player: (
            discord.Embed(
                title=(
                    "👹 دورك: الصائد"
                    if player in hunters
                    else "🤫 دورك: مختبئ"
                ),
                description=(
                    "انتظر حتى تنتهي مرحلة الاختباء، ثم ستظهر لك لوحة "
                    "الصيد."
                    if player in hunters
                    else (
                        f"لديك **{HIDE_SECONDS} ثانية**. اختر مكاناً واحداً "
                        "فقط.\nهذه اللوحة مخفية داخل الروم ولا يراها إلا أنت."
                    )
                ),
                color=(
                    discord.Color.red()
                    if player in hunters
                    else discord.Color.green()
                ),
            ),
            (
                View(timeout=HIDE_SECONDS)
                if player in hunters
                else HideView(
                    player,
                    record_hiding_spot,
                    locations,
                    remember_hider_interaction,
                )
            ),
        ),
        on_revealed=store_hide_view,
        timeout=HIDE_SECONDS,
        locations=tuple(locations),
        on_public_location=select_public_hider_location,
        location_phase=f"hide:{round_number}",
    )
    hide_access.message = await ctx.send(
        embed=discord.Embed(
            title=f"🌑 الجولة {round_number}: خريطة {map_name}",
            description=(
                "تم اختيار الأدوار سراً.\n"
                "الأماكن والأزرار ظاهرة للجميع، لكن عند اختيارك سيظهر "
                "تأكيد المكان لك وحدك.\n"
                f"أمام المختبئين **{HIDE_SECONDS} ثانية**."
            ),
            color=discord.Color.dark_purple(),
        ).add_field(
            name="المشاركون",
            value="\n".join(player.mention for player in players),
            inline=False,
        ).add_field(
            name="👹 الصائدون في هذه الجولة",
            value=", ".join(player.mention for player in hunters),
            inline=False,
        ).add_field(
            name="📍 الأماكن المتاحة",
            value="\n".join(f"• {location}" for location in locations),
            inline=False,
        ),
        view=hide_access,
    )

    await asyncio.sleep(HIDE_SECONDS)
    await disable_view(hide_access, hide_access.message)
    hide_access.stop()
    for view in hide_views.values():
        await disable_view(view, view.message)
        view.stop()
    hiding_spots.update(
        {
            player: view.hiding_spot
            for player, view in hide_views.items()
            if view.hiding_spot is not None
        }
    )

    randomly_assigned_players: list[discord.Member] = []
    available_locations = tuple(locations)

    unassigned_players = [
        player for player in hiders if player not in hiding_spots
    ]
    if auto_assign_random_spot:
        for player in unassigned_players:
            hiding_spots[player] = random.choice(available_locations)
            randomly_assigned_players.append(player)

    if randomly_assigned_players:
        await ctx.send(
            "⏰ انتهى وقت الاختباء. تم اختيار أماكن عشوائية للمختبئين الذين "
            "لم يضغطوا على أي مكان: "
            + ", ".join(player.mention for player in randomly_assigned_players)
            + "."
        )
    elif unassigned_players:
        await ctx.send(
            "🚪 خرج من الجولة كل مختبئ لم يختَر مكاناً خلال الوقت المحدد، "
            "ولن يشارك في مرحلة الصيد هذه الجولة: "
            + ", ".join(player.mention for player in unassigned_players)
            + "."
        )

    if not hiding_spots:
        await ctx.send(
            "⏭️ لا يوجد مختبئ اختار مكاناً في هذه الجولة، لذلك تم تجاوز "
            "مرحلة الصيد."
        )
        return

    used_locations = list(set(hiding_spots.values()))
    clue_location = random.choice(used_locations)
    clue = locations[clue_location]
    hunt_views: list[HuntView] = []
    hunt_views_by_player: dict[int, HuntView] = {}
    hunter_interactions: dict[int, discord.Interaction] = {}
    hunt_opened = asyncio.Event()
    caught_players: set[discord.Member] = set()
    relocation_lock = asyncio.Lock()
    relocation_selected: set[int] = set()

    async def stop_hunt_views() -> None:
        for view in hunt_views:
            if not view.finished:
                view.finished = True
                view.stop()

    def move_hider(player: discord.Member, location: str) -> str:
        if player.id in escape_used:
            return "unavailable"
        escape_used.add(player.id)
        if random.random() >= ESCAPE_SUCCESS_CHANCE:
            return "failed"
        hiding_spots[player] = location
        return "success"

    async def select_relocation(
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        player = interaction.user
        remaining = set(hiding_spots) - caught_players
        if not isinstance(player, discord.Member) or player not in remaining:
            await interaction.response.send_message(
                "هذا اللوح مخصص للمختبئين الناجين فقط.",
                ephemeral=True,
            )
            return

        if player.id in relocation_selected:
            await interaction.response.send_message(
                "غيّرت مكانك في هذه الفرصة بالفعل.",
                ephemeral=True,
            )
            return

        relocation_selected.add(player.id)
        hiding_spots[player] = location
        player_interactions[player.id] = interaction
        await interaction.response.send_message(
            f"🔄 غيّرت مكانك إلى **{location}**.\n"
            "اختيارك مخفي عن بقية اللاعبين.",
            ephemeral=True,
        )

    async def open_relocation_phase() -> None:
        remaining = set(hiding_spots) - caught_players
        if not remaining:
            return

        async with relocation_lock:
            remaining = set(hiding_spots) - caught_players
            if not remaining:
                return
            relocation_selected.clear()
            relocation_view = PublicLocationView(
                allowed_players=list(remaining),
                locations=tuple(locations),
                on_select=select_relocation,
                timeout=RELOCATE_SECONDS,
                custom_id_prefix=f"relocate:{round_number}",
            )
            relocation_view.message = await ctx.send(
                embed=discord.Embed(
                    title="🔄 فرصة تغيير المكان",
                    description=(
                        f"أمام المختبئين الناجين **{RELOCATE_SECONDS} ثوانٍ** "
                        "لتغيير مكانهم قبل محاولة الصائد التالية.\n"
                        "الأماكن ظاهرة للجميع، لكن كل تغيير يظهر لصاحبه فقط."
                    ),
                    color=discord.Color.green(),
                ).add_field(
                    name="📍 الأماكن المتاحة",
                    value="\n".join(f"• {location}" for location in locations),
                    inline=False,
                ),
                view=relocation_view,
            )
            await asyncio.sleep(RELOCATE_SECONDS)
            await disable_view(relocation_view, relocation_view.message)
            relocation_view.stop()
            await ctx.send(
                "⏱️ انتهت فرصة تغيير المكان. ستصل للصائد الآن نافذة تفتيش جديدة."
            )

    async def notify_hiders_of_departure(location: str) -> None:
        for player, player_location in list(hiding_spots.items()):
            if player_location != location:
                continue

            interaction = player_interactions.get(player.id)
            if interaction is None:
                continue

            if player.id in escape_used:
                try:
                    await interaction.followup.send(
                        f"⚠️ الصائد متجه إلى **{location}**، "
                        "لكن قدرة تغيير المكان استُخدمت من قبل.",
                        ephemeral=True,
                    )
                except discord.HTTPException:
                    logger.debug("Could not alert a hider", exc_info=True)
                continue

            escape_view = EscapeView(
                player,
                location,
                locations,
                move_hider,
            )
            try:
                escape_view.message = await interaction.followup.send(
                    content=(
                        f"🚨 الصائد متجه إلى **{location}**!\n"
                        f"لديك **{TRAVEL_SECONDS} ثوانٍ**: ابقَ مكانك أو "
                        "استخدم تغيير المكان مرة واحدة."
                    ),
                    view=escape_view,
                    ephemeral=True,
                    wait=True,
                )
            except discord.HTTPException:
                logger.debug("Could not send the escape warning", exc_info=True)

    async def publish_hunter_event(message: str) -> None:
        await ctx.send(message)

    async def send_new_hunt_window(view: HuntView) -> None:
        """Replace the old private panel with a search-only panel."""

        interaction = hunter_interactions.get(view.hunter.id)
        if interaction is None or view.finished:
            return

        await disable_view(view, view.message)
        view._restore_controls()
        try:
            view.message = await interaction.followup.send(
                content=(
                    "🔁 **نافذة تفتيش جديدة**\n"
                    f"التلميح: *\"{clue}\"*\n"
                    f"المحاولات المتبقية: **{view.attempts_left}**.\n"
                    "اختر المكان الذي تريد تفتيشه. يمكنك استخدام الرادار "
                    "من أزراره إذا بقيت لك نبضة."
                ),
                view=view,
                ephemeral=True,
                wait=True,
            )
        except discord.HTTPException:
            logger.debug("Could not send the next private hunt window", exc_info=True)

    async def store_hunt_view(
        interaction: discord.Interaction,
        _player: discord.Member,
        view: View,
    ) -> None:
        if isinstance(view, HuntView):
            hunter_interactions[view.hunter.id] = interaction
            previous_view = hunt_views_by_player.get(view.hunter.id)
            if previous_view is not None and previous_view is not view:
                view.attempts_left = previous_view.attempts_left
                view.radar_uses_left = previous_view.radar_uses_left
                view.path_shield_active = previous_view.path_shield_active
                previous_view.stop()
                hunt_views[:] = [
                    existing for existing in hunt_views if existing is not previous_view
                ]
            hunt_views.append(view)
            hunt_views_by_player[view.hunter.id] = view
            if len(hunt_views) == len(hunters):
                hunt_opened.set()
                await hunt_access.disable_reveal_button()
                await ctx.send(
                    "🔎 دخل الصيادون مرحلة الصيد. "
                    "أزرار الأماكن ظاهرة للجميع، لكن الصيادين فقط يستطيعون استخدامها."
                )

    async def select_public_hunter_location(
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        hunt_view = hunt_views_by_player.get(interaction.user.id)
        if hunt_view is None:
            await interaction.response.send_message(
                "اضغط أولاً على **فتح لوحة الدور والقدرات** لفتح لوحة الصائد.",
                ephemeral=True,
            )
            return
        await hunt_view.handle_public_search(interaction, location)

    async def select_public_hunter_radar(
        interaction: discord.Interaction,
        location: str,
    ) -> None:
        hunt_view = hunt_views_by_player.get(interaction.user.id)
        if hunt_view is None:
            await interaction.response.send_message(
                "اضغط أولاً على **فتح لوحة الدور والقدرات** لفتح لوحة الصائد.",
                ephemeral=True,
            )
            return
        await hunt_view.handle_public_radar(interaction, location)

    hunt_access = PrivateAccessView(
        allowed_players=hunters,
        build_private_view=lambda player: (
            discord.Embed(
                title=f"👹 أنت الصائد | {map_name}",
                description=(
                    f"🕯️ **التلميح:** *\"{clue}\"*\n\n"
                    f"لديك **{HUNT_ATTEMPTS} محاولتين** للتفتيش، "
                    "وقدرة رادار واحدة.\n"
                    "أزرار التفتيش والرادار ظاهرة للجميع، لكن استخدامها للصائد فقط.\n"
                    "إذا أغلقت هذه الرسالة، اضغط زر فتح اللوحة مرة أخرى."
                ),
                color=discord.Color.red(),
            ),
            HuntView(
                player,
                hiding_spots,
                locations,
                publish_hunter_event,
                notify_hiders_of_departure,
                caught_players,
                stop_hunt_views,
                open_relocation_phase,
                send_new_hunt_window,
            ),
        ),
        on_revealed=store_hunt_view,
        timeout=HUNT_SECONDS,
        locations=tuple(locations),
        on_public_location=select_public_hunter_location,
        on_public_radar=select_public_hunter_radar,
        location_phase=f"hunt:{round_number}",
    )
    hunt_access.message = await ctx.send(
        embed=(
            discord.Embed(
                title="🔎 بدأت مرحلة الصيد",
                description=(
                    "اضغط الزر لإظهار التلميح الخاص بك. "
                    "الأماكن وأزرار التفتيش ظاهرة للجميع، لكن الصائد فقط "
                    "يستطيع تنفيذ المحاولة.\n"
                    f"الخريطة الحالية: **{map_name}**.\n"
                    f"يحتاج الصائد **{TRAVEL_SECONDS} ثوانٍ** للوصول إلى أي مكان."
                ),
                color=discord.Color.red(),
            )
            .add_field(
                name="📍 الأماكن المتاحة للتفتيش",
                value="\n".join(f"• {location}" for location in locations),
                inline=False,
            )
        ),
        view=hunt_access,
    )
    try:
        await asyncio.wait_for(hunt_opened.wait(), timeout=HUNT_SECONDS)
    except asyncio.TimeoutError:
        pass

    if not hunt_views:
        hunt_access.stop()
        await disable_view(hunt_access, hunt_access.message)
        await ctx.send("⏰ انتهى وقت الصائد قبل إظهار لوحة الصيد.")
        return

    await asyncio.gather(*(view.wait() for view in hunt_views))
    hunt_access.stop()
    await disable_view(hunt_access, hunt_access.message)

    remaining = set(hiding_spots) - caught_players
    for survivor in remaining:
        award_points(survivor.id, HIDER_SURVIVAL_POINTS)

    result_embed = discord.Embed(
        title=f"🏁 انتهت الجولة {round_number} | {map_name}",
        color=discord.Color.gold() if remaining else discord.Color.red(),
    )
    if remaining:
        winners = ", ".join(player.mention for player in remaining)
        result_embed.description = f"🏆 **الفائزون: المختبئون الناجون**\n{winners}"
        result_embed.add_field(
            name="💰 مكافأة الفوز",
            value=(
                f"حصل كل مختبئ ناجٍ على **{HIDER_SURVIVAL_POINTS} نقطة**.\n"
                f"الإجمالي الممنوح: **{len(remaining) * HIDER_SURVIVAL_POINTS} نقطة**."
            ),
            inline=False,
        )
    else:
        hunter_mentions = ", ".join(player.mention for player in hunters)
        result_embed.description = (
            f"🎉 **الفائزون: الصائدون**\n{hunter_mentions}\n"
            "تم العثور على جميع المختبئين."
        )
        result_embed.add_field(
            name="💰 مكافآت الإمساك",
            value=(
                f"يحصل الصائد على **{HUNTER_CATCH_POINTS} نقطة** عن كل مختبئ "
                "يمسكه. تم احتساب النقاط أثناء الجولة."
            ),
            inline=False,
        )
    result_embed.add_field(
        name="📊 نتيجة الجولة",
        value=(
            f"المختبئون الذين تم الإمساك بهم: **{len(caught_players)}**\n"
            f"المختبئون الناجون: **{len(remaining)}**"
        ),
        inline=False,
    )
    await ctx.send(embed=result_embed)


async def run_game(
    ctx: commands.Context[commands.Bot],
    players: list[discord.Member],
    hunter_count: int,
    auto_assign_random_spot: bool,
    on_game_finished: Callable[[], Awaitable[None]],
) -> None:
    """Run two rounds using the two maps in a random order."""

    try:
        selected_maps = random.sample(list(MAPS.items()), k=2)
        for round_number, (map_name, locations) in enumerate(selected_maps, start=1):
            await run_round(
                ctx,
                players,
                hunter_count,
                auto_assign_random_spot,
                round_number,
                map_name,
                locations,
            )
            if round_number < len(selected_maps):
                await ctx.send(
                    embed=discord.Embed(
                        title="🔁 الجولة الثانية قادمة",
                        description=(
                            "تم الانتهاء من الجولة الأولى. "
                            "سيتم اختيار الخريطة الثانية عشوائياً الآن."
                        ),
                        color=discord.Color.blurple(),
                    )
                )
    finally:
        await on_game_finished()


@bot.event
async def on_ready() -> None:
    if bot.user is not None:
        logger.info("Logged in as %s (%s)", bot.user, bot.user.id)


@bot.event
async def on_command_error(
    ctx: commands.Context[commands.Bot],
    error: commands.CommandError,
) -> None:
    if isinstance(error, commands.CommandNotFound):
        await ctx.send(
            "❌ الأمر غير معروف. استخدم `!منيو` أو `!قائمة` لفتح القائمة، "
            "أو `!صائد` لبدء اللعبة."
        )
        return
    logger.error("Command error in %s", ctx.command, exc_info=error)


def settings_text(guild: discord.Guild, settings: GuildSettings) -> str:
    role = guild.get_role(settings.start_role_id) if settings.start_role_id else None
    role_text = role.mention if role else "أي عضو"
    return (
        f"• عام — المسموح له ببدء جميع الألعاب: **{role_text}**\n"
        f"• صائد الظلال — الحد الأقصى للاعبين: **{settings.max_players}**\n"
        f"• صائد الظلال — عدد الصيادين في كل جولة: **{settings.hunter_count}**\n"
        "• صائد الظلال — تعيين مكان عشوائي لمن لم يختر: **"
        f"{'مفعّل' if settings.auto_assign_random_spot else 'معطّل'}**\n"
        "• صائد الظلال — المتجر والنقاط: **"
        f"{'مفعّل' if settings.store_points_enabled else 'محظور'}**"
    )


class MenuContext:
    """Small context adapter for menu responses sent as ephemeral followups."""

    def __init__(self, interaction: discord.Interaction) -> None:
        self.author = interaction.user
        self.guild = interaction.guild
        self.channel = interaction.channel
        self._interaction = interaction

    async def send(self, *args: object, **kwargs: object) -> discord.Message:
        kwargs["ephemeral"] = True
        kwargs["wait"] = True
        return await self._interaction.followup.send(*args, **kwargs)


class MenuGameContext(MenuContext):
    """Context adapter that posts the actual game panel publicly in-channel."""

    async def send(self, *args: object, **kwargs: object) -> discord.Message:
        if self.channel is None:
            raise RuntimeError("The game menu must be used inside a channel")
        return await self.channel.send(*args, **kwargs)


class ToolsMenuView(View):
    """Player tools section containing points, shop, and abilities."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=300)
        self.player = player
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label="نقاطي",
                value="points",
                description="عرض رصيد النقاط والأدوات",
                emoji="💰",
            ),
            discord.SelectOption(
                label="المتجر",
                value="shop",
                description="شراء أدوات بالنقاط",
                emoji="🛍️",
            ),
            discord.SelectOption(
                label="قدراتي",
                value="abilities",
                description="تفعيل قدرة واحدة من الأدوات المملوكة",
                emoji="✨",
            ),
            discord.SelectOption(
                label="شرح القدرات",
                value="abilities_help",
                description="معرفة طريقة عمل الأدوات والقدرات",
                emoji="📖",
            ),
        ]
        select = Select(
            placeholder="اختر من قسم القدرات والمتجر والنقاط",
            options=options,
            custom_id="menu:tools",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه القائمة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر خياراً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        action = select.values[0]
        if (
            action in {"points", "shop"}
            and interaction.guild_id is not None
            and not get_guild_settings(interaction.guild_id).store_points_enabled
        ):
            await interaction.response.send_message(
                "🚫 المتجر والنقاط محظورة حالياً من إدارة السيرفر.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        context = MenuContext(interaction)
        if action == "points":
            await my_points(context)
        elif action == "shop":
            await shop(context)
        elif action == "abilities":
            await my_abilities(context)
        else:
            await abilities_help(context)

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class ShadowHunterMenuView(View):
    """The user-facing section for all Shadow Hunter features."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=300)
        self.player = player
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label="بدء لعبة صائد الظلال",
                value="start",
                description="فتح تسجيل لعبة جديدة",
                emoji="🎮",
            ),
            discord.SelectOption(
                label="المتجر والنقاط والقدرات",
                value="tools",
                description="شراء الأدوات وعرض النقاط وتفعيل القدرات",
                emoji="🛍️",
            ),
            discord.SelectOption(
                label="شرح اللعبة والخرائط",
                value="game_info",
                description="قواعد صائد الظلال والأماكن وحالة اللعبة",
                emoji="📚",
            ),
        ]
        select = Select(
            placeholder="اختر من قسم لعبة صائد الظلال",
            options=options,
            custom_id="menu:shadow-hunter",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه القائمة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر خياراً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        action = select.values[0]
        if action == "tools":
            tools_view = ToolsMenuView(self.player)
            await interaction.response.send_message(
                embed=discord.Embed(
                    title="🛍️ صائد الظلال — المتجر والقدرات",
                    description=(
                        "اختر المتجر أو النقاط أو قدراتك من القائمة. "
                        "هذه الخيارات تخص لعبة صائد الظلال."
                    ),
                    color=discord.Color.purple(),
                ),
                view=tools_view,
                ephemeral=True,
            )
            tools_view.message = await interaction.original_response()
            return

        if action == "game_info":
            info_view = GameInfoMenuView(self.player)
            await interaction.response.send_message(
                embed=discord.Embed(
                    title="📚 صائد الظلال — الشرح والخرائط",
                    description=(
                        "اختر شرح اللعبة أو الخرائط والأماكن أو حالة لعبة "
                        "صائد الظلال."
                    ),
                    color=discord.Color.blurple(),
                ),
                view=info_view,
                ephemeral=True,
            )
            info_view.message = await interaction.original_response()
            return

        await interaction.response.defer(ephemeral=True)
        await start_game(MenuGameContext(interaction))
        await interaction.followup.send(
            "✅ تم فتح تسجيل لعبة صائد الظلال في القناة.",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class GameInfoMenuView(View):
    """Game explanation section containing guide, maps, and status."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=300)
        self.player = player
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label="شرح اللعبة",
                value="guide",
                description="طريقة اللعب وقواعد الفوز",
                emoji="📖",
            ),
            discord.SelectOption(
                label="الخرائط والأماكن",
                value="maps",
                description="عرض الخرائط والتلميحات",
                emoji="🗺️",
            ),
            discord.SelectOption(
                label="حالة اللعبة",
                value="status",
                description="عرض حالة السيرفر واللعبة",
                emoji="📊",
            ),
        ]
        select = Select(
            placeholder="اختر من قسم شرح اللعبة",
            options=options,
            custom_id="menu:game-info",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه القائمة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر خياراً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        context = MenuContext(interaction)
        action = select.values[0]
        if action == "guide":
            await game_help(context)
        elif action == "maps":
            await maps_help(context)
        else:
            await game_status(context)

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


class MainMenuView(View):
    """Main menu with the requested game-first ordering."""

    def __init__(self, player: discord.Member) -> None:
        super().__init__(timeout=300)
        self.player = player
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(
                label="لعبة صائد الظلال",
                value="shadow_hunter",
                description="بدء اللعبة، المتجر، القدرات، والشرح",
                emoji="🌑",
            ),
            discord.SelectOption(
                label="MM2 — قريباً",
                value="mm2_soon",
                description="لعبة القاتل والشريف قيد التجهيز",
                emoji="🔫",
            ),
            discord.SelectOption(
                label="إعدادات السيرفر والألعاب",
                value="server_games",
                description="إعدادات صائد الظلال الخاصة بالسيرفر",
                emoji="⚙️",
            ),
        ]
        select = Select(
            placeholder="اختر لعبة أو إعدادات السيرفر والألعاب",
            options=options,
            custom_id="menu:main",
        )
        select.callback = self._handle_selection
        self.add_item(select)

    async def _handle_selection(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "هذه القائمة ليست مخصصة لك.",
                ephemeral=True,
            )
            return

        select = self.children[0]
        if not isinstance(select, Select) or not select.values:
            await interaction.response.send_message(
                "اختر قسماً من القائمة أولاً.",
                ephemeral=True,
            )
            return

        action = select.values[0]
        if action == "shadow_hunter":
            shadow_view = ShadowHunterMenuView(self.player)
            await interaction.response.send_message(
                embed=discord.Embed(
                    title="🌑 لعبة صائد الظلال",
                    description=(
                        "اختر ما تريد من لعبة صائد الظلال: بدء لعبة، "
                        "المتجر والقدرات، أو شرح اللعبة والخرائط."
                    ),
                    color=discord.Color.dark_purple(),
                ),
                view=shadow_view,
                ephemeral=True,
            )
            shadow_view.message = await interaction.original_response()
            return

        if action == "mm2_soon":
            await interaction.response.send_message(
                "🔫 لعبة MM2 ستتوفر قريباً. يمكنك تشغيلها حالياً بالأمر `!mm2`.",
                ephemeral=True,
            )
            return

        if action == "server_games":
            if not self.player.guild_permissions.manage_guild:
                await interaction.response.send_message(
                    "❌ إعدادات السيرفر والألعاب متاحة فقط لمن يملك صلاحية "
                    "**إدارة السيرفر**.",
                    ephemeral=True,
                )
                return
            settings_view = SettingsView(self.player)
            await interaction.response.send_message(
                embed=discord.Embed(
                    title="⚙️ إعدادات السيرفر والألعاب",
                    description=(
                        "اختر إعداداً من القائمة. الإعدادات الحالية تخص لعبة "
                        "صائد الظلال، ولا يمكن تغييرها أثناء وجود لعبة جارية."
                    ),
                    color=discord.Color.orange(),
                ).add_field(
                    name="الإعدادات الحالية",
                    value=settings_text(
                        interaction.guild,
                        get_guild_settings(interaction.guild.id),
                    ),
                    inline=False,
                ),
                view=settings_view,
                ephemeral=True,
            )
            settings_view.message = await interaction.original_response()
            return

        await interaction.response.send_message(
            "اختر قسماً من القائمة الرئيسية.",
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        await disable_view(self, self.message)


def build_main_menu_embed() -> discord.Embed:
    return discord.Embed(
        title="🎮 قائمة الألعاب",
        description=(
            "اختر اللعبة أو إعدادات السيرفر والألعاب من القائمة.\n"
            "الترتيب: صائد الظلال، ثم MM2 قريباً، ثم الإعدادات."
        ),
        color=discord.Color.dark_purple(),
    )


@bot.command(name="منيو", aliases=["قائمة"])
@commands.guild_only()
async def main_menu(ctx: commands.Context[commands.Bot]) -> None:
    """Open the only user-facing command menu."""

    if not isinstance(ctx.author, discord.Member):
        return
    view = MainMenuView(ctx.author)
    view.message = await ctx.send(
        embed=build_main_menu_embed(),
        view=view,
    )


async def game_help(ctx: commands.Context[commands.Bot]) -> None:
    """Show the full game guide."""

    embed = discord.Embed(
        title="📖 شرح لعبة صائد الظلال",
        description=(
            "لعبة اختباء ومطاردة سرية داخل نفس الروم. تتكون اللعبة من جولتين، "
            "ويتم لعب خريطة القصر والمزرعة بترتيب عشوائي."
        ),
        color=discord.Color.dark_purple(),
    )
    embed.add_field(
        name="🎮 طريقة اللعب",
        value=(
            f"1. اختر **بدء لعبة** من القائمة الرئيسية ({JOIN_SECONDS} ثانية).\n"
            "2. يضغط كل لاعب زر إظهار دوره، وتبقى الأدوار مخفية.\n"
            f"3. تظهر الأماكن للجميع، ويختار كل مختبئ مكاناً خلال {HIDE_SECONDS} ثانية؛ "
            "تأكيد الاختيار يظهر له وحده.\n"
            f"4. يحصل كل صياد على تلميح، {HUNT_ATTEMPTS} محاولتين، ورادار واحد، "
            "وتبقى أزرار الأماكن ظاهرة للجميع.\n"
            f"5. عند التفتيش، يحتاج الصائد {TRAVEL_SECONDS} ثوانٍ للوصول.\n"
            f"6. بعد كل نتيجة، يحصل المختبئون الناجون على {RELOCATE_SECONDS} ثوانٍ "
            "لتغيير أماكنهم قبل المحاولة التالية.\n"
            "7. إذا عُطّل التعيين العشوائي، يخرج من لم يختر مكاناً من الجولة."
        ),
        inline=False,
    )
    embed.add_field(
        name="🏆 الفوز",
        value=(
            "يفوز الصيادون إذا أمسكوا بكل المختبئين. ويفوز المختبئون إذا "
            "بقي واحد منهم على الأقل دون العثور عليه."
        ),
        inline=False,
    )
    embed.add_field(
        name="📚 أوامر المعلومات",
        value=(
            "استخدم `!منيو` لفتح كل الأقسام والأوامر.\n"
            "توجد أقسام منفصلة للإدارة، والقدرات والمتجر والنقاط، وشرح اللعبة."
        ),
        inline=False,
    )
    embed.set_footer(text="استخدم !منيو لفتح القائمة الرئيسية.")
    await ctx.send(embed=embed)


async def maps_help(ctx: commands.Context[commands.Bot]) -> None:
    """Show all maps, locations, and clues."""

    embed = discord.Embed(
        title="🗺️ خرائط صائد الظلال",
        description="يتم لعب الخريطتين في جولتين بترتيب عشوائي.",
        color=discord.Color.blurple(),
    )
    for map_name, locations in MAPS.items():
        location_text = "\n".join(
            f"**{location}** — {clue}" for location, clue in locations.items()
        )
        embed.add_field(
            name=f"{map_name} ({len(locations)} أماكن)",
            value=location_text,
            inline=False,
        )
    await ctx.send(embed=embed)


async def abilities_help(ctx: commands.Context[commands.Bot]) -> None:
    """Show the abilities and special rules."""

    embed = discord.Embed(
        title="✨ قدرات وقواعد خاصة",
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="📡 رادار الصائد",
        value=(
            "يستخدمه الصائد مرة واحدة في الجولة على مكان يختاره. يخبره "
            "إذا كانت توجد حركة في المكان، وتظهر عملية استخدامه للجميع."
        ),
        inline=False,
    )
    embed.add_field(
        name="🌀 نقل المختبئ",
        value=(
            "يستخدمه المختبئ مرة واحدة أثناء مرحلة الاختباء لتغيير مكانه. "
            "لا يستهلك محاولة الصائد."
        ),
        inline=False,
    )
    embed.add_field(
        name="🛟 هروب أثناء المطاردة",
        value=(
            f"عندما يتجه الصائد إلى مكانك، يصلك تحذير مخفي لمدة {TRAVEL_SECONDS} "
            f"ثوانٍ. تستطيع محاولة تغيير مكانك مرة واحدة، ونسبة نجاحها "
            f"**{ESCAPE_SUCCESS_CHANCE:.0%}** قبل وصوله."
        ),
        inline=False,
    )
    embed.add_field(
        name="🚧 تعطل الطريق",
        value=(
            f"هناك احتمال **{BLOCKED_PATH_CHANCE:.0%}** لتعطل الطريق. إذا حدث "
            "ذلك فلن يصل الصائد إلى المكان ولن تُستهلك محاولته."
        ),
        inline=False,
    )
    embed.add_field(
        name="🛍️ أدوات المتجر",
        value=(
            "للمختبئ: مجسم التمويه **2250** نقطة، وعباءة الإخفاء **2400** نقطة.\n"
            "للصائد: رادار معزز **2300** نقطة، ودرع الطريق **2350** نقطة.\n"
            "افتح قسم القدرات والمتجر والنقاط من خلال `!منيو`."
        ),
        inline=False,
    )
    await ctx.send(embed=embed)


async def my_points(ctx: commands.Context[commands.Bot]) -> None:
    """Show the invoking player's persistent points and inventory."""

    if not isinstance(ctx.author, discord.Member):
        return
    if (
        ctx.guild is not None
        and not get_guild_settings(ctx.guild.id).store_points_enabled
    ):
        await ctx.send("🚫 المتجر والنقاط محظورة حالياً من إدارة السيرفر.")
        return
    stats = get_player_stats(ctx.author.id)
    active_item = armed_abilities.get(ctx.author.id)
    active_text = (
        SHOP_ITEMS[active_item].name
        if active_item in SHOP_ITEMS
        else "لا توجد قدرة مفعلة"
    )
    embed = discord.Embed(
        title=f"💰 نقاط {ctx.author.display_name}",
        color=discord.Color.gold(),
    )
    embed.add_field(name="الرصيد", value=f"**{stats.points} نقطة**", inline=True)
    embed.add_field(name="القدرة المفعلة", value=active_text, inline=True)
    embed.add_field(
        name="🎒 الأدوات المملوكة",
        value=inventory_text(ctx.author.id),
        inline=False,
    )
    await ctx.send(embed=embed)


async def shop(ctx: commands.Context[commands.Bot]) -> None:
    """Show the shop and let the invoking member purchase one item."""

    if not isinstance(ctx.author, discord.Member):
        return
    if (
        ctx.guild is not None
        and not get_guild_settings(ctx.guild.id).store_points_enabled
    ):
        await ctx.send("🚫 المتجر والنقاط محظورة حالياً من إدارة السيرفر.")
        return
    stats = get_player_stats(ctx.author.id)
    embed = discord.Embed(
        title="🛍️ متجر صائد الظلال",
        description=(
            f"رصيدك الحالي: **{stats.points} نقطة**\n"
            "اختر أداة من القائمة لشرائها. يمكنك شراء أكثر من نسخة، "
            "لكن كل عملية شراء تخصم الرصيد فوراً."
        ),
        color=discord.Color.purple(),
    )
    for item in SHOP_ITEMS.values():
        embed.add_field(
            name=f"{item.name} — {item.cost} نقطة",
            value=f"{role_label(item.role)}: {item.description}",
            inline=False,
        )
    view = ShopView(ctx.author)
    view.message = await ctx.send(embed=embed, view=view)


async def my_abilities(ctx: commands.Context[commands.Bot]) -> None:
    """Show owned tools and provide a one-choice activation menu."""

    if not isinstance(ctx.author, discord.Member):
        return
    if not any(inventory_count(ctx.author.id, item_id) > 0 for item_id in SHOP_ITEMS):
        await ctx.send(
            "🎒 لا تملك أي أداة بعد. افتح قسم المتجر من خلال `!منيو`."
        )
        return

    active_item = armed_abilities.get(ctx.author.id)
    active_text = (
        f"\n\n⚡ القدرة المفعلة حالياً: **{SHOP_ITEMS[active_item].name}**"
        if active_item in SHOP_ITEMS
        else ""
    )
    embed = discord.Embed(
        title="✨ قدراتي",
        description=(
            f"{inventory_text(ctx.author.id)}\n\n"
            "اختر **قدرة واحدة فقط** من القائمة أسفل الرسالة. "
            "تُستهلك نسخة الأداة عند التفعيل، وتعمل تلقائياً في الجولة "
            "المناسبة لدورك."
            f"{active_text}"
        ),
        color=discord.Color.green(),
    )
    view = AbilityView(ctx.author)
    view.message = await ctx.send(embed=embed, view=view)


async def game_status(ctx: commands.Context[commands.Bot]) -> None:
    """Show the current server settings and activity."""

    if ctx.guild is None:
        return
    settings = get_guild_settings(ctx.guild.id)
    active_text = "🟢 توجد لعبة جارية" if ctx.guild.id in active_guilds else "⚪ لا توجد لعبة"
    embed = discord.Embed(
        title="⚙️ حالة صائد الظلال",
        description=f"{active_text}\n\n{settings_text(ctx.guild, settings)}",
        color=discord.Color.green() if ctx.guild.id in active_guilds else discord.Color.greyple(),
    )
    await ctx.send(embed=embed)


@bot.command(name="صائد")
@commands.guild_only()
async def start_game(ctx: commands.Context[commands.Bot]) -> None:
    """Start a two-round Shadow Hunter game in the current server."""

    if ctx.guild is None:
        return

    settings = get_guild_settings(ctx.guild.id)
    if not isinstance(ctx.author, discord.Member):
        return
    if not can_start_game(ctx.author, settings):
        role = ctx.guild.get_role(settings.start_role_id) if settings.start_role_id else None
        required_role = role.mention if role else "الرتبة المحددة"
        await ctx.send(
            f"❌ لا تملك صلاحية بدء اللعبة. تحتاج إلى رتبة {required_role}."
        )
        return

    if ctx.guild.id in active_guilds:
        await ctx.send("⚠️ توجد لعبة جارية بالفعل في هذا السيرفر.")
        return

    active_guilds.add(ctx.guild.id)

    async def release_guild() -> None:
        active_guilds.discard(ctx.guild.id)

    join_view = JoinView(ctx, release_guild, settings)
    try:
        join_view.message = await ctx.send(
            embed=join_view.build_embed(),
            view=join_view,
        )
        join_view.start_countdown()
    except Exception:
        active_guilds.discard(ctx.guild.id)
        raise


@start_game.error
async def start_game_error(
    ctx: commands.Context[commands.Bot],
    error: commands.CommandError,
) -> None:
    if isinstance(error, commands.NoPrivateMessage):
        await ctx.send("❌ الأمر `!صائد` متاح داخل السيرفر فقط.")
        return
    logger.error("Command error in %s", ctx.command, exc_info=error)


def get_token() -> str:
    token = os.environ.get("DISCORD_BOT_TOKEN") or os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit(
            "DISCORD_BOT_TOKEN is missing. Add it through Replit Secrets "
            "before starting the bot."
        )
    return token


if __name__ == "__main__":
    start_health_server()
    bot.run(get_token())
