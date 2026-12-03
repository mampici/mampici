import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import get_team_emoji


def money(amount: int) -> str:
    return f"${amount:,}"


def chunk_lines(lines: list, limit: int = 1000) -> list:
    """Split lines into chunks that fit an embed field."""
    chunks, current = [], ""
    for line in lines:
        addition = line if not current else "\n" + line
        if len(current) + len(addition) > limit:
            if current:
                chunks.append(current)
            current = line
        else:
            current += addition
    if current:
        chunks.append(current)
    return chunks or [""]


DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]


class TeamEconomy(commands.Cog):
    """Per-team weekly funding, running costs, salaries and fines."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def setcosts_team_ac(self, interaction: discord.Interaction, current: str):
        division = getattr(interaction.namespace, "division", None)
        division = getattr(division, "value", division)
        if not division:
            return []
        rows = await self.db.get_team_leaderboard(interaction.guild_id, division, limit=25)
        current = (current or "").lower()
        return [
            app_commands.Choice(name=name, value=name)
            for name, _balance in rows
            if current in name.lower()
        ][:25]

    @app_commands.command(name="setcosts", description="[Mod] Set a team's weekly funding and running costs.")
    @app_commands.describe(
        division="Division of the team",
        team="Team to configure",
        funding="Weekly money the team RECEIVES (optional)",
        running="Weekly running cost the team PAYS (optional)",
        reserve="Weekly cost per reserve driver the team PAYS (optional)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @app_commands.autocomplete(team=setcosts_team_ac)
    @mod_only()
    async def setcosts(
        self, interaction: discord.Interaction,
        division: app_commands.Choice[int],
        team: str,
        funding: int = None,
        running: int = None,
        reserve: int = None,
    ):
        team_row = await self.db.get_team(interaction.guild_id, team, division.value)
        if not team_row:
            await interaction.response.send_message(
                f"**{team}** doesn't exist in Division {division.value}.", ephemeral=True
            )
            return
        if all(v is None for v in (funding, running, reserve)):
            await interaction.response.send_message("Give at least one of funding / running / reserve.", ephemeral=True)
            return
        if any(v is not None and v < 0 for v in (funding, running, reserve)):
            await interaction.response.send_message("Values can't be negative.", ephemeral=True)
            return
        fin = await self.db.set_team_finance(
            interaction.guild_id, division.value, team_row["name"],
            weekly_funding=funding, weekly_running=running, weekly_reserve=reserve,
        )
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"D{division.value} {team_row['name']} finance set: funding={fin['weekly_funding']} "
            f"running={fin['weekly_running']} reserve={fin['weekly_reserve']}",
        )
        emoji = get_team_emoji(interaction.guild, team_row["name"])
        await interaction.response.send_message(
            f"✅ {emoji} **{team_row['name']}** (Division {division.value}) updated:\n"
            f"💵 Gets: {money(fin['weekly_funding'])}/week\n"
            f"🏟️ Running cost: {money(fin['weekly_running'])}/week\n"
            f"🧍 Per reserve: {money(fin['weekly_reserve'])}/week\n"
            f"All applied in `/runningcosts` every Monday."
        )

    @app_commands.command(name="runningcosts", description="[Mod] Monday run: pay funding, costs + salaries. Omit division = all.")
    @app_commands.describe(division="Division to run (omit to run every division at once)")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def runningcosts(self, interaction: discord.Interaction, division: app_commands.Choice[int] = None):
        await interaction.response.defer()
        guild_id = interaction.guild_id
        divisions = [division.value] if division else [1, 2, 3]
        embed = discord.Embed(
            title="🏟️ Weekly funding + costs + salaries",
            color=discord.Color.blurple(),
        )
        ran_any = False
        for div in divisions:
            fin_results = await self.db.pay_team_weekly_finance(guild_id, div)
            salaries = await self.db.pay_weekly_salaries(guild_id, div)
            if not fin_results and not salaries:
                continue
            team_wages = {}
            for team, _name, _uid, sal, _tb, _dc in salaries:
                team_wages[team] = team_wages.get(team, 0) + sal
            lines = []
            for name, funding, costs, reserves, balance in sorted(
                fin_results, key=lambda r: r[4]
            ):
                wages = team_wages.get(name, 0)
                if funding == 0 and costs == 0 and wages == 0:
                    continue
                ran_any = True
                emoji = get_team_emoji(interaction.guild, name)
                net = funding - costs - wages
                sign = "+" if net >= 0 else "−"
                lines.append(
                    f"{emoji} **{name}** — {money(funding)} in, {money(costs)} costs"
                    + (f" ({reserves} reserve{'s' if reserves != 1 else ''})" if reserves else "")
                    + f", {money(wages)} wages = {sign}{money(abs(net))} → {money(balance)}"
                )
            if salaries:
                ran_any = True
            if not lines and not salaries:
                continue
            div_out = sum(r[2] for r in fin_results) + sum(s for _t, _n, _u, s, _tb, _dc in salaries)
            div_in = sum(r[1] for r in fin_results)
            if div_in or div_out:
                await self.db.log_economy(
                    guild_id, None, "team_costs",
                    f"Weekly funding + costs + salaries run for Division {div} (net {div_in - div_out})",
                    div_in - div_out,
                )
            value = "\n".join(lines) or "*Nothing configured for this division.*"
            for chunk in chunk_lines(value.split("\n")):
                embed.add_field(name=f"Division {div}", value=chunk, inline=False)
        if not ran_any:
            embed.description = "*Nothing to run — no funding, costs or contracts set anywhere.*"
        embed.set_footer(text="Negative balance = debt. Set per-team money with /setcosts.")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="economycosts", description="View what each team gets and pays weekly, per division.")
    @app_commands.describe(division="Division to view")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def economycosts(self, interaction: discord.Interaction, division: app_commands.Choice[int]):
        guild_id = interaction.guild_id
        div = division.value
        fin_rows = {r["team_name"]: r for r in await self.db.list_team_finance(guild_id, div)}
        teams = await self.db.list_teams(guild_id, div)
        contracts = await self.db.list_division_contracts(guild_id, div)
        wages = {}
        for c in contracts:
            t = c["team_name"]
            wages[t] = wages.get(t, 0) + (c["weekly_salary"] or 0)
        lines = []
        for t in teams:
            name = t["name"]
            fin = fin_rows.get(
                name, {"weekly_funding": 0, "weekly_running": 0, "weekly_reserve": 0}
            )
            team_wages = wages.get(name, 0)
            emoji = get_team_emoji(interaction.guild, name)
            net = fin["weekly_funding"] - fin["weekly_running"] - team_wages
            lines.append(
                f"{emoji} **{name}** — gets {money(fin['weekly_funding'])}, "
                f"pays {money(fin['weekly_running'])}, wages {money(team_wages)}, "
                f"net {money(net)}/wk"
            )
        embed = discord.Embed(
            title=f"🏟️ Division {div} — weekly team money",
            color=discord.Color.blurple(),
        )
        for chunk in chunk_lines(lines):
            embed.add_field(name="Per team", value=chunk, inline=False)
        embed.set_footer(text="Set with /setcosts • applied every Monday with /runningcosts")
        await interaction.response.send_message(embed=embed)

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


async def setup(bot: commands.Bot):
    await bot.add_cog(TeamEconomy(bot))
