import re

import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only

# Division 1 & 2: the 10 fixed F1 teams.
TEAMS = [
    "Red Bull",
    "Ferrari",
    "Mercedes",
    "McLaren",
    "Aston Martin",
    "Alpine",
    "Williams",
    "Racing Bulls",
    "Kick Sauber",
    "Haas",
]

# Division 3: the 2025-season F2 teams.
F2_TEAMS = [
    "ART Grand Prix",
    "AIX Racing",
    "Campos Racing",
    "DAMS Lucas Oil",
    "Hitech TGR",
    "Invicta Racing",
    "MP Motorsport",
    "Prema Racing",
    "Rodin Motorsport",
    "Trident",
    "Van Amersfoort Racing",
]

TEAM_EMOJI_CANDIDATES = {
    "Aston Martin": ["Aston_Martin"],
    "Williams": ["Williams~2", "Williams"],
    "Mercedes": ["Mercedes~1", "Mercedes"],
    "Red Bull": ["Red_Bull"],
    "Kick Sauber": ["Kick_Sauber"],
    "Racing Bulls": ["Racing_Bulls"],
    "Alpine": ["Alpine~1", "Alpine"],
    "McLaren": ["McLaren~1", "McLaren"],
    "Haas": ["Haas~1", "Haas"],
    "Ferrari": ["Ferrari~1", "Ferrari"],
}

TEAM_CHOICES = [app_commands.Choice(name=t, value=t) for t in TEAMS]
F2_TEAM_CHOICES = [app_commands.Choice(name=t, value=t) for t in F2_TEAMS]
ALL_TEAM_CHOICES = TEAM_CHOICES + F2_TEAM_CHOICES
DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]

ROLE_CHOICES = [
    app_commands.Choice(name="Driver", value="driver"),
    app_commands.Choice(name="Reserve", value="reserve"),
]

_SUFFIX_RE = re.compile(r"~\d+$")


def fmt_num(value) -> str:
    """Format a number without trailing zeros (150.0 -> '150', 150.5 -> '150.5')."""
    return (f"{value:.2f}".rstrip("0").rstrip(".")) or "0"


def teams_for_division(division: int):
    return F2_TEAMS if division == 3 else TEAMS


def resolve_division(team_name: str, division):
    """Figures out which division's data to use for a team.
    F2 teams only exist in Division 3, so it's inferred automatically — no need to ask.
    F1 teams exist in both Division 1 and 2, so a division choice is required.
    Returns (division_int, error_message). error_message is None on success.
    """
    if team_name in F2_TEAMS:
        return 3, None
    if division is None:
        return None, (
            f"**{team_name}** competes in both Division 1 and Division 2 — "
            f"please also pick which division."
        )
    if division.value == 3:
        return None, f"**{team_name}** doesn't compete in Division 3."
    return division.value, None


def get_team_emoji(guild: discord.Guild, team_name: str) -> str:
    if guild is None:
        return "🏎️"
    for candidate in TEAM_EMOJI_CANDIDATES.get(team_name, []):
        emoji = discord.utils.get(guild.emojis, name=candidate)
        if emoji:
            return str(emoji)
        stripped = _SUFFIX_RE.sub("", candidate)
        if stripped != candidate:
            emoji = discord.utils.get(guild.emojis, name=stripped)
            if emoji:
                return str(emoji)
    return "🏎️"


