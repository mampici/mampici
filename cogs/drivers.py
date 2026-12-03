import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import fmt_num, get_team_emoji



DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]
def format_money(amount: int) -> str:
    return f"${amount:,}"


class DivisionButton(discord.ui.Button):
    def __init__(self, parent_view: "ProfileNavView", target_division: int):
        style = (
            discord.ButtonStyle.success
            if target_division == parent_view.division
            else discord.ButtonStyle.secondary
        )
        super().__init__(label=f"D{target_division}", style=style, row=0)
        self.parent_view = parent_view
        self.target_division = target_division

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.parent_view.viewer_id:
            await interaction.response.send_message(
                "Only the person who ran this command can navigate divisions.", ephemeral=True
            )
            return
        self.parent_view.division = self.target_division
        embed = await self.parent_view.cog.build_driver_embed(
            interaction.guild, self.parent_view.driver, self.parent_view.season, self.target_division
        )
        self.parent_view.refresh_buttons()
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class SeasonButton(discord.ui.Button):
    def __init__(self, parent_view: "ProfileNavView", target_season: int, label: str):
        super().__init__(label=label, style=discord.ButtonStyle.primary, row=1)
        self.parent_view = parent_view
        self.target_season = target_season

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.parent_view.viewer_id:
            await interaction.response.send_message(
                "Only the person who ran this command can navigate seasons.", ephemeral=True
            )
            return
        self.parent_view.season = self.target_season
        embed = await self.parent_view.cog.build_driver_embed(
            interaction.guild, self.parent_view.driver, self.target_season, self.parent_view.division
        )
        self.parent_view.refresh_buttons()
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class ProfileNavView(discord.ui.View):
    def __init__(self, cog, driver, viewer_id, season, division, min_season, max_season):
        super().__init__(timeout=120)
        self.cog = cog
        self.driver = driver
        self.viewer_id = viewer_id
        self.season = season
        self.division = division
        self.min_season = min_season
        self.max_season = max_season
        self.refresh_buttons()

    def refresh_buttons(self):
        self.clear_items()
        for div in (1, 2, 3):
            self.add_item(DivisionButton(self, div))
        if self.season > self.min_season:
            self.add_item(SeasonButton(self, self.season - 1, "◀ Previous Season"))
        if self.season < self.max_season:
            self.add_item(SeasonButton(self, self.season + 1, "Next Season ▶"))


