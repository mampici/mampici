import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import get_team_emoji


def money(amount: int) -> str:
    return f"${amount:,}"


REPAIR_CHOICES = [
    app_commands.Choice(name="Minor", value="minor"),
    app_commands.Choice(name="Major", value="major"),
    app_commands.Choice(name="Severe", value="severe"),
]

DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]


class TeamEconomy(commands.Cog):
    """Team running costs, repairs, FIA fines and the season-end luxury fee."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @app_commands.command(name="economycosts", description="View running costs, repairs and luxury fee per division.")
    async def economycosts(self, interaction: discord.Interaction):
        embed = discord.Embed(title="🏗️ Team economy costs", color=discord.Color.blurple())
        for div in (1, 2, 3):
            c = await self.db.get_team_costs(interaction.guild_id, div)
            value = (
                f"Weekly running: {money(c['weekly_running'])}\n"
                f"Per reserve: {money(c['weekly_reserve'])}/week\n"
                f"Repairs: minor {money(c['repair_minor'])} / major {money(c['repair_major'])} / severe {money(c['repair_severe'])}\n"
                f"Luxury fee: {c['luxury_rate']:.0%} above {money(c['luxury_threshold'])}"
            )
            embed.add_field(name=f"Division {div}", value=value, inline=True)
        embed.set_footer(text="Mods: /payrunningcosts weekly • /repair after crashes • /fine for penalties • /applyluxuryfee at season end")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="payrunningcosts", description="[Mod] Deduct one week of running + reserve costs for a division.")
    @app_commands.describe(division="Division to bill")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def payrunningcosts(self, interaction: discord.Interaction, division: app_commands.Choice[int]):
        await interaction.response.defer()
        results = await self.db.pay_team_weekly_costs(interaction.guild_id, division.value)
        salaries = await self.db.pay_weekly_salaries(interaction.guild_id, division.value)
        team_salary = {}
        for team, _name, _uid, sal, _tb, _dc in salaries:
            team_salary[team] = team_salary.get(team, 0) + sal
        lines = []
        for name, amount, reserves, balance in sorted(results, key=lambda r: r[3]):
            emoji = get_team_emoji(interaction.guild, name)
            sal = team_salary.get(name, 0)
            total = amount + sal
            lines.append(
                f"{emoji} **{name}** — {money(amount)} costs + {money(sal)} wages "
                f"({reserves} reserve{'s' if reserves != 1 else ''}) = {money(total)} → {money(balance)}"
            )
        total_out = sum(r[1] for r in results) + sum(s for _t, _n, _u, s, _tb, _dc in salaries)
        await self.db.log_economy(
            interaction.guild_id, None, "team_costs",
            f"Weekly costs + salaries billed for Division {division.value}", -total_out,
        )
        embed = discord.Embed(
            title=f"🏗️ Weekly costs + salaries billed — Division {division.value}",
            description="\n".join(lines) or "*No teams*",
            color=discord.Color.blurple(),
        )
        embed.set_footer(text="Negative balance = debt. Teams must recover it through results and funding.")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="repair", description="[Mod] Charge a team for repairs.")
    @app_commands.describe(division="Division of the team", team="Team to bill", severity="Repair severity")
    @app_commands.choices(division=DIVISION_CHOICES, severity=REPAIR_CHOICES)
    @mod_only()
    async def repair(self, interaction: discord.Interaction, division: app_commands.Choice[int], team: str, severity: app_commands.Choice[str]):
        costs = await self.db.get_team_costs(interaction.guild_id, division.value)
        amount = costs[f"repair_{severity.value}"]
        team_row = await self.db.get_team(interaction.guild_id, team, division.value)
        if not team_row:
            await interaction.response.send_message(f"**{team}** doesn't exist in Division {division.value}.", ephemeral=True)
            return
        new_balance = await self.db.change_team_balance(interaction.guild_id, team, division.value, -amount)
        emoji = get_team_emoji(interaction.guild, team)
        await self.db.log_economy(
            interaction.guild_id, None, "team_repair",
            f"{severity.value.capitalize()} repair for {team} (D{division.value})", -amount,
        )
        await interaction.response.send_message(
            f"🔧 {emoji} **{team}** charged {money(amount)} for a **{severity.value}** repair. "
            f"New balance: {money(new_balance)}."
        )

    @app_commands.command(name="fine", description="[Mod] Fine a team (FIA penalty, at-fault DNF, etc).")
    @app_commands.describe(division="Division of the team", team="Team to fine", amount="Fine amount", reason="Why")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def fine(self, interaction: discord.Interaction, division: app_commands.Choice[int], team: str, amount: int, reason: str = ""):
        team_row = await self.db.get_team(interaction.guild_id, team, division.value)
        if not team_row:
            await interaction.response.send_message(f"**{team}** doesn't exist in Division {division.value}.", ephemeral=True)
            return
        if amount <= 0:
            await interaction.response.send_message("Fine must be positive. Use `/addteammoney` to give money back.", ephemeral=True)
            return
        new_balance = await self.db.change_team_balance(interaction.guild_id, team, division.value, -amount)
        emoji = get_team_emoji(interaction.guild, team)
        await self.db.log_economy(
            interaction.guild_id, None, "team_fine",
            f"Fine for {team} (D{division.value})" + (f": {reason}" if reason else ""), -amount,
        )
        await interaction.response.send_message(
            f"⚖️ {emoji} **{team}** fined {money(amount)}"
            + (f" — {reason}" if reason else "")
            + f". New balance: {money(new_balance)}."
        )

    @app_commands.command(name="applyluxuryfee", description="[Mod] Apply the season-end luxury fee to a division.")
    @app_commands.describe(division="Division to tax")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def applyluxuryfee(self, interaction: discord.Interaction, division: app_commands.Choice[int]):
        await interaction.response.defer()
        costs = await self.db.get_team_costs(interaction.guild_id, division.value)
        results = await self.db.apply_luxury_fee(interaction.guild_id, division.value)
        taxed = [(n, tax, bal) for n, tax, bal in results if tax > 0]
        total = sum(tax for _, tax, _ in taxed)
        lines = [
            f"{get_team_emoji(interaction.guild, n)} **{n}** — {money(tax)} → {money(bal)}" for n, tax, bal in taxed
        ] or "*No team exceeded the threshold.*"
        if total:
            await self.db.log_economy(
                interaction.guild_id, None, "luxury_fee",
                f"Luxury fee collected for Division {division.value}", -total,
            )
        embed = discord.Embed(
            title=f"🏦 Luxury fee — Division {division.value}",
            description="\n".join(lines),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Rate: {costs['luxury_rate']:.0%} above {money(costs['luxury_threshold'])} • collected: {money(total)}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="setrunningcost", description="[Mod] Set the weekly running cost for a division.")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setrunningcost(self, interaction: discord.Interaction, division: app_commands.Choice[int], amount: int):
        await self.db.set_team_costs(interaction.guild_id, division.value, weekly_running=amount)
        await self.db.log_economy(interaction.guild_id, None, "economy_admin", f"D{division.value} weekly running cost set to {amount}")
        await interaction.response.send_message(f"✅ Division {division.value} weekly running cost set to {money(amount)}.")

    @app_commands.command(name="setreservecost", description="[Mod] Set the weekly cost per reserve driver for a division.")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setreservecost(self, interaction: discord.Interaction, division: app_commands.Choice[int], amount: int):
        await self.db.set_team_costs(interaction.guild_id, division.value, weekly_reserve=amount)
        await self.db.log_economy(interaction.guild_id, None, "economy_admin", f"D{division.value} weekly reserve cost set to {amount}")
        await interaction.response.send_message(f"✅ Division {division.value} reserve cost set to {money(amount)} per reserve per week.")

    @app_commands.command(name="setrepaircost", description="[Mod] Set a repair cost for a division.")
    @app_commands.choices(division=DIVISION_CHOICES, severity=REPAIR_CHOICES)
    @mod_only()
    async def setrepaircost(self, interaction: discord.Interaction, division: app_commands.Choice[int], severity: app_commands.Choice[str], amount: int):
        await self.db.set_team_costs(interaction.guild_id, division.value, **{f"repair_{severity.value}": amount})
        await self.db.log_economy(interaction.guild_id, None, "economy_admin", f"D{division.value} {severity.value} repair cost set to {amount}")
        await interaction.response.send_message(f"✅ Division {division.value} {severity.value} repair cost set to {money(amount)}.")

    @app_commands.command(name="setluxuryfee", description="[Mod] Set the season-end luxury fee for a division.")
    @app_commands.describe(division="Division", threshold="Balance above which the fee applies", rate="Percent of the excess (e.g. 10)")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setluxuryfee(self, interaction: discord.Interaction, division: app_commands.Choice[int], threshold: int, rate: float):
        if not 0 <= rate <= 100:
            await interaction.response.send_message("Rate must be between 0 and 100.", ephemeral=True)
            return
        await self.db.set_team_costs(interaction.guild_id, division.value, luxury_threshold=threshold, luxury_rate=rate / 100)
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"D{division.value} luxury fee set: {rate:g}% above {threshold}", 0,
        )
        await interaction.response.send_message(
            f"✅ Division {division.value} luxury fee set to {rate:g}% above {money(threshold)}."
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(TeamEconomy(bot))
