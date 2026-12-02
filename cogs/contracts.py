import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from cogs.divisions import get_team_emoji

RACES_PER_SEASON = 17

DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]


def money(amount: int) -> str:
    return f"${amount:,}"


class Contracts(commands.Cog):
    """Driver contracts: signing, transfers, releases, salaries."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @app_commands.command(name="sign", description="[Mod] Sign a driver: weekly salary + bonuses in one contract.")
    @app_commands.describe(
        member="Driver to sign", division="Division", team="Team signing the driver",
        salary="Weekly salary (your choice — /salaryrange shows the recommended range)",
        signing_bonus="One-off bonus paid up front at signing (default 0)",
        win_bonus="Bonus paid to the driver for a P1 finish (default 0)",
        podium_bonus="Bonus paid for a P2/P3 finish (default 0)",
        pole_bonus="Bonus paid for qualifying P1 (default 0, paid with /paybonus)",
        termination_fee="Fixed compensation if this contract is broken (default: value + remaining salary + 20%)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def sign(
        self, interaction: discord.Interaction, member: discord.Member,
        division: app_commands.Choice[int], team: str, salary: int,
        signing_bonus: int = 0, win_bonus: int = 0, podium_bonus: int = 0,
        pole_bonus: int = 0, termination_fee: int = 0,
    ):
        guild = interaction.guild
        if salary <= 0:
            await interaction.response.send_message("Salary must be positive.", ephemeral=True)
            return
        for label, amount in (
            ("Signing bonus", signing_bonus), ("Win bonus", win_bonus),
            ("Podium bonus", podium_bonus), ("Pole bonus", pole_bonus),
            ("Termination fee", termination_fee),
        ):
            if amount < 0:
                await interaction.response.send_message(f"{label} can't be negative.", ephemeral=True)
                return
        team_row = await self.db.get_team(guild.id, team, division.value)
        if not team_row:
            await interaction.response.send_message(f"**{team}** doesn't exist in Division {division.value}.", ephemeral=True)
            return
        assignment = await self.db.get_division_assignment(guild.id, member.id, division.value)
        if assignment:
            await interaction.response.send_message(
                f"{member.mention} is already signed to {assignment['team_name']} in D{division.value}. "
                f"Use `/transfer` or `/release` first.",
                ephemeral=True,
            )
            return
        await self.db.assign_division_team(guild.id, member.id, division.value, team, "driver")
        await self.db.upsert_contract(
            guild.id, member.id, division.value, salary,
            signing_bonus=signing_bonus, win_bonus=win_bonus, podium_bonus=podium_bonus,
            pole_bonus=pole_bonus, termination_fee=termination_fee,
        )
        emoji = get_team_emoji(guild, team)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Signed to {team} (D{division.value}) at {money(salary)}/week"
            f" + signing {money(signing_bonus)}, win {money(win_bonus)}, podium {money(podium_bonus)}",
            0,
        )
        sign_line = ""
        if signing_bonus > 0:
            team_balance = await self.db.change_team_balance(guild.id, team, division.value, -signing_bonus)
            driver_cash = await self.db.change_driver_cash(guild.id, member.id, signing_bonus)
            sign_line = (
                f"\n💰 Signing bonus **{money(signing_bonus)}** paid up front — "
                f"{team}: {money(team_balance)} • {member.display_name}: {money(driver_cash)}"
            )
        terms = (
            f"🏆 Win bonus: {money(win_bonus)} • 🥈 Podium: {money(podium_bonus)} • "
            f"⏱️ Pole: {money(pole_bonus)}\n"
            f"📄 Termination fee: "
            + (money(termination_fee) if termination_fee > 0 else "not set (value + remaining salary + 20%)")
        )
        worth = await self.db.get_driver_worth(guild.id, member.id, division.value) or 0
        lo, hi = await self.db.salary_range(guild.id, worth)
        await interaction.response.send_message(
            f"✍️ {emoji} **{member.mention}** signed for **{team}** (D{division.value}) at "
            f"**{money(salary)}/week** ({money(salary * RACES_PER_SEASON)} per season).{sign_line}\n"
            f"{terms}\n"
            f"Recommended salary range: {f'{money(lo)}–{money(hi)}/week' if worth else 'no value on file'}"
            + ("" if not worth or lo <= salary <= hi else " ⚠️ *outside recommended range*")
        )

    @app_commands.command(name="paybonus", description="[Mod] Pay a driver a one-off bonus from their team.")
    @app_commands.describe(
        member="Driver receiving the bonus", division="Division of the team",
        amount="Bonus amount", reason="Optional reason (e.g. pole position)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def paybonus(
        self, interaction: discord.Interaction, member: discord.Member,
        division: app_commands.Choice[int], amount: int, reason: str = None,
    ):
        guild = interaction.guild
        if amount <= 0:
            await interaction.response.send_message("Amount must be positive.", ephemeral=True)
            return
        assignment = await self.db.get_division_assignment(guild.id, member.id, division.value)
        if not assignment:
            await interaction.response.send_message(
                f"{member.mention} isn't signed in Division {division.value}.", ephemeral=True
            )
            return
        team = assignment["team_name"]
        team_balance = await self.db.change_team_balance(guild.id, team, division.value, -amount)
        driver_cash = await self.db.change_driver_cash(guild.id, member.id, amount)
        label = f" for {reason}" if reason else ""
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Bonus {money(amount)} paid by {team} (D{division.value}){label}", amount,
        )
        emoji = get_team_emoji(guild, team)
        await interaction.response.send_message(
            f"💰 {emoji} **{member.mention}** receives a **{money(amount)}** bonus from **{team}**"
            f"{label}.\n"
            f"🏟️ {team}: {money(team_balance)} • 👤 {member.display_name}: {money(driver_cash)}"
        )

    @app_commands.command(name="transfer", description="[Mod] Transfer a signed driver to another team for a fee.")
    @app_commands.describe(
        member="Driver to transfer", division="Division", new_team="Team buying the driver",
        fee="Transfer fee (default: driver's market value, paid to the old team)",
        salary="New weekly salary (keep current if empty)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def transfer(
        self, interaction: discord.Interaction, member: discord.Member,
        division: app_commands.Choice[int], new_team: str, fee: int = None,
        salary: int = None,
    ):
        guild = interaction.guild
        assignment = await self.db.get_division_assignment(guild.id, member.id, division.value)
        if not assignment:
            await interaction.response.send_message(
                f"{member.mention} isn't signed in Division {division.value}.", ephemeral=True
            )
            return
        old_team = assignment["team_name"]
        if old_team.lower() == new_team.lower():
            await interaction.response.send_message("Driver is already on that team.", ephemeral=True)
            return
        buyer = await self.db.get_team(guild.id, new_team, division.value)
        if not buyer:
            await interaction.response.send_message(f"**{new_team}** doesn't exist in Division {division.value}.", ephemeral=True)
            return
        worth = await self.db.get_driver_worth(guild.id, member.id, division.value) or 0
        fee = fee if fee is not None else worth
        if fee:
            buyer_balance = await self.db.change_team_balance(guild.id, new_team, division.value, -fee)
            old_balance = await self.db.change_team_balance(guild.id, old_team, division.value, fee)
        buyer_emoji = get_team_emoji(guild, new_team)
        old_emoji = get_team_emoji(guild, old_team)
        await self.db.assign_division_team(guild.id, member.id, division.value, new_team, assignment["role"])
        if salary is not None:
            await self.db.upsert_contract(guild.id, member.id, division.value, salary)
        new_salary = await self.db.get_weekly_salary(guild.id, member.id, division.value)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Transferred {old_team} -> {new_team} (D{division.value}) for {money(fee)}", 0,
        )
        await interaction.response.send_message(
            f"🔁 {buyer_emoji} **{member.mention}** transfers {old_emoji} **{old_team}** → **{new_team}** (D{division.value}).\n"
            f"💰 Transfer fee: **{money(fee)}** {new_team} → {old_team}"
            + (f"\n🏦 {new_team}: {money(buyer_balance)} • {old_team}: {money(old_balance)}" if fee else "")
            + f"\n✍️ Salary: **{money(new_salary)}/week**"
        )

    @app_commands.command(name="release", description="[Mod] Release a driver — termination formula applies.")
    @app_commands.describe(
        member="Driver to release", division="Division",
        paid_by="Who breaks the contract and pays the compensation",
    )
    @app_commands.choices(
        division=DIVISION_CHOICES,
        paid_by=[
            app_commands.Choice(name="Team releases driver", value="team"),
            app_commands.Choice(name="Driver quits", value="driver"),
        ],
    )
    @mod_only()
    async def release(
        self, interaction: discord.Interaction, member: discord.Member,
        division: app_commands.Choice[int], paid_by: app_commands.Choice[str] = None,
    ):
        guild = interaction.guild
        season = await self.db.get_active_season(guild.id)
        assignment = await self.db.get_division_assignment(guild.id, member.id, division.value)
        if not assignment:
            await interaction.response.send_message(
                f"{member.mention} isn't signed in Division {division.value}.", ephemeral=True
            )
            return
        team = assignment["team_name"]
        contract = await self.db.get_contract(guild.id, member.id, division.value)
        worth = await self.db.get_driver_worth(guild.id, member.id, division.value) or 0
        salary = await self.db.get_weekly_salary(guild.id, member.id, division.value)
        div_stats = await self.db.get_driver_division_stats(guild.id, member.id, season, division.value)
        races_left = max(0, RACES_PER_SEASON - int(div_stats.get("race_starts", 0) or 0))
        remaining = salary * races_left
        contract_fee = (contract.get("termination_fee") or 0) if contract else 0
        if contract_fee > 0:
            compensation = contract_fee
            breakdown = f"Contract termination fee: **{money(compensation)}**"
        else:
            compensation = int((worth + remaining) * 1.2)
            breakdown = (
                f"Breakdown: value {money(worth)} + remaining salary {money(remaining)} "
                f"({races_left} races × {money(salary)}) + 20% fee = **{money(compensation)}**"
            )
        who = paid_by.value if paid_by else "team"
        if who == "team":
            payer, receiver = f"**{team}** (team balance)", f"{member.mention} (personal cash)"
            new_team = await self.db.change_team_balance(guild.id, team, division.value, -compensation)
            new_cash = await self.db.change_driver_cash(guild.id, member.id, compensation)
            detail = f"🏦 {team}: {money(new_team)} • 👤 {member.display_name}: {money(new_cash)}"
        else:
            driver_cash = (await self.db.get_driver(guild.id, member.id)) or {}
            cash = driver_cash.get("cash", 0) if driver_cash else 0
            if cash < compensation:
                await interaction.response.send_message(
                    f"❌ {member.mention} can't afford to break the contract: needs {money(compensation)}, "
                    f"has {money(cash)}.",
                    ephemeral=True,
                )
                return
            new_cash = await self.db.change_driver_cash(guild.id, member.id, -compensation)
            new_team = await self.db.change_team_balance(guild.id, team, division.value, compensation)
            detail = f"👤 {member.display_name}: {money(new_cash)} • 🏦 {team}: {money(new_team)}"
        await self.db.delete_division_assignment(guild.id, member.id, division.value)
        await self.db.delete_contract(guild.id, member.id, division.value)
        emoji = get_team_emoji(guild, team)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Released from {team} (D{division.value}) — {who} paid {money(compensation)}", 0,
        )
        await interaction.response.send_message(
            f"📄 {emoji} **{member.mention}** released from **{team}** (D{division.value}).\n"
            f"{breakdown} paid by {payer} → {receiver}.\n{detail}"
        )

    @app_commands.command(name="setsalary", description="[Mod] Set a driver's weekly salary directly.")
    @app_commands.describe(member="Driver", division="Division", salary="New weekly salary (your choice)")
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setsalary(
        self, interaction: discord.Interaction, member: discord.Member,
        division: app_commands.Choice[int], salary: int,
    ):
        guild = interaction.guild
        if salary <= 0:
            await interaction.response.send_message("Salary must be positive.", ephemeral=True)
            return
        assignment = await self.db.get_division_assignment(guild.id, member.id, division.value)
        if not assignment:
            await interaction.response.send_message(
                f"{member.mention} isn't signed in Division {division.value}.", ephemeral=True
            )
            return
        await self.db.upsert_contract(guild.id, member.id, division.value, salary)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Salary set to {money(salary)}/week (D{division.value})", 0,
        )
        worth = await self.db.get_driver_worth(guild.id, member.id, division.value) or 0
        lo, hi = await self.db.salary_range(guild.id, worth)
        mark = "" if not worth or lo <= salary <= hi else " ⚠️ *outside recommended range*"
        await interaction.response.send_message(
            f"✅ {member.mention}'s D{division.value} salary set to **{money(salary)}/week** "
            f"({money(salary * RACES_PER_SEASON)} per season).{mark}"
        )

    @app_commands.command(name="salaryrange", description="Show the recommended weekly salary range for a driver's value.")
    @app_commands.describe(member="Driver to check", division="Division of the value", value="Or check a raw value instead of a driver")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def salaryrange(
        self, interaction: discord.Interaction,
        member: discord.Member = None, division: app_commands.Choice[int] = None, value: int = None,
    ):
        guild = interaction.guild
        cfg = await self.db.get_salary_range_config(guild.id)
        if value is not None:
            worth = value
            who = f"a driver worth {money(worth)}"
        elif member is not None:
            div = division.value if division else 1
            worth = await self.db.get_driver_worth(guild.id, member.id, div) or 0
            who = f"{member.display_name} (D{div}, value {money(worth) if worth else 'not set'})"
        else:
            await interaction.response.send_message(
                f"📋 Salary range rule: **{cfg['min_pct']:g}%–{cfg['max_pct']:g}% of driver value per week.**\n"
                f"Use with `member:` or `value:` for concrete numbers. Mods: `/setsalaryrange` to change it."
            )
            return
        lo, hi = await self.db.salary_range(guild.id, worth)
        if not worth:
            await interaction.response.send_message(
                f"⚠️ No value on file for {who} — salary unrestricted. Set their value with `/adddriverworth` first.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"💵 Recommended weekly salary for **{who}**: **{money(lo)}–{money(hi)}/week**\n"
            f"(rule: {cfg['min_pct']:g}%–{cfg['max_pct']:g}% of value • season: {money(lo * RACES_PER_SEASON)}–{money(hi * RACES_PER_SEASON)})"
        )

    @app_commands.command(name="setsalaryrange", description="[Mod] Set the salary range rule (percent of driver value per week).")
    @app_commands.describe(min_pct="Minimum percent of value per week (e.g. 0.3)", max_pct="Maximum percent of value per week (e.g. 0.6)")
    @mod_only()
    async def setsalaryrange(self, interaction: discord.Interaction, min_pct: float, max_pct: float):
        if not (0 < min_pct <= max_pct <= 100):
            await interaction.response.send_message("Need 0 < min ≤ max ≤ 100.", ephemeral=True)
            return
        cfg = await self.db.set_salary_range_config(interaction.guild_id, min_pct, max_pct)
        example_lo, example_hi = await self.db.salary_range(interaction.guild_id, 50_000_000)
        await interaction.response.send_message(
            f"✅ Salary rule set to **{cfg['min_pct']:g}%–{cfg['max_pct']:g}% of value per week**.\n"
            f"Example: a $50M driver → {money(example_lo)}–{money(example_hi)}/week."
        )

    @app_commands.command(name="contracts", description="View contracts for a division or a driver.")
    @app_commands.describe(member="Show only this driver's contracts (optional)", division="Division overview (optional)")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def contracts(
        self, interaction: discord.Interaction,
        member: discord.Member = None, division: app_commands.Choice[int] = None,
    ):
        guild = interaction.guild
        if member:
            lines = []
            for div in (1, 2, 3):
                a = await self.db.get_division_assignment(guild.id, member.id, div)
                if not a:
                    continue
                contract = await self.db.get_contract(guild.id, member.id, div) or {}
                salary = await self.db.get_weekly_salary(guild.id, member.id, div)
                worth = await self.db.get_driver_worth(guild.id, member.id, div)
                lo, hi = await self.db.salary_range(guild.id, worth or 0)
                tag = " *(Reserve)*" if a["role"] == "reserve" else ""
                rng = f" (range {money(lo)}–{money(hi)})" if worth else ""
                bonus = (
                    f"\n　 🏆 {money(contract.get('win_bonus') or 0)} • "
                    f"🥈 {money(contract.get('podium_bonus') or 0)} • "
                    f"⏱️ {money(contract.get('pole_bonus') or 0)}"
                )
                fee = contract.get("termination_fee") or 0
                term = (
                    f"\n　 📄 Termination fee: {money(fee)}"
                    if fee > 0 else "\n　 📄 Termination: formula (value + remaining + 20%)"
                )
                lines.append(
                    f"D{div}: {get_team_emoji(guild, a['team_name'])} **{a['team_name']}{tag}** — "
                    f"{money(salary)}/week{rng}{bonus}{term}"
                )
            embed = discord.Embed(
                title=f"📝 Contracts — {member.display_name}",
                description="\n".join(lines) or "*Not signed anywhere*",
                color=discord.Color.blurple(),
            )
            await interaction.response.send_message(embed=embed)
            return
        div = division.value if division else 1
        rows = await self.db.list_division_contracts(guild.id, div)
        team_totals = {}
        lines = []
        for r in rows:
            tag = " *(Res)*" if r["role"] == "reserve" else ""
            lines.append(f"{get_team_emoji(guild, r['team_name'])} **{r['driver_name'] or r['user_id']}**{tag} — {money(r['weekly_salary'])}/week")
            team_totals[r["team_name"]] = team_totals.get(r["team_name"], 0) + r["weekly_salary"]
        embed = discord.Embed(
            title=f"📝 Contracts — Division {div}",
            description="\n".join(lines[:40]) or "*No contracts*",
            color=discord.Color.blurple(),
        )
        if team_totals:
            totals = "\n".join(
                f"{get_team_emoji(guild, t)} **{t}** — {money(v)}/week" for t, v in sorted(team_totals.items(), key=lambda x: -x[1])
            )
            embed.add_field(name="Team wage bills", value=totals, inline=False)
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Contracts(bot))
