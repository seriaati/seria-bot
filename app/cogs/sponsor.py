from pathlib import PurePath
from typing import TYPE_CHECKING, Any, Self

import aiohttp
import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands

from app.core.embeds import DefaultEmbed, ErrorEmbed
from app.core.error_handler import handle_error
from app.core.i18n import translate
from app.core.settings import SETTINGS
from app.types import Interaction  # ruff: ignore[typing-only-first-party-import]
from app.ui import Button, FileUpload, Label, Modal, TextInput, View

if TYPE_CHECKING:
    import re

    from app.core.bot import MyBot

EXTRA_SPONSORS_URL = "https://api.seria.moe/sponsors/extra"


async def get_owner(bot: MyBot) -> discord.User:
    # Fetched by discord.py during login, so it's always set once interactions arrive
    app = bot.application
    assert app is not None
    # For team-owned apps, app.owner is a "team<id>" pseudo-user that can't receive DMs
    owner_id = app.team.owner_id if app.team and app.team.owner_id else app.owner.id
    return await bot.fetch_user(owner_id)


async def add_extra_sponsor(user_id: int) -> None:
    async with (
        aiohttp.ClientSession() as session,
        session.post(
            EXTRA_SPONSORS_URL,
            json={"user_ids": [user_id]},
            headers={"x-api-key": SETTINGS.seria_api_key},
        ) as resp,
    ):
        resp.raise_for_status()


async def resolve_claim(
    i: Interaction, user_id: int, user_embed: discord.Embed, status: str
) -> None:
    user = await i.client.fetch_user(user_id)
    try:
        await user.send(embed=user_embed)
    except discord.Forbidden:
        status += "\nCouldn't DM the user"

    assert i.message is not None
    embed = i.message.embeds[0]
    embed.add_field(name="Status", value=status, inline=False)
    await i.edit_original_response(embed=embed, view=None)


# The claimant's locale is kept in the custom ID because the owner, not the claimant, presses the
# button; it's optional so buttons sent before it was added keep working
CLAIM_ID_TEMPLATE = r"(?P<user_id>\d+)(?::(?P<locale>[\w-]+))?"


def parse_claim_id(match: re.Match[str]) -> tuple[int, discord.Locale | None]:
    locale = discord.Locale(match["locale"]) if match["locale"] else None
    return int(match["user_id"]), locale


class ApproveButton(ui.DynamicItem[Button], template=rf"claim:approve:{CLAIM_ID_TEMPLATE}"):
    def __init__(self, user_id: int, locale: discord.Locale | None) -> None:
        locale_suffix = f":{locale.value}" if locale else ""
        super().__init__(
            Button(
                label="Approve",
                style=discord.ButtonStyle.success,
                custom_id=f"claim:approve:{user_id}{locale_suffix}",
            )
        )
        self.user_id = user_id
        self.locale = locale

    @classmethod
    async def from_custom_id(
        cls, _i: Interaction, _item: ui.Item[Any], match: re.Match[str], /
    ) -> Self:
        return cls(*parse_claim_id(match))

    async def callback(self, i: Interaction) -> None:
        # discord.py only logs dynamic item errors, so report them here
        try:
            await self.approve(i)
        except Exception as e:
            await handle_error(i, e)

    async def approve(self, i: Interaction) -> None:
        await i.response.defer()
        await add_extra_sponsor(self.user_id)

        guild = i.client.get_guild(SETTINGS.guild_id)
        if guild is not None:
            try:
                member = await guild.fetch_member(self.user_id)
            except discord.NotFound:
                pass
            else:
                await member.add_roles(
                    discord.Object(SETTINGS.sponsor_role_id), reason="Sponsor claim approved"
                )

        owner = await get_owner(i.client)
        embed = DefaultEmbed(
            title=translate("claim.approved_title", self.locale),
            description=translate(
                "claim.approved_description", self.locale, owner_name=owner.name, owner_id=owner.id
            ),
        )
        status = "✅ Approved"
        await resolve_claim(i, self.user_id, embed, status)


