import discord
from discord import app_commands, ui
from discord.ext import commands

from permissions import is_mod, mod_only
from cogs.divisions import get_team_emoji

RACES_PER_SEASON = 17
OFFER_TIMEOUT = 60 * 60 * 48

DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]


def money(amount: int) -> str:
    return f"${amount:,}"


class ContractOfferView(ui.View):
    def __init__(self, cog, offer: dict):
        super().__init__(timeout=OFFER_TIMEOUT)
        self.cog = cog
        self.offer = offer
        self.done = False
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.offer["driver"].id or is_mod(interaction.user):
            return True
        await interaction.response.send_message(
            "This contract is for " + self.offer["driver"].mention + " to decide.", ephemeral=True
        )
        return False

    def terms_text(self) -> str:
        o = self.offer
        weekly = o["salary"] // RACES_PER_SEASON
        role = "Reserve" if o.get("role") == "reserve" else "Driver"
        return (
            f"**Team:** {o['team']}\n"
            f"**Division:** D{o['division']}\n"
            f"**Driver:** {o['driver'].mention}\n"
            f"**Role:** {role}\n"
            f"**Duration:** {o['duration']} season(s) ({o['duration'] * RACES_PER_SEASON} races)\n"
            f"**Annual salary:** {money(o['salary'])} (paid weekly — {money(weekly)}/race week)\n"
            f"**Signing bonus:** {money(o['signing_bonus'])}\n"
            f"**Win bonus:** {money(o['win_bonus'])}\n"
            f"**Podium bonus:** {money(o['podium_bonus'])}\n"
            f"**Pole bonus:** {money(o['pole_bonus'])}\n"
            f"**Termination fee:** "
            + (money(o["termination_fee"]) if o["termination_fee"] > 0 else "not set (value + remaining salary + 20%)")
            + (f"\n**Clauses:** {o['clauses']}" if o.get("clauses") else "")
        )

    async def _finish(self, interaction: discord.Interaction, text: str, color: discord.Color):
        self.done = True
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title=f"📄 Division {self.offer['division']} Contract — {self.offer['team']}",
            description=text,
            color=color,
        )
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    @ui.button(label="Accept", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, button: ui.Button):
        o = self.offer
        guild = interaction.guild
        assignment = await self.cog.db.get_division_assignment(guild.id, o["driver"].id, o["division"])
        if assignment and assignment["team_name"].lower() != o["team"].lower():
            await self._finish(
                interaction,
                f"❌ Void — {o['driver'].mention} is still signed for **{assignment['team_name']}**. "
                f"Use `/transfer` or `/release` first.",
                discord.Color.red(),
            )
            return
        role = o.get("role") or "driver"
        await self.cog.db.assign_division_team(guild.id, o["driver"].id, o["division"], o["team"], role)
        await self.cog.db.upsert_contract(
            guild.id, o["driver"].id, o["division"], o["salary"] // RACES_PER_SEASON,
            signing_bonus=o["signing_bonus"], win_bonus=o["win_bonus"],
            podium_bonus=o["podium_bonus"], pole_bonus=o["pole_bonus"],
            termination_fee=o["termination_fee"], duration=o["duration"],
            clauses=o.get("clauses"),
        )
        pay_line = ""
        if o["signing_bonus"] > 0:
            team_balance = await self.cog.db.change_team_balance(guild.id, o["team"], o["division"], -o["signing_bonus"])
            driver_cash = await self.cog.db.change_driver_cash(guild.id, o["driver"].id, o["signing_bonus"])
            pay_line = (
                f"\n💰 Signing bonus **{money(o['signing_bonus'])}** paid — "
                f"{o['team']}: {money(team_balance)} • {o['driver'].display_name}: {money(driver_cash)}"
            )
        await self.cog.db.log_economy(
            guild.id, o["driver"].id, "contract",
            f"Signed for {o['team']} (D{o['division']}): {money(o['salary'])}/season "
            f"x{o['duration']}, signing {money(o['signing_bonus'])}, "
            f"win {money(o['win_bonus'])}, podium {money(o['podium_bonus'])}, pole {money(o['pole_bonus'])}",
            0,
        )
        emoji = get_team_emoji(guild, o["team"])
        await self._finish(
            interaction,
            f"✅ {emoji} {o['driver'].mention} signed for **{o['team']}** (D{o['division']}).{pay_line}\n\n"
            + self.terms_text(),
            discord.Color.green(),
        )

    @ui.button(label="Decline", style=discord.ButtonStyle.danger, emoji="❌")
    async def decline(self, interaction: discord.Interaction, button: ui.Button):
        await self._finish(
            interaction,
            f"❌ {self.offer['driver'].mention} declined the contract offer from **{self.offer['team']}**.",
            discord.Color.red(),
        )

    async def on_timeout(self):
        if self.done:
            return
        for item in self.children:
            item.disabled = True
        if self.message is None:
            return
        try:
            await self.message.edit(
                embed=discord.Embed(
                    title=f"📄 Division {self.offer['division']} Contract — {self.offer['team']}",
                    description=f"⌛ Offer expired — {self.offer['driver'].mention} never responded.",
                    color=discord.Color.dark_grey(),
                ),
                view=self,
            )
        except discord.HTTPException:
            pass