class Drivers(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def build_driver_embed(
        self, guild: discord.Guild, driver: dict, season: int, division: int = 1
    ) -> discord.Embed:
        member = guild.get_member(driver["user_id"]) if guild else None
        assignments = {}
        active_season = await self.db.get_active_season(guild.id) if guild else 0
        if season != active_season:
            # Past season: show the team from that season's saved grid.
            hist = {
                r["division"]: {"team_name": r["team_name"], "role": r["role"]}
                for r in await self.db.get_driver_grid_history(guild.id, driver["user_id"], season)
            }
            for div in (1, 2, 3):
                assignments[div] = hist.get(div) or await self.db.get_division_assignment(guild.id, driver["user_id"], div)
        else:
            for div in (1, 2, 3):
                assignments[div] = await self.db.get_division_assignment(guild.id, driver["user_id"], div)

        def team_label(div):
            a = assignments[div]
            if not a:
                return "Not signed"
            tag = " *(Reserve)*" if a["role"] == "reserve" else ""
            return f"{get_team_emoji(guild, a['team_name'])} {a['team_name']}{tag}"

        worth_lines = []
        for div in (1, 2, 3):
            a = assignments[div]
            if a:
                team_row = await self.db.get_team(guild.id, a["team_name"], div)
                if team_row:
                    worth_lines.append(f"D{div}: {format_money(team_row['balance'])}")

        stats = await self.db.get_driver_season_stats(guild.id, driver["user_id"], season)
        div_stats = await self.db.get_driver_division_stats(guild.id, driver["user_id"], season, division)
        career = await self.db.get_driver_career_totals(guild.id, driver["user_id"])

        embed = discord.Embed(title=f"🏎️ {driver['driver_name']}", color=discord.Color.blue())
        if member:
            embed.set_thumbnail(url=member.display_avatar.url)

        embed.add_field(name="🏁 Division 1 Team", value=team_label(1), inline=True)
        embed.add_field(name="🏁 Division 2 Team", value=team_label(2), inline=True)
        embed.add_field(name="🏁 Division 3 Team", value=team_label(3), inline=True)
        embed.add_field(
            name="🔢 Number", value=f"#{driver['number']}" if driver["number"] else "N/A", inline=True
        )

        embed.add_field(name="🏆 Points", value=fmt_num(div_stats["points"]), inline=True)
        embed.add_field(name="🥇 Wins", value=str(div_stats["wins"]), inline=True)
        embed.add_field(name="🥉 Podiums", value=str(div_stats["podiums"]), inline=True)

        embed.add_field(name="🎯 Poles", value=str(div_stats["poles"]), inline=True)
        embed.add_field(name="🚦 Race Starts", value=str(div_stats["race_starts"]), inline=True)
        embed.add_field(
            name="📊 Best WDC Finish",
            value=(
                f"P{driver['best_wdc_finish']}"
                + (
                    f" (Season {driver['best_wdc_season']}, Division {driver['best_wdc_division']})"
                    if driver.get("best_wdc_season")
                    else ""
                )
                if driver.get("best_wdc_finish")
                else "N/A"
            ),
            inline=True,
        )

        embed.add_field(name="⚠️ Penalty Points", value=str(stats["penalty_points"]), inline=True)
        embed.add_field(
            name="🚫 Bans",
            value=(
                f"Qualifying: {stats['qualifying_bans_active']} active, {stats['qualifying_bans_suspended']} suspended\n"
                f"Race: {stats['race_bans_active']} active, {stats['race_bans_suspended']} suspended"
            ),
            inline=True,
        )
        embed.add_field(name="👑 Championships (career)", value=str(career["championships"]), inline=True)

        licence = await self.db.get_licence(guild.id, driver["user_id"], season)
        if licence:
            lic_value = "🏅 Exempt" if licence["exempt"] else {
                "valid": "✅ Valid",
                "pending": "🟡 Pending",
                "insufficient": "🔴 Insufficient funds",
                "expired": "⛔ Expired",
            }.get(licence["status"], licence["status"])
        else:
            lic_value = "Not issued"
        embed.add_field(name="🪪 Super Licence", value=lic_value, inline=True)

        if assignments.get(division):
            div_worth = await self.db.get_driver_worth(guild.id, driver["user_id"], division)
            if div_worth is not None:
                embed.add_field(name="💰 Personal Worth", value=format_money(div_worth), inline=True)
        embed.add_field(
            name="🏦 Team Worth",
            value="\n".join(worth_lines) if worth_lines else "No team",
            inline=True,
        )

        if driver.get("comment"):
            embed.add_field(name="💬 Comment", value=driver["comment"], inline=False)

        footer = f"Season {season} • Division {division}"
        if member:
            footer = f"Discord: {member.display_name} • {footer}"
        embed.set_footer(text=footer)

        return embed

    @app_commands.command(name="driverprofile", description="Show a driver's profile.")
    @app_commands.describe(member="The driver to look up")
    async def driverprofile(self, interaction: discord.Interaction, member: discord.Member):
        driver = await self.db.get_driver(interaction.guild_id, member.id)
        if not driver or not driver.get("driver_name"):
            await interaction.response.send_message(
                f"{member.mention} doesn't have a driver profile yet. Set one first with `/setdriver`.",
                ephemeral=True,
            )
            return

        season = await self.db.get_active_season(interaction.guild_id)
        min_season, max_season = await self.db.get_season_bounds(interaction.guild_id)
        embed = await self.build_driver_embed(interaction.guild, driver, season, division=1)
        view = ProfileNavView(self, driver, interaction.user.id, season, 1, min_season, max_season)
        await interaction.response.send_message(embed=embed, view=view)

    @app_commands.command(name="setdriver", description="[Mod] Create or update a member's driver profile.")
    @app_commands.describe(
        member="The member this profile belongs to",
        driver_name="Driver name",
        number="Car number",
    )
    @mod_only()
    async def setdriver(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        driver_name: str = None,
        number: str = None,
    ):
        fields = {}
        if driver_name is not None:
            fields["driver_name"] = driver_name
        if number is not None:
            fields["number"] = number

        if not fields:
            await interaction.response.send_message(
                "Provide at least one field to set (driver_name or number).", ephemeral=True
            )
            return

        await self.db.upsert_driver(interaction.guild_id, member.id, **fields)
        await interaction.response.send_message(
            f"✅ Updated driver profile for {member.mention}. "
            f"(Team is set via `/chooseteam` or `/d1transfer`/`/d2transfer`, not here.)"
        )

    @app_commands.command(name="deletedriver", description="[Mod] Permanently delete a driver's profile and all their stats.")
    @app_commands.describe(member="Driver to delete")
    @mod_only()
    async def deletedriver(self, interaction: discord.Interaction, member: discord.Member):
        driver = await self.db.get_driver(interaction.guild_id, member.id)
        if not driver:
            await interaction.response.send_message(
                f"{member.mention} doesn't have a driver profile.", ephemeral=True
            )
            return
        name = driver.get("driver_name") or member.display_name
        await self.db.delete_driver(interaction.guild_id, member.id)
        await interaction.response.send_message(f"🗑️ Deleted driver profile for **{name}**.")

    @app_commands.command(
        name="addpenaltypoints", description="[Mod] Add penalty points to a driver for the current season."
    )
    @app_commands.describe(member="Member to penalize", points="Points to add")
    @mod_only()
    async def addpenaltypoints(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        points: app_commands.Range[int, 1],
    ):
        season = await self.db.get_active_season(interaction.guild_id)
        new_total = await self.db.bump_driver_stat(interaction.guild_id, member.id, season, "penalty_points", points)
        await interaction.response.send_message(
            f"⚠️ Added {points} penalty point(s) to {member.mention} (Season {season}). Total: **{new_total}**"
        )

    @app_commands.command(
        name="removepenaltypoints",
        description="[Mod] Remove penalty points from a driver for the current season.",
    )
    @app_commands.describe(member="Member to update", points="Points to remove")
    @mod_only()
    async def removepenaltypoints(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        points: app_commands.Range[int, 1],
    ):
        season = await self.db.get_active_season(interaction.guild_id)
        new_total = await self.db.bump_driver_stat(interaction.guild_id, member.id, season, "penalty_points", -points)
        await interaction.response.send_message(
            f"✅ Removed {points} penalty point(s) from {member.mention} (Season {season}). Total: **{new_total}**"
        )
    @app_commands.command(name="adddriverworth", description="[Mod] Add to a driver's worth in a division.")
    @app_commands.describe(
        member="Driver to update", division="Division the worth applies to",
        amount="Amount to add", reason="Optional reason (e.g. race win, sponsorship)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def adddriverworth(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        division: app_commands.Choice[int],
        amount: app_commands.Range[int, 1],
        reason: str = None,
    ):
        new_worth = await self.db.change_division_worth(interaction.guild_id, member.id, division.value, amount)
        reason_text = f"\n\U0001F4DD *{reason}*" if reason else ""
        await interaction.response.send_message(
            f"\U0001F4B5 Added **{format_money(amount)}** to {member.mention}'s D{division.value} worth.{reason_text}\n"
            f"New D{division.value} worth: **{format_money(new_worth)}**"
        )

    @app_commands.command(name="removedriverworth", description="[Mod] Remove from a driver's worth in a division.")
    @app_commands.describe(
        member="Driver to update", division="Division the worth applies to",
        amount="Amount to remove", reason="Optional reason (e.g. fine, penalty)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def removedriverworth(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        division: app_commands.Choice[int],
        amount: app_commands.Range[int, 1],
        reason: str = None,
    ):
        new_worth = await self.db.change_division_worth(interaction.guild_id, member.id, division.value, -amount)
        reason_text = f"\n\U0001F4DD *{reason}*" if reason else ""
        await interaction.response.send_message(
            f"\U0001F4B8 Removed **{format_money(amount)}** from {member.mention}'s D{division.value} worth.{reason_text}\n"
            f"New D{division.value} worth: **{format_money(new_worth)}**"
        )

    @setdriver.error
    @deletedriver.error
    @addpenaltypoints.error
    @removepenaltypoints.error
    @adddriverworth.error
    @removedriverworth.error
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
    await bot.add_cog(Drivers(bot))
