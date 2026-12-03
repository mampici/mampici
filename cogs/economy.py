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

    SETTING_CHOICES = [
        app_commands.Choice(name="Funding (team receives)", value="funding"),
        app_commands.Choice(name="Running cost (team pays)", value="running"),
        app_commands.Choice(name="Reserve cost (per reserve driver)", value="reserve"),
    ]

    async def _finance_summary(self, guild_id: int, div: int, team_name: str) -> str:
        entries = await self.db.list_team_finance_entries(guild_id, div, team_name)
        funding = [e for e in entries if e["kind"] == "funding"]
        costs = [e for e in entries if e["kind"] == "cost"]
        parts = []
        if funding:
            parts.append("\U0001F4B5 Gets: " + " \u2022 ".join(
                f"{e['label']} {money(e['weekly_amount'])}" for e in funding
            ))
        if costs:
            parts.append("\U0001F3EF\uFE0F Pays: " + " \u2022 ".join(
                f"{e['label']} {money(e['weekly_amount'])}"
                + (" per reserve" if e["per_reserve"] else "")
                for e in costs
            ))
        return "\n".join(parts) if parts else "*Nothing configured yet \u2014 team pays and receives $0.*"

    @app_commands.command(name="setcosts", description="[Mod] Add a weekly funding or cost entry for a team. Use labels to add several.")
    @app_commands.describe(
        division="Division of the team",
        team="Team to configure",
        setting="What you are setting",
        label="Name of the entry, e.g. Sponsor deal, Prize money, Travel (required for funding/cost)",
        amount="Weekly amount (leave out if removing)",
        remove="Remove this entry instead of setting it",
    )
    @app_commands.choices(division=DIVISION_CHOICES, setting=SETTING_CHOICES)
    @app_commands.autocomplete(team=setcosts_team_ac)
    @mod_only()
    async def setcosts(
        self, interaction: discord.Interaction,
        division: app_commands.Choice[int],
        team: str,
        setting: app_commands.Choice[str],
        label: str = None,
        amount: int = None,
        remove: bool = False,
    ):
        team_row = await self.db.get_team(interaction.guild_id, team, division.value)
        if not team_row:
            await interaction.response.send_message(
                f"**{team}** doesn't exist in Division {division.value}.", ephemeral=True
            )
            return
        kind = "funding" if setting.value == "funding" else "cost"
        emoji = get_team_emoji(interaction.guild, team_row["name"])
        if setting.value == "reserve":
            kind = "cost"
            label = "Reserve drivers"
        elif label:
            label = label.strip()[:60]
        else:
            await interaction.response.send_message(
                "Give the entry a name (label), e.g. `Sponsor deal`, `Prize money`, `Travel`.",
                ephemeral=True,
            )
            return
        if remove:
            removed = await self.db.remove_team_finance_entry(
                interaction.guild_id, division.value, team_row["name"], kind, label
            )
            if not removed:
                await interaction.response.send_message(
                    f"No **{label}** entry found for {emoji} **{team_row['name']}**.", ephemeral=True
                )
                return
            await self.db.log_economy(
                interaction.guild_id, None, "economy_admin",
                f"D{division.value} {team_row['name']} removed {kind} '{label}'",
            )
            summary = await self._finance_summary(interaction.guild_id, division.value, team_row["name"])
            await interaction.response.send_message(
                f"\U0001F5D1\uFE0F {emoji} **{team_row['name']}** \u2014 removed **{label}**.\n{summary}"
            )
            return
        if amount is None:
            await interaction.response.send_message("Give an amount, or set remove:True to delete an entry.", ephemeral=True)
            return
        if amount < 0:
            await interaction.response.send_message("Amount can't be negative.", ephemeral=True)
            return
        await self.db.set_team_finance_entry(
            interaction.guild_id, division.value, team_row["name"],
            kind, label, amount, per_reserve=(setting.value == "reserve"),
        )
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"D{division.value} {team_row['name']} set {kind} '{label}' = {amount}/week",
        )
        summary = await self._finance_summary(interaction.guild_id, division.value, team_row["name"])
        await interaction.response.send_message(
            f"\u2705 {emoji} **{team_row['name']}** (Division {division.value}) \u2014 **{label}** = {money(amount)}/week\n{summary}\n"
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
        entries = await self.db.list_team_finance_entries(guild_id, div)
        by_team = {}
        for e in entries:
            by_team.setdefault(e["team_name"].lower(), []).append(e)
        teams = await self.db.list_teams(guild_id, div)
        contracts = await self.db.list_division_contracts(guild_id, div)
        wages = {}
        for c in contracts:
            wages[c["team_name"]] = wages.get(c["team_name"], 0) + (c["weekly_salary"] or 0)
        lines = []
        for t in teams:
            name = t["name"]
            rows = by_team.get(name.lower(), [])
            funding = [e for e in rows if e["kind"] == "funding"]
            costs = [e for e in rows if e["kind"] == "cost"]
            team_wages = wages.get(name, 0)
            if not funding and not costs and team_wages == 0:
                lines.append(f"{get_team_emoji(interaction.guild, name)} **{name}** \u2014 nothing set, $0 in / $0 out")
                continue
            f_total = sum(e["weekly_amount"] for e in funding)
            c_total = sum(e["weekly_amount"] for e in costs)
            net = f_total - c_total - team_wages
            lines.append(f"{get_team_emoji(interaction.guild, name)} **{name}** \u2014 net {money(net)}/wk")
            if funding:
                lines.append("> \U0001F4B5 Gets: " + " \u2022 ".join(
                    f"{e['label']} {money(e['weekly_amount'])}" for e in funding
                ))
            if costs:
                lines.append("> \U0001F3EF\uFE0F Pays: " + " \u2022 ".join(
                    f"{e['label']} {money(e['weekly_amount'])}"
                    + (" per reserve" if e["per_reserve"] else "")
                    for e in costs
                ))
            if team_wages:
                lines.append(f"> \U0001F4B8 Wages: {money(team_wages)}")
        embed = discord.Embed(
            title=f"\U0001F3EF\uFE0F Division {div} \u2014 weekly team money",
            color=discord.Color.blurple(),
        )
        for chunk in chunk_lines(lines):
            embed.add_field(name="Per team", value=chunk, inline=False)
        embed.set_footer(text="Set with /setcosts \u2022 applied every Monday with /runningcosts")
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