class Contracts(commands.Cog):
    """Driver contracts: TP sends an offer, driver confirms."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @app_commands.command(name="sendcontract", description="Send a contract offer to a driver — they accept or decline.")
    @app_commands.describe(
        team="Team offering the contract", division="Division", driver="Driver receiving the offer",
        salary="Annual salary (paid weekly across the 17 race weeks)",
        duration="Contract length in seasons",
        role="Seat the contract is for (Driver or Reserve)",
        signing_bonus="One-off bonus paid at signing (default 0)",
        win_bonus="Bonus for a P1 finish (default 0)",
        podium_bonus="Bonus for a P2/P3 finish (default 0)",
        pole_bonus="Bonus for qualifying P1 (default 0)",
        termination_fee="Fixed compensation if the contract is broken (default: value + remaining salary + 20%)",
        clauses="Free-text clauses (e.g. release options, test duties) — shown on the contract",
    )
    @app_commands.choices(
        division=DIVISION_CHOICES,
        role=[
            app_commands.Choice(name="Driver", value="driver"),
            app_commands.Choice(name="Reserve", value="reserve"),
        ],
    )
    async def sendcontract(
        self, interaction: discord.Interaction,
        team: str, division: app_commands.Choice[int], driver: discord.Member,
        salary: int, duration: int = 1, role: app_commands.Choice[str] = None,
        signing_bonus: int = 0, win_bonus: int = 0,
        podium_bonus: int = 0, pole_bonus: int = 0, termination_fee: int = 0,
        clauses: str = None,
    ):
        guild = interaction.guild
        if salary <= 0:
            await interaction.response.send_message("Salary must be positive.", ephemeral=True)
            return
        if not 1 <= duration <= 5:
            await interaction.response.send_message("Duration must be between 1 and 5 seasons.", ephemeral=True)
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
        if not is_mod(interaction.user):
            tp_team = await self.db.get_tp_team(guild.id, interaction.user.id)
            if not tp_team or tp_team.lower() != team.lower():
                await interaction.response.send_message(
                    f"Only the {team} Team Principal or a mod can send contracts for this team.", ephemeral=True
                )
                return
        assignment = await self.db.get_division_assignment(guild.id, driver.id, division.value)
        if assignment and assignment["team_name"].lower() != team.lower():
            await interaction.response.send_message(
                f"{driver.mention} is signed to {assignment['team_name']} in D{division.value}. "
                f"Use `/transfer` or `/release` first.",
                ephemeral=True,
            )
            return
        if clauses and len(clauses) > 600:
            await interaction.response.send_message("Clauses must be 600 characters or fewer.", ephemeral=True)
            return
        offer = {
            "team": team, "division": division.value, "driver": driver, "salary": salary,
            "duration": duration, "role": role.value if role else "driver",
            "signing_bonus": signing_bonus, "win_bonus": win_bonus,
            "podium_bonus": podium_bonus, "pole_bonus": pole_bonus,
            "termination_fee": termination_fee, "clauses": clauses,
        }
        embed = discord.Embed(
            title=f"📄 Division {division.value} Contract — {team}",
            description=ContractOfferView(self, offer).terms_text(),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Sent by {interaction.user.display_name} — waiting for the driver's answer")
        view = ContractOfferView(self, offer)
        await interaction.response.send_message(
            content=driver.mention, embed=embed, view=view,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
        view.message = await interaction.original_response()

    @sendcontract.autocomplete("team")
    async def sendcontract_team_ac(self, interaction: discord.Interaction, current: str):
        division = getattr(interaction.namespace, "division", None)
        division = getattr(division, "value", division)
        divisions = (division,) if division else (1, 2, 3)
        names, seen = [], set()
        for div in divisions:
            rows = await self.db.get_team_leaderboard(interaction.guild_id, div, limit=25)
            for name, _balance in rows:
                if name not in seen:
                    seen.add(name)
                    names.append(name)
        current = (current or "").lower()
        return [
            app_commands.Choice(name=name, value=name)
            for name in names
            if current in name.lower()
        ][:25]

    @app_commands.command(name="contractall", description="[Mod] Send contract offers to every driver in a division's lineup.")
    @app_commands.describe(
        division="Division to contract",
        duration="Contract length in seasons (default 1)",
        use_range="Salary each driver's offer at the bracket minimum (% of their value, default on)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def contractall(
        self, interaction: discord.Interaction,
        division: app_commands.Choice[int], duration: int = 1,
        use_range: bool = True,
    ):
        guild = interaction.guild
        if not 1 <= duration <= 5:
            await interaction.response.send_message("Duration must be between 1 and 5 seasons.", ephemeral=True)
            return
        lineup = await self.db.get_division_lineup(guild.id, division.value)
        lineup = [r for r in lineup if r["user_id"] and r["user_id"] > 0]
        if not lineup:
            await interaction.response.send_message(f"No drivers in the Division {division.value} lineup.", ephemeral=True)
            return
        await interaction.response.defer()
        cfg = await self.db.get_salary_range_config(guild.id)
        sent, skipped = 0, []
        for row in lineup:
            uid = row["user_id"]
            if await self.db.get_contract(guild.id, uid, division.value):
                skipped.append(f"{row['driver_name'] or uid} (already has a contract)")
                continue
            member = guild.get_member(uid)
            if member is None:
                try:
                    member = await guild.fetch_member(uid)
                except discord.HTTPException:
                    skipped.append(f"{row['driver_name'] or uid} (not on the server)")
                    continue
            worth = await self.db.get_driver_worth(guild.id, uid, division.value) or 0
            if use_range and worth:
                weekly = max(1000, int(round(worth * cfg["min_pct"] / 100 / 1000.0)) * 1000)
            else:
                weekly = 1000
            offer = {
                "team": row["team_name"], "division": division.value, "driver": member,
                "salary": weekly * RACES_PER_SEASON, "duration": duration,
                "role": row["role"] or "driver", "signing_bonus": 0, "win_bonus": 0,
                "podium_bonus": 0, "pole_bonus": 0, "termination_fee": 0,
            }
            embed = discord.Embed(
                title=f"📄 Division {division.value} Contract — {row['team_name']}",
                description=ContractOfferView(self, offer).terms_text(),
                color=discord.Color.blurple(),
            )
            embed.set_footer(text=f"Season offer from {interaction.user.display_name} — waiting for the driver's answer")
            view = ContractOfferView(self, offer)
            try:
                view.message = await interaction.followup.send(
                    content=member.mention, embed=embed, view=view,
                    allowed_mentions=discord.AllowedMentions(users=True), wait=True,
                )
                sent += 1
            except discord.HTTPException:
                skipped.append(f"{row['driver_name'] or uid} (couldn't DM/message)")
        note = (
            f"\nDefault salary: bracket minimum {cfg['min_pct']:g}% of each driver's value per week — "
            "adjust individual drivers with a new `/sendcontract` for their team."
            if use_range else ""
        )
        skip_text = ("\n".join(f"• {s}" for s in skipped[:15]) + (f"\n• … and {len(skipped) - 15} more" if len(skipped) > 15 else "")) if skipped else ""
        await interaction.followup.send(
            f"📬 Sent **{sent}** contract offer(s) for Division {division.value} "
            f"({duration} season(s) each).{note}" + (f"\n**Skipped:**\n{skip_text}" if skip_text else "")
        )

    @app_commands.command(name="cleargrid", description="[Mod] Season reset: remove every team assignment and contract.")
    @mod_only()
    async def cleargrid(self, interaction: discord.Interaction):
        count = await self.db.clear_grid(interaction.guild_id)
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"Season reset: {count} team assignment(s) and all contracts cleared",
        )
        await interaction.response.send_message(
            f"🧹 Season reset done — **{count}** team assignment(s) removed and every contract cleared. "
            f"Everyone is now a free agent; hand out new deals with `/sendcontract`."
        )

    @app_commands.command(name="transfer", description="[Mod] Transfer a signed driver to another team for a fee.")
    @app_commands.describe(
        member="Driver to transfer", division="Division", new_team="Team buying the driver",
        fee="Transfer fee (default: driver's market value, paid to the old team)",
        salary="New annual salary (keep current if empty)",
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
            await self.db.upsert_contract(guild.id, member.id, division.value, salary // RACES_PER_SEASON)
        new_salary = await self.db.get_weekly_salary(guild.id, member.id, division.value)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Transferred {old_team} -> {new_team} (D{division.value}) for {money(fee)}", 0,
        )
        await interaction.response.send_message(
            f"🔁 {buyer_emoji} **{member.mention}** transfers {old_emoji} **{old_team}** → **{new_team}** (D{division.value}).\n"
            f"💵 Transfer fee: **{money(fee)}** {new_team} → {old_team}"
            + (f"\n🏟️ {new_team}: {money(buyer_balance)} • {old_team}: {money(old_balance)}" if fee else "")
            + f"\n✍️ Salary: **{money(new_salary)}/week** ({money(new_salary * RACES_PER_SEASON)}/season)"
        )

    @app_commands.command(name="release", description="[Mod] Release a driver — contract termination fee or formula applies.")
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
            detail = f"🏟️ {team}: {money(new_team)} • 👤 {member.display_name}: {money(new_cash)}"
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
            detail = f"👤 {member.display_name}: {money(new_cash)} • 🏟️ {team}: {money(new_team)}"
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
                duration = contract.get("duration") or 1
                tag = " *(Reserve)*" if a["role"] == "reserve" else ""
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
                clause_line = f"\n　 📜 Clauses: {contract['clauses']}" if contract.get("clauses") else ""
                lines.append(
                    f"D{div}: {get_team_emoji(guild, a['team_name'])} **{a['team_name']}{tag}** — "
                    f"{money(salary)}/week ({money(salary * RACES_PER_SEASON)}/season), "
                    f"{duration} season(s){bonus}{term}{clause_line}"
                )
            embed = discord.Embed(
                title=f"📝 Contracts — {member.display_name}",
                description="\n".join(lines) or "*Not signed anywhere*",
                color=discord.Color.blurple(),
            )
            await interaction.response.send_message(embed=embed)
            return
        if division:
            div = division.value
            rows = await self.db.list_division_contracts(guild.id, div)
            team_totals = {}
            lines = []
            for r in rows:
                tag = " *(Res)*" if r["role"] == "reserve" else ""
                lines.append(
                    f"{get_team_emoji(guild, r['team_name'])} **{r['driver_name'] or r['user_id']}**{tag} — "
                    f"{money(r['weekly_salary'])}/week, {r['duration'] or 1} season(s)"
                )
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
            return
        embed = discord.Embed(title="📝 Active contracts", color=discord.Color.blurple())
        total = 0
        for div in (1, 2, 3):
            rows = await self.db.list_division_contracts(guild.id, div)
            total += len(rows)
            lines = [
                f"{get_team_emoji(guild, r['team_name'])} **{r['driver_name'] or r['user_id']}** — "
                f"{r['team_name']}, {money(r['weekly_salary'])}/week, {r['duration'] or 1} season(s)"
                for r in rows
            ]
            value = "\n".join(lines[:30]) if lines else "*No contracts yet*"
            while len(value) > 1000:
                value = value[:value.rfind("\n", 0, 1000)]
            embed.add_field(name=f"Division {div} ({len(rows)})", value=value or "*No contracts yet*", inline=False)
        embed.set_footer(text=f"{total} active contract(s) — /contracts division:N for wage bills")
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Contracts(bot))
