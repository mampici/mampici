import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import BOT_TOKEN, GUILD_ID
from database import Database

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("bot")

EXTENSIONS = [
    "cogs.teams",
    "cogs.drivers",
    "cogs.divisions",
    "cogs.moderation",
    "cogs.stats",
    "cogs.betting",
    "cogs.superlicence",
    "cogs.economy",
    "cogs.contracts",
    "cogs.poker",
    "cogs.ai",
]


class RacingBot(commands.Bot):
    def __init__(self, message_content: bool = True):
        intents = discord.Intents.default()
        intents.members = True  # required to look up members reliably
        intents.message_content = message_content  # needed so the AI can read messages
        super().__init__(command_prefix="!", intents=intents)
        self.db = Database("bot_data.db")

    async def setup_hook(self):
        await self.db.setup()
        if GUILD_ID:
            try:
                matched, missing = await self.db.seed_grid_history(int(GUILD_ID), 1)
                logger.info(
                    f"Season 1 grid history seeded: {matched} driver(s) placed"
                    + (f"; unmatched: {', '.join(missing)}" if missing else "")
                )
            except Exception:
                logger.exception("Season 1 grid seeding failed")
        for extension in EXTENSIONS:
            await self.load_extension(extension)

        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            logger.info(f"Synced {len(synced)} commands to guild {GUILD_ID}")
        else:
            synced = await self.tree.sync()
            logger.info(f"Synced {len(synced)} global commands (may take up to an hour to appear)")

    async def on_ready(self):
        logger.info(f"Logged in as {self.user} (ID: {self.user.id})")

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """Global fallback so failed permission checks (and any crash) always
        answer the user instead of dying silently in the console."""
        message = None
        if isinstance(error, app_commands.CheckFailure):
            message = "\u26d4 You don't have permission to use this command."
        else:
            logger.exception("Error in /%s", interaction.command.qualified_name if interaction.command else "?", exc_info=error)
            message = f"\u26a0\ufe0f Something went wrong: {error}"
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
        except Exception:
            logger.exception("Failed to send the error message to the user")


async def run():
    try:
        async with RacingBot(message_content=True) as bot:
            await bot.start(BOT_TOKEN)
    except discord.PrivilegedIntentsRequired:
        # The "Message Content Intent" switch isn't on in the Developer Portal yet.
        # Keep everything else running instead of crashing; only the AI feature is affected.
        logger.warning(
            "Message Content Intent is NOT enabled in the Discord Developer Portal -> Bot tab. "
            "Starting without it: all commands work, but the AI Q&A feature is disabled until you enable it."
        )
        async with RacingBot(message_content=False) as bot:
            await bot.start(BOT_TOKEN)


if __name__ == "__main__":
    asyncio.run(run())
