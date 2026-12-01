import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import ALL_TEAM_CHOICES, DIVISION_CHOICES, resolve_division


def format_money(amount: int) -> str:
    return f"${amount:,}"


class TeamSelect(discord.ui.Select):
    """Dropdown of every team a player can join (name only — balances are per-division now)."""

    def __init__(self, team_names, db, guild_id):
        options = [discord.SelectOption(label=name) for name in team_names]
        super().__init__(placeholder="Choose your team...", options=options)
        self.db = db
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        team_name = self.values[0]
        await self.db.assign_member_team(self.guild_id, interaction.user.id, team_name)
        await interaction.response.edit_message(
            content=f"You joined **{team_name}**! 🏁", view=None
        )


class TeamSelectView(discord.ui.View):
    def __init__(self, team_names, db, guild_id):
        super().__init__(timeout=60)
        self.add_item(TeamSelect(team_names, db, guild_id))


class ResignSelect(discord.ui.Select):
    """Single-option dropdown showing only the player's current team, as a confirm step."""

    def __init__(self, team_name, db, guild_id):
        options = [
            discord.SelectOption(label=team_name, description="Confirm leaving this team")
        ]
        super().__init__(placeholder=f"Resign from {team_name}?", options=options)
        self.db = db
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        await self.db.remove_member_team(self.guild_id, interaction.user.id)
        await interaction.response.edit_message(
            content=f"You resigned from **{self.values[0]}**.", view=None
        )


class ResignView(discord.ui.View):
    def __init__(self, team_name, db, guild_id):
        super().__init__(timeout=60)
        self.add_item(ResignSelect(team_name, db, guild_id))