class LineupSeasonButton(discord.ui.Button):
    def __init__(self, parent_view: "LineupSeasonView", target_season: int, label: str):
        super().__init__(label=label, style=discord.ButtonStyle.primary)
        self.parent_view = parent_view
        self.target_season = target_season

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.parent_view.viewer_id:
            await interaction.response.send_message(
                "Only the person who ran this command can navigate seasons.", ephemeral=True
            )
            return
        self.parent_view.season = self.target_season
        embed = await self.parent_view.cog._build_lineup_embed(
            interaction.guild, self.parent_view.division, self.target_season
        )
        self.parent_view.refresh_buttons()
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class LineupSeasonView(discord.ui.View):
    def __init__(self, cog, division, viewer_id, season, min_season, max_season):
        super().__init__(timeout=120)
        self.cog = cog
        self.division = division
        self.viewer_id = viewer_id
        self.season = season
        self.min_season = min_season
        self.max_season = max_season
        self.refresh_buttons()

    def refresh_buttons(self):
        self.clear_items()
        if self.season > self.min_season:
            self.add_item(LineupSeasonButton(self, self.season - 1, "◀ Previous Season"))
        if self.season < self.max_season:
            self.add_item(LineupSeasonButton(self, self.season + 1, "Next Season ▶"))


class TeamSeasonButton(discord.ui.Button):
    def __init__(self, parent_view: "TeamNavView", target_season: int, label: str):
        super().__init__(label=label, style=discord.ButtonStyle.primary, row=0)
        self.parent_view = parent_view
        self.target_season = target_season

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.parent_view.viewer_id:
            await interaction.response.send_message(
                "Only the person who ran this command can navigate seasons.", ephemeral=True
            )
            return
        self.parent_view.season = self.target_season
        embed = await self.parent_view.cog.build_team_embed(
            interaction.guild, self.parent_view.team_name, self.parent_view.division, self.target_season
        )
        self.parent_view.refresh_buttons()
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class TeamNavView(discord.ui.View):
    def __init__(self, cog, team_name, division, viewer_id, season, min_season, max_season):
        super().__init__(timeout=120)
        self.cog = cog
        self.team_name = team_name
        self.division = division
        self.viewer_id = viewer_id
        self.season = season
        self.min_season = min_season
        self.max_season = max_season
        self.refresh_buttons()

    def refresh_buttons(self):
        self.clear_items()
        if self.season > self.min_season:
            self.add_item(TeamSeasonButton(self, self.season - 1, "\u25c0 Previous Season"))
        if self.season < self.max_season:
            self.add_item(TeamSeasonButton(self, self.season + 1, "Next Season \u25b6"))


