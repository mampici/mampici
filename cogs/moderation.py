import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="delete", description="[Mod] Delete a number of recent messages in this channel.")
    @app_commands.describe(amount="Number of messages to delete (1-100)")
    @mod_only()
    async def delete(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"🗑️ Deleted {len(deleted)} message(s).", ephemeral=True)

    @delete.error
    async def on_mod_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(
                "You don't have permission to use this command.", ephemeral=True
            )
        elif isinstance(error, discord.Forbidden):
            await interaction.followup.send(
                "I don't have permission to delete messages here. "
                "I need the **Manage Messages** permission in this channel.",
                ephemeral=True,
            )
        else:
            if interaction.response.is_done():
                await interaction.followup.send(f"Something went wrong: {error}", ephemeral=True)
            else:
                await interaction.response.send_message(f"Something went wrong: {error}", ephemeral=True)
            raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