class Teams(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    # ---------------- Player-facing ----------------

    @app_commands.command(name="chooseteam", description="Pick which team you support.")
    async def chooseteam(self, interaction: discord.Interaction):
        current = await self.db.get_member_team(interaction.guild_id, interaction.user.id)
        if current:
            await interaction.response.send_message(
                f"You're already on **{current}**. Use `/resignteam` first if you want to switch.",
                ephemeral=True,
            )
            return

        team_names = await self.db.get_all_team_names(interaction.guild_id)
        view = TeamSelectView(team_names, self.db, interaction.guild_id)
        await interaction.response.send_message("Choose your team:", view=view, ephemeral=True)

    @app_commands.command(name="resignteam", description="Leave your current team.")
    async def resignteam(self, interaction: discord.Interaction):
        current = await self.db.get_member_team(interaction.guild_id, interaction.user.id)
        if not current:
            await interaction.response.send_message(
                "You're not currently on a team.", ephemeral=True
            )
            return

        view = ResignView(current, self.db, interaction.guild_id)
        await interaction.response.send_message(
            "Confirm which team to resign from:", view=view, ephemeral=True
        )

    @app_commands.command(name="myteam", description="Show your current team and its balance(s).")
    async def myteam(self, interaction: discord.Interaction):
        current = await self.db.get_member_team(interaction.guild_id, interaction.user.id)
        if not current:
            await interaction.response.send_message(
                "You're not on a team yet. Use `/chooseteam` to join one.", ephemeral=True
            )
            return

        balances = await self.db.get_team_balances_all_divisions(interaction.guild_id, current)
        lines = [f"Division {b['division']}: **{format_money(b['balance'])}**" for b in balances]
        await interaction.response.send_message(
            f"🏁 You support **{current}**\n" + "\n".join(lines)
        )

    @app_commands.command(name="teambalance", description="Check a team's balance in a specific division.")
    @app_commands.describe(team="The team to check", division="Which division's budget (only needed for F1 teams)")
    @app_commands.choices(team=ALL_TEAM_CHOICES, division=DIVISION_CHOICES)
    async def teambalance(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        division: app_commands.Choice[int] = None,
    ):
        div, err = resolve_division(team.value, division)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        team_data = await self.db.get_team(interaction.guild_id, team.value, div)
        embed = discord.Embed(
            title=f"🏦 {team_data['name']} — Division {div}",
            description=format_money(team_data["balance"]),
            color=discord.Color.blue(),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="teamleaderboard", description="Show the richest teams in a division.")
    @app_commands.describe(division="Which division")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def teamleaderboard(self, interaction: discord.Interaction, division: app_commands.Choice[int]):
        rows = await self.db.get_team_leaderboard(interaction.guild_id, division.value, limit=10)
        lines = [
            f"**{i}.** {name} — {format_money(balance)}"
            for i, (name, balance) in enumerate(rows, start=1)
        ]
        embed = discord.Embed(
            title=f"🏆 Division {division.value} Team Leaderboard",
            description="\n".join(lines),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed)

    # ---------------- Mod-only ----------------

    @app_commands.command(name="addteammoney", description="[Mod] Add money to a team's budget in a specific division.")
    @app_commands.describe(team="Team to give money to", division="Which division's budget (only needed for F1 teams)", amount="Amount to add", reason="Why this money is being added")
    @app_commands.choices(team=ALL_TEAM_CHOICES, division=DIVISION_CHOICES)
    @mod_only()
    async def addteammoney(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        amount: app_commands.Range[int, 1],
        reason: str,
        division: app_commands.Choice[int] = None,
    ):
        div, err = resolve_division(team.value, division)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        new_balance = await self.db.change_team_balance(interaction.guild_id, team.value, div, amount)
        await interaction.response.send_message(
            f"💰 Added **{format_money(amount)}** to **{team.value}** (Division {div})\n"
            f"📝 *{reason}*\n"
            f"New balance: **{format_money(new_balance)}**"
        )

    @app_commands.command(name="removeteammoney", description="[Mod] Subtract money from a team's budget in a specific division.")
    @app_commands.describe(team="Team to take money from", division="Which division's budget (only needed for F1 teams)", amount="Amount to subtract", reason="Why this money is being removed")
    @app_commands.choices(team=ALL_TEAM_CHOICES, division=DIVISION_CHOICES)
    @mod_only()
    async def removeteammoney(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        amount: app_commands.Range[int, 1],
        reason: str,
        division: app_commands.Choice[int] = None,
    ):
        div, err = resolve_division(team.value, division)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        new_balance = await self.db.change_team_balance(interaction.guild_id, team.value, div, -amount)
        await interaction.response.send_message(
            f"💸 Removed **{format_money(amount)}** from **{team.value}** (Division {div})\n"
            f"📝 *{reason}*\n"
            f"New balance: **{format_money(new_balance)}**"
        )

    @app_commands.command(name="giveallteams", description="[Mod] Give every team in a division the same amount of money.")
    @app_commands.describe(division="Which division", amount="Amount to give each team", reason="Optional reason (e.g. race winnings, sponsorship payout)")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def giveallteams(
        self,
        interaction: discord.Interaction,
        division: app_commands.Choice[int],
        amount: app_commands.Range[int, 1],
        reason: str = None,
    ):
        teams = await self.db.list_teams(interaction.guild_id, division.value)
        for t in teams:
            await self.db.change_team_balance(interaction.guild_id, t["name"], division.value, amount)

        reason_text = f"\n📝 *{reason}*" if reason else ""
        await interaction.response.send_message(
            f"🏁 Gave **{format_money(amount)}** to all **{len(teams)}** Division {division.value} teams.{reason_text}"
        )

    @app_commands.command(name="setteammoney", description="[Mod] Set a team's budget in a specific division to an exact amount.")
    @app_commands.describe(team="Team to update", division="Which division's budget (only needed for F1 teams)", amount="Exact balance to set")
    @app_commands.choices(team=ALL_TEAM_CHOICES, division=DIVISION_CHOICES)
    @mod_only()
    async def setteammoney(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        amount: app_commands.Range[int, 0],
        division: app_commands.Choice[int] = None,
    ):
        div, err = resolve_division(team.value, division)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await self.db.set_team_balance(interaction.guild_id, team.value, div, amount)
        await interaction.response.send_message(
            f"Set **{team.value}**'s Division {div} balance to {format_money(amount)}."
        )

    @addteammoney.error
    @removeteammoney.error
    @setteammoney.error
    @giveallteams.error
    async def on_mod_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(
                "You don't have permission to use this command.", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"Something went wrong: {error}", ephemeral=True
            )
            raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(Teams(bot))
