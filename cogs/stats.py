import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import DIVISION_CHOICES, TEAM_CHOICES, fmt_num, get_team_emoji

BAN_CHOICES = [
    app_commands.Choice(name="Qualifying Ban", value="qualifying"),
    app_commands.Choice(name="Race Ban", value="race"),
]

STATUS_CHOICES = [
    app_commands.Choice(name="Active", value="active"),
    app_commands.Choice(name="Suspended", value="suspended"),
]

Amount = app_commands.Range[int, 1]
Points = app_commands.Range[float, 0.01]


class Stats(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def _resolve_driver(self, interaction: discord.Interaction, member: discord.Member):
        driver = await self.db.get_driver(interaction.guild_id, member.id)
        if not driver or not driver.get("driver_name"):
            await interaction.response.send_message(
                f"{member.mention} doesn't have a driver profile yet. Set one first with `/setdriver`.",
                ephemeral=True,
            )
            return None
        return driver

    async def _bump(self, interaction, member, field, delta, icon, noun):
        """Shared add/remove logic for season counters (points, wins, podiums, poles, race starts)."""
        driver = await self._resolve_driver(interaction, member)
        if not driver:
            return
        season = await self.db.get_active_season(interaction.guild_id)
        new_total = await self.db.bump_driver_stat(interaction.guild_id, member.id, season, field, delta)
        if delta > 0:
            action = f"Added **{fmt_num(delta)}** {noun} to"
        else:
            action = f"Removed **{fmt_num(-delta)}** {noun} from"
        await interaction.response.send_message(
            f"{icon} {action} **{driver['driver_name']}** (Season {season}). "
            f"New total: **{fmt_num(new_total)}**"
        )

    async def _ban(self, interaction, member, ban_type, status, delta):
        driver = await self._resolve_driver(interaction, member)
        if not driver:
            return
        season = await self.db.get_active_season(interaction.guild_id)
        new_total = await self.db.bump_driver_ban(
            interaction.guild_id, member.id, season, ban_type.value, status.value, delta
        )
        label = f"{status.name} {ban_type.name}"
        if delta > 0:
            head = f"🚫 Gave **{driver['driver_name']}** an **{label}**"
        else:
            head = f"➖ Removed an **{label}** from **{driver['driver_name']}**"
        await interaction.response.send_message(
            f"{head} (Season {season}). "
            f"Total {status.name.lower()} {ban_type.name.lower()}s: **{new_total}**"
        )

    # ---------------- Points (decimals allowed) ----------------

    @app_commands.command(name="addpoints", description="[Mod] Add championship points (decimals OK, e.g. 150.5).")
    @app_commands.describe(member="Driver", points="Points to add")
    @mod_only()
    async def addpoints(self, interaction: discord.Interaction, member: discord.Member, points: Points):
        await self._bump(interaction, member, "points", points, "🏆", "point(s)")

    @app_commands.command(name="removepoints", description="[Mod] Remove championship points (decimals OK).")
    @app_commands.describe(member="Driver", points="Points to remove")
    @mod_only()
    async def removepoints(self, interaction: discord.Interaction, member: discord.Member, points: Points):
        await self._bump(interaction, member, "points", -points, "➖", "point(s)")

    # ---------------- Wins / podiums / poles / race starts (amount asked) ----------------

    @app_commands.command(name="addwin", description="[Mod] Add race wins to a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many wins to add")
    @mod_only()
    async def addwin(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "wins", amount, "🥇", "win(s)")

    @app_commands.command(name="removewin", description="[Mod] Remove race wins from a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many wins to remove")
    @mod_only()
    async def removewin(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "wins", -amount, "➖", "win(s)")

    @app_commands.command(name="addpodium", description="[Mod] Add podiums to a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many podiums to add")
    @mod_only()
    async def addpodium(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "podiums", amount, "🥉", "podium(s)")

    @app_commands.command(name="removepodium", description="[Mod] Remove podiums from a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many podiums to remove")
    @mod_only()
    async def removepodium(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "podiums", -amount, "➖", "podium(s)")

    @app_commands.command(name="addpole", description="[Mod] Add pole positions to a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many poles to add")
    @mod_only()
    async def addpole(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "poles", amount, "🎯", "pole(s)")

    @app_commands.command(name="removepole", description="[Mod] Remove pole positions from a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many poles to remove")
    @mod_only()
    async def removepole(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "poles", -amount, "➖", "pole(s)")

    @app_commands.command(name="addracestart", description="[Mod] Add race starts to a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many race starts to add")
    @mod_only()
    async def addracestart(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "race_starts", amount, "🚦", "race start(s)")

    @app_commands.command(name="removeracestart", description="[Mod] Remove race starts from a driver for the current season.")
    @app_commands.describe(member="Driver", amount="How many race starts to remove")
    @mod_only()
    async def removeracestart(self, interaction: discord.Interaction, member: discord.Member, amount: Amount):
        await self._bump(interaction, member, "race_starts", -amount, "➖", "race start(s)")

    # ---------------- Bans (active / suspended) ----------------

    @app_commands.command(name="addban", description="[Mod] Give a driver a qualifying or race ban (active or suspended).")
    @app_commands.describe(member="Driver", type="Type of ban", status="Is the ban active or suspended?")
    @app_commands.choices(type=BAN_CHOICES, status=STATUS_CHOICES)
    @mod_only()
    async def addban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        type: app_commands.Choice[str],
        status: app_commands.Choice[str],
    ):
        await self._ban(interaction, member, type, status, 1)

    @app_commands.command(name="removeban", description="[Mod] Remove a qualifying or race ban (active or suspended).")
    @app_commands.describe(member="Driver", type="Type of ban", status="Remove an active or a suspended ban?")
    @app_commands.choices(type=BAN_CHOICES, status=STATUS_CHOICES)
    @mod_only()
    async def removeban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        type: app_commands.Choice[str],
        status: app_commands.Choice[str],
    ):
        await self._ban(interaction, member, type, status, -1)

    # ---------------- Comment ----------------

    @app_commands.command(name="profilecomment", description="[Mod] Set a comment/note on a driver's profile.")
    @app_commands.describe(member="Driver", comment="Comment text (leave blank to clear)")
    @mod_only()
    async def profilecomment(self, interaction: discord.Interaction, member: discord.Member, comment: str = None):
        driver = await self._resolve_driver(interaction, member)
        if not driver:
            return
        await self.db.upsert_driver(interaction.guild_id, member.id, comment=comment)
        verb = "Updated" if comment else "Cleared"
        await interaction.response.send_message(f"💬 {verb} comment for **{driver['driver_name']}**.")

    # ---------------- Championships ----------------

    async def _driver_champion(self, interaction, member, division):
        driver = await self._resolve_driver(interaction, member)
        if not driver:
            return
        season = await self.db.get_active_season(interaction.guild_id)
        team_name = await self.db.get_division_team(interaction.guild_id, member.id, division)
        await self.db.set_driver_champion(interaction.guild_id, member.id, season, division, team_name)
        team_note = f" (racing for **{team_name}**)" if team_name else ""
        await interaction.response.send_message(
            f"👑 **{driver['driver_name']}** is now the Season {season} Division {division} "
            f"Drivers' Champion!{team_note}"
        )

    async def _team_champion(self, interaction, team, division):
        season = await self.db.get_active_season(interaction.guild_id)
        await self.db.add_team_championship(interaction.guild_id, team.value, division, season)
        emoji = get_team_emoji(interaction.guild, team.value)
        await interaction.response.send_message(
            f"👑 {emoji} **{team.value}** is now the Season {season} Division {division} Constructors' Champion!"
        )

    @app_commands.command(name="driverchampionshipadd1", description="[Mod] Mark a driver as this season's Division 1 Drivers' Champion.")
    @app_commands.describe(member="Driver")
    @mod_only()
    async def driverchampionshipadd1(self, interaction: discord.Interaction, member: discord.Member):
        await self._driver_champion(interaction, member, 1)

    @app_commands.command(name="driverchampionshipadd2", description="[Mod] Mark a driver as this season's Division 2 Drivers' Champion.")
    @app_commands.describe(member="Driver")
    @mod_only()
    async def driverchampionshipadd2(self, interaction: discord.Interaction, member: discord.Member):
        await self._driver_champion(interaction, member, 2)

    @app_commands.command(name="constructorschampionshipadd1", description="[Mod] Mark a team as this season's Division 1 Constructors' Champion.")
    @app_commands.describe(team="Team")
    @app_commands.choices(team=TEAM_CHOICES)
    @mod_only()
    async def constructorschampionshipadd1(self, interaction: discord.Interaction, team: app_commands.Choice[str]):
        await self._team_champion(interaction, team, 1)

    @app_commands.command(name="constructorschampionshipadd2", description="[Mod] Mark a team as this season's Division 2 Constructors' Champion.")
    @app_commands.describe(team="Team")
    @app_commands.choices(team=TEAM_CHOICES)
    @mod_only()
    async def constructorschampionshipadd2(self, interaction: discord.Interaction, team: app_commands.Choice[str]):
        await self._team_champion(interaction, team, 2)

    # ---------------- Best-ever finishes (recorded per season + division) ----------------

    @app_commands.command(
        name="sethighestwdcfinish",
        description="[Mod] Record where a driver finished a season's championship in a division.",
    )
    @app_commands.describe(
        member="Driver",
        division="Which division the finish was in",
        position="Finishing position (1-20)",
        season="Season number (defaults to the active season)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def sethighestwdcfinish(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        division: app_commands.Choice[int],
        position: app_commands.Range[int, 1, 20],
        season: app_commands.Range[int, 1] = None,
    ):
        driver = await self._resolve_driver(interaction, member)
        if not driver:
            return
        if season is None:
            season = await self.db.get_active_season(interaction.guild_id)
        best_pos, best_season, best_div, is_new_best = await self.db.record_driver_wdc_finish(
            interaction.guild_id, member.id, season, division.value, position
        )
        recorded = (
            f"\U0001F4CA Recorded: **{driver['driver_name']}** finished **P{position}** in the "
            f"Season {season} Division {division.value} Drivers' Championship."
        )
        if is_new_best:
            await interaction.response.send_message(
                f"{recorded}\n\U0001F3C6 That's their new best-ever finish: **P{best_pos}** "
                f"(Season {best_season}, Division {best_div})."
            )
        else:
            await interaction.response.send_message(
                f"{recorded}\nTheir best-ever finish is still **P{best_pos}** "
                f"(Season {best_season}, Division {best_div})."
            )

    @app_commands.command(
        name="sethighestwccfinish",
        description="[Mod] Record where a team finished a season's constructors' championship.",
    )
    @app_commands.describe(
        team="Team",
        division="Which division (F1 teams only)",
        position="Finishing position (1-10)",
        season="Season number (defaults to the active season)",
    )
    @app_commands.choices(team=TEAM_CHOICES, division=DIVISION_CHOICES)
    @mod_only()
    async def sethighestwccfinish(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        division: app_commands.Choice[int],
        position: app_commands.Range[int, 1, 10],
        season: app_commands.Range[int, 1] = None,
    ):
        if season is None:
            season = await self.db.get_active_season(interaction.guild_id)
        best_pos, best_season, is_new_best = await self.db.record_team_wcc_finish(
            interaction.guild_id, team.value, division.value, season, position
        )
        emoji = get_team_emoji(interaction.guild, team.value)
        recorded = (
            f"\U0001F4CA Recorded: {emoji} **{team.value}** finished **P{position}** in the "
            f"Season {season} Division {division.value} Constructors' Championship."
        )
        if is_new_best:
            await interaction.response.send_message(
                f"{recorded}\n\U0001F3C6 That's their new best-ever finish: **P{best_pos}** "
                f"(Season {best_season}, Division {division.value})."
            )
        else:
            await interaction.response.send_message(
                f"{recorded}\nTheir best-ever finish is still **P{best_pos}** "
                f"(Season {best_season}, Division {division.value})."
            )

    # ---------------- Season switching ----------------

    @app_commands.command(name="setseason", description="[Mod] Switch the active season. Nothing is ever lost.")
    @app_commands.describe(season="Season number to switch to")
    @mod_only()
    async def setseason(self, interaction: discord.Interaction, season: app_commands.Range[int, 1]):
        await self.db.set_active_season(interaction.guild_id, season)
        await interaction.response.send_message(
            f"📅 Active season is now **Season {season}**. You can switch back anytime with `/setseason` — "
            f"nothing is ever lost."
        )

    @addpoints.error
    @removepoints.error
    @addwin.error
    @removewin.error
    @addpodium.error
    @removepodium.error
    @addpole.error
    @removepole.error
    @addracestart.error
    @removeracestart.error
    @addban.error
    @removeban.error
    @profilecomment.error
    @driverchampionshipadd1.error
    @driverchampionshipadd2.error
    @constructorschampionshipadd1.error
    @constructorschampionshipadd2.error
    @sethighestwdcfinish.error
    @sethighestwccfinish.error
    @setseason.error
    async def on_mod_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(
                "You don't have permission to use this command.", ephemeral=True
            )
        else:
            await interaction.response.send_message(f"Something went wrong: {error}", ephemeral=True)
            raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(Stats(bot))
