from typing import TYPE_CHECKING

import discord
from discord.ext import commands

if TYPE_CHECKING:
    from app.core.bot import MyBot


class PublishCode(commands.Cog):
    def __init__(self, bot: MyBot) -> None:
        self.bot = bot

    @commands.Cog.listener("on_message")
    async def auto_publish_codes(self, message: discord.Message) -> None:
        dont_care = (discord.DMChannel, discord.GroupChannel, discord.PartialMessageable)
        if (
            isinstance(message.channel, dont_care)
            or message.channel.category_id != 1310016973081411614  # Codes category
        ):
            return

        await message.publish()


async def setup(bot: MyBot) -> None:
    await bot.add_cog(PublishCode(bot))
