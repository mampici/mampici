import discord
from discord import app_commands

from config import MOD_ROLE_NAMES


def is_mod(target) -> bool:
    """Accepts either an Interaction or a Member."""
    member = getattr(target, "user", None) or target
    if getattr(member, "guild_permissions", None) and member.guild_permissions.administrator:
        return True
    return any(role.name.lower() in MOD_ROLE_NAMES for role in getattr(member, "roles", []))


def mod_only():
    """Use as @mod_only() on an app command. Allows users with a mod role (see
    MOD_ROLE_NAMES in config) or server administrators."""

    async def predicate(interaction: discord.Interaction) -> bool:
        return is_mod(interaction.user)

    def decorator(func):
        return app_commands.check(predicate)(func)

    return decorator