class DenyModal(Modal):
    def __init__(self, user_id: int, locale: discord.Locale | None) -> None:
        super().__init__(title="Deny Sponsor Claim")
        self.user_id = user_id
        self.locale = locale
        self.reason: Label[TextInput] = Label(
            text="Reason",
            component=TextInput(style=discord.TextStyle.paragraph, required=False, max_length=500),
        )
        self.add_item(self.reason)

    async def on_submit(self, i: Interaction) -> None:
        await i.response.defer()

        embed = ErrorEmbed(title=translate("claim.denied_title", self.locale))
        status = "❌ Denied"
        if reason := self.reason.component.value:
            embed.add_field(
                name=translate("claim.denied_reason", self.locale), value=reason, inline=False
            )
            status += f"\n**Reason:** {reason}"
        await resolve_claim(i, self.user_id, embed, status)


class DenyButton(ui.DynamicItem[Button], template=rf"claim:deny:{CLAIM_ID_TEMPLATE}"):
    def __init__(self, user_id: int, locale: discord.Locale | None) -> None:
        locale_suffix = f":{locale.value}" if locale else ""
        super().__init__(
            Button(
                label="Deny",
                style=discord.ButtonStyle.danger,
                custom_id=f"claim:deny:{user_id}{locale_suffix}",
            )
        )
        self.user_id = user_id
        self.locale = locale

    @classmethod
    async def from_custom_id(
        cls, _i: Interaction, _item: ui.Item[Any], match: re.Match[str], /
    ) -> Self:
        return cls(*parse_claim_id(match))

    async def callback(self, i: Interaction) -> None:
        await i.response.send_modal(DenyModal(self.user_id, self.locale))


class ClaimModal(Modal):
    def __init__(self, locale: discord.Locale) -> None:
        super().__init__(title=translate("claim.modal_title", locale))

        self.screenshots: Label[FileUpload] = Label(
            text=translate("claim.screenshots_label", locale),
            description=translate("claim.screenshots_description", locale),
            component=FileUpload(max_values=10),
        )
        self.notes: Label[TextInput] = Label(
            text=translate("claim.notes_label", locale),
            description=translate("claim.notes_description", locale),
            component=TextInput(style=discord.TextStyle.paragraph, required=False, max_length=1000),
        )
        self.add_item(self.screenshots)
        self.add_item(self.notes)

    async def on_submit(self, i: Interaction) -> None:
        attachments = self.screenshots.component.values
        # The file upload component can't restrict file types, so check them here
        non_images = [
            a.filename for a in attachments if not (a.content_type or "").startswith("image/")
        ]
        if non_images:
            names = "\n".join(f"- `{name}`" for name in non_images)
            embed = ErrorEmbed(
                title=translate("claim.images_only_title", i.locale),
                description=translate("claim.images_only_description", i.locale, files=names),
            )
            await i.response.send_message(embed=embed, ephemeral=True)
            return

        await i.response.defer(ephemeral=True, thinking=True)

        # Re-uploaded because modal attachment URLs expire; renamed so duplicate names don't collide
        files = [
            await a.to_file(filename=f"screenshot_{n}{PurePath(a.filename).suffix}")
            for n, a in enumerate(attachments, 1)
        ]
        claim_embed = DefaultEmbed(
            title="New Sponsor Claim",
            description=(
                f"**User:** {i.user.mention}\n**Username:** `{i.user.name}`\n**ID:** `{i.user.id}`"
            ),
        )
        claim_embed.set_thumbnail(url=i.user.display_avatar.url)
        if notes := self.notes.component.value:
            claim_embed.add_field(name="Notes", value=notes, inline=False)

        view = View(timeout=None)
        view.add_item(ApproveButton(i.user.id, i.locale)).add_item(DenyButton(i.user.id, i.locale))
        owner = await get_owner(i.client)
        await owner.send(embed=claim_embed, files=files, view=view)

        embed = DefaultEmbed(
            title=translate("claim.submitted_title", i.locale),
            description=translate("claim.submitted_description", i.locale),
        )
        await i.followup.send(embed=embed, ephemeral=True)


class Sponsor(commands.Cog):
    def __init__(self, bot: MyBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(ApproveButton, DenyButton)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(ApproveButton, DenyButton)

    @app_commands.command(
        name="claim", description=locale_str("Claim your sponsor perks", key="claim.description")
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.checks.cooldown(1, 10 * 60)
    async def claim(self, i: Interaction) -> None:
        await i.response.send_modal(ClaimModal(i.locale))


async def setup(bot: MyBot) -> None:
    await bot.add_cog(Sponsor(bot))
