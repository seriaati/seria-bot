from typing import TYPE_CHECKING

import discord
from discord.ext import commands

if TYPE_CHECKING:
    from app.core.bot import MyBot


class AutoPublish(commands.Cog):
    def __init__(self, bot: MyBot) -> None:
        self.bot = bot

    @commands.Cog.listener("on_message")
    async def auto_publish(self, message: discord.Message) -> None:
        if message.channel.type is discord.ChannelType.news:
            await message.publish()


async def setup(bot: MyBot) -> None:
    await bot.add_cog(AutoPublish(bot))