class Divisions(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def _build_lineup_embed(self, guild: discord.Guild, division: int, season: int) -> discord.Embed:
        entries = await self.db.get_division_lineup(guild.id, division)
        team_list = teams_for_division(division)

        by_team = {team: {"driver": [], "reserve": []} for team in team_list}
        for e in entries:
            team = e["team_name"]
            label = e["driver_name"] or f"<@{e['user_id']}>"
            if e["number"]:
                label += f" (#{e['number']})"
            by_team.setdefault(team, {"driver": [], "reserve": []})
            by_team[team][e.get("role") or "driver"].append(label)

        embed = discord.Embed(title=f"📋 Division {division} Lineup", color=discord.Color.blue())
        for team in team_list:
            emoji = get_team_emoji(guild, team)
            drivers = by_team[team]["driver"]
            reserves = by_team[team]["reserve"]
            value = "\n".join(drivers) if drivers else "*Empty*"
            if reserves:
                value += "\n🔁 Reserve: " + ", ".join(reserves)
            embed.add_field(name=f"{emoji} {team}", value=value, inline=True)
        embed.set_footer(text=f"Season {season}")
        return embed

    async def _send_lineup(self, interaction: discord.Interaction, division: int):
        season = await self.db.get_active_season(interaction.guild_id)
        min_season, max_season = await self.db.get_season_bounds(interaction.guild_id)
        embed = await self._build_lineup_embed(interaction.guild, division, season)
        view = LineupSeasonView(self, division, interaction.user.id, season, min_season, max_season)
        await interaction.response.send_message(embed=embed, view=view)

    @app_commands.command(name="d1lineup", description="Show the current Division 1 lineup.")
    async def d1lineup(self, interaction: discord.Interaction):
        await self._send_lineup(interaction, 1)

    @app_commands.command(name="d2lineup", description="Show the current Division 2 lineup.")
    async def d2lineup(self, interaction: discord.Interaction):
        await self._send_lineup(interaction, 2)

    @app_commands.command(name="d3lineup", description="Show the current Division 3 (F2) lineup.")
    async def d3lineup(self, interaction: discord.Interaction):
        await self._send_lineup(interaction, 3)

    async def _transfer(
        self, interaction: discord.Interaction, division: int, member: discord.Member, team: str, role: str = "driver"
    ):
        driver = await self.db.get_driver(interaction.guild_id, member.id)
        if not driver or not driver.get("driver_name"):
            await interaction.response.send_message(
                f"{member.mention} doesn't have a driver profile yet. Set one first with `/setdriver`.",
                ephemeral=True,
            )
            return

        await self.db.assign_division_team(interaction.guild_id, member.id, division, team, role)
        emoji = get_team_emoji(interaction.guild, team)
        await interaction.response.send_message(
            f"✅ **{driver['driver_name']}** has been transferred to {emoji} **{team}** "
            f"in Division {division} as a **{role.capitalize()}**."
        )

    @app_commands.command(name="d1transfer", description="[Mod] Transfer a driver to a team in Division 1.")
    @app_commands.describe(member="Driver", team="Team to transfer them to", role="Driver or Reserve (default: Driver)")
    @app_commands.choices(team=TEAM_CHOICES, role=ROLE_CHOICES)
    @mod_only()
    async def d1transfer(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        team: app_commands.Choice[str],
        role: app_commands.Choice[str] = None,
    ):
        await self._transfer(interaction, 1, member, team.value, role.value if role else "driver")

    @app_commands.command(name="d2transfer", description="[Mod] Transfer a driver to a team in Division 2.")
    @app_commands.describe(member="Driver", team="Team to transfer them to", role="Driver or Reserve (default: Driver)")
    @app_commands.choices(team=TEAM_CHOICES, role=ROLE_CHOICES)
    @mod_only()
    async def d2transfer(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        team: app_commands.Choice[str],
        role: app_commands.Choice[str] = None,
    ):
        await self._transfer(interaction, 2, member, team.value, role.value if role else "driver")

    @app_commands.command(name="d3transfer", description="[Mod] Transfer a driver to a team in Division 3 (F2).")
    @app_commands.describe(member="Driver", team="Team to transfer them to", role="Driver or Reserve (default: Driver)")
    @app_commands.choices(team=F2_TEAM_CHOICES, role=ROLE_CHOICES)
    @mod_only()
    async def d3transfer(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        team: app_commands.Choice[str],
        role: app_commands.Choice[str] = None,
    ):
        await self._transfer(interaction, 3, member, team.value, role.value if role else "driver")

    @app_commands.command(name="teamprofile", description="View a team's combined roster stats in a division.")
    @app_commands.describe(team="Team to view", division="Which division (only needed for F1 teams — F2 teams only race in Division 3)")
    @app_commands.choices(team=ALL_TEAM_CHOICES, division=DIVISION_CHOICES)
    async def teamprofile(
        self,
        interaction: discord.Interaction,
        team: app_commands.Choice[str],
        division: app_commands.Choice[int] = None,
    ):
        team_name = team.value
        div, err = resolve_division(team_name, division)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        season = await self.db.get_active_season(interaction.guild_id)
        min_season, max_season = await self.db.get_season_bounds(interaction.guild_id)
        embed = await self.build_team_embed(interaction.guild, team_name, div, season)
        view = TeamNavView(self, team_name, div, interaction.user.id, season, min_season, max_season)
        await interaction.response.send_message(embed=embed, view=view)

    async def build_team_embed(
        self, guild: discord.Guild, team_name: str, div: int, season: int
    ) -> discord.Embed:
        active_season = await self.db.get_active_season(guild.id) if guild else 0
        if season != active_season:
            # Past season: roster from that season's saved grid.
            roster = await self.db.get_team_grid_history(guild.id, season, div, team_name)
        else:
            roster = await self.db.get_team_roster(guild.id, div, team_name)

        total_points = total_wins = total_podiums = 0
        career_points_sum = 0
        lines = []
        for r in roster:
            stats = await self.db.get_driver_division_stats(guild.id, r["user_id"], season, div)
            career = await self.db.get_driver_career_totals(guild.id, r["user_id"])
            total_points += stats["points"]
            total_wins += stats["wins"]
            total_podiums += stats["podiums"]
            career_points_sum += career["points"]
            name_label = r["driver_name"] or f"<@{r['user_id']}>"
            role_tag = " *(Reserve)*" if r.get("role") == "reserve" else ""
            if r["driver_name"] is None:
                name_label = f"Unknown driver ({r['user_id']})"
            lines.append(f"{name_label}{role_tag} — {fmt_num(stats['points'])} pts")

        championships = await self.db.get_team_championship_count(guild.id, team_name, div)
        wdc_count = await self.db.get_team_wdc_count(guild.id, team_name, div)
        best_wcc, best_wcc_season = await self.db.get_team_best_wcc_record(guild.id, team_name, div)
        tp_id = await self.db.get_team_tp(guild.id, team_name)
        emoji = get_team_emoji(guild, team_name)

        embed = discord.Embed(title=f"{emoji} {team_name} — Division {div}", color=discord.Color.blue())
        embed.add_field(name="🧑‍💼 Team Principal", value=f"<@{tp_id}>" if tp_id else "None", inline=True)
        embed.add_field(name="🏆 Season Points", value=fmt_num(total_points), inline=True)
        embed.add_field(name="🥇 Wins", value=str(total_wins), inline=True)
        embed.add_field(name="🥉 Podiums", value=str(total_podiums), inline=True)
        embed.add_field(name="📈 Career Points (current roster)", value=fmt_num(career_points_sum), inline=True)
        embed.add_field(name="👑 Constructors' Championships (WCC)", value=str(championships), inline=True)
        embed.add_field(name="🏆 Total WDC", value=str(wdc_count), inline=True)
        embed.add_field(
            name="📊 Best WCC Finish",
            value=(
                f"P{best_wcc} (Season {best_wcc_season})" if best_wcc_season else f"P{best_wcc}"
            )
            if best_wcc
            else "N/A",
            inline=True
        )
        embed.add_field(name="👥 Roster", value="\n".join(lines) if lines else "*Empty*", inline=False)
        embed.set_footer(text=f"Season {season}")
        return embed

    # ---------------- Team Principals ----------------

    @app_commands.command(name="addtp", description="[Mod] Assign a Team Principal to a team.")
    @app_commands.describe(member="Who becomes Team Principal", team="Which team they'll lead")
    @app_commands.choices(team=ALL_TEAM_CHOICES)
    @mod_only()
    async def addtp(self, interaction: discord.Interaction, member: discord.Member, team: app_commands.Choice[str]):
        existing_team = await self.db.get_tp_team(interaction.guild_id, member.id)
        if existing_team:
            await interaction.response.send_message(
                f"{member.mention} is already the Team Principal of **{existing_team}**. "
                f"They need to use `/leavetp` first.",
                ephemeral=True,
            )
            return

        await self.db.assign_tp(interaction.guild_id, team.value, member.id)
        emoji = get_team_emoji(interaction.guild, team.value)
        await interaction.response.send_message(
            f"🧑‍💼 {member.mention} is now the Team Principal of {emoji} **{team.value}**."
        )

    @app_commands.command(name="leavetp", description="Step down as Team Principal of your current team.")
    async def leavetp(self, interaction: discord.Interaction):
        team = await self.db.get_tp_team(interaction.guild_id, interaction.user.id)
        if not team:
            await interaction.response.send_message(
                "You're not currently a Team Principal.", ephemeral=True
            )
            return
        await self.db.remove_tp_by_user(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(f"👋 You've stepped down as Team Principal of **{team}**.")

    @d1transfer.error
    @d2transfer.error
    @d3transfer.error
    @addtp.error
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
    await bot.add_cog(Divisions(bot))
