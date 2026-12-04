import discord
import math
import re
from discord import app_commands, ui
from discord.ext import commands

from permissions import is_mod, mod_only
from cogs.divisions import get_team_emoji

RACES_PER_SEASON = 17
BREAK_WEEKS = 2                      # weeks with no race — drivers are still paid
PAY_WEEKS = RACES_PER_SEASON + BREAK_WEEKS  # 19 paid weeks per season
OFFER_TIMEOUT = 60 * 60 * 48

# Suggested win-bonus multiples of the weekly salary slide with driver value:
# cheap drivers get a big multiple (win money is their incentive), stars a small
# one (their wage is already huge) — like real F1 bonus clauses.
WIN_MULT_CHEAP = 4.0   # x weekly salary for the cheapest drivers
WIN_MULT_TOP = 1.5     # x weekly salary for the most valuable drivers

DIVISION_CHOICES = [
    app_commands.Choice(name="Division 1", value=1),
    app_commands.Choice(name="Division 2", value=2),
    app_commands.Choice(name="Division 3", value=3),
]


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


class ContractOfferView(ui.View):
    """The contract card, styled after the original contract form."""

    def __init__(self, cog, offer: dict, contract_no: int, sent_by: str):
        super().__init__(timeout=OFFER_TIMEOUT)
        self.cog = cog
        self.offer = offer
        self.contract_no = contract_no
        self.sent_by = sent_by
        self.done = False
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.offer["driver"].id or is_mod(interaction.user):
            return True
        await interaction.response.send_message(
            "This contract is for " + self.offer["driver"].mention + " to decide.", ephemeral=True
        )
        return False

    def _seasons(self) -> tuple:
        o = self.offer
        return o.get("start_season", 1), o.get("start_season", 1) + o["duration"] - 1

    async def build_embed(self, status: str = "pending") -> discord.Embed:
        o = self.offer
        guild = self.cog.bot.get_guild(o.get("guild_id", 0))
        emoji = get_team_emoji(guild, o["team"]) if guild else ""
        weekly = o["salary"] // PAY_WEEKS
        role = "Reserve" if o.get("role") == "reserve" else "Driver"
        start_s, end_s = self._seasons()

        embed = discord.Embed(
            title=f"📄 Division {o['division']} Contract — {o['team']}",
            color=discord.Color.blurple(),
        )
        if status == "signed":
            embed.description = "✅ **Contract signed**"
            embed.color = discord.Color.green()
        elif status == "declined":
            embed.description = "❌ **Contract declined**"
            embed.color = discord.Color.red()
        elif status == "expired":
            embed.description = "⌛ **Offer expired** — the driver never responded."
            embed.color = discord.Color.dark_grey()

        embed.add_field(name="\U0001F3DF\uFE0F Team", value=f"{emoji} {o['team']}", inline=True)
        embed.add_field(name="\U0001F9D1 Driver", value=o["driver"].display_name, inline=True)
        embed.add_field(name="\U0001FAAA Role", value=role, inline=True)
        embed.add_field(
            name="\U0001F4C5 Length", value=f"{o['duration']} season(s) \u2014 Season {start_s} to {end_s}", inline=True
        )
        embed.add_field(name="\U0001F5D3\uFE0F Starts", value=f"Season {start_s}", inline=True)
        embed.add_field(name="\U0001F3C1 Ends", value=f"End of Season {end_s}", inline=True)
        sal_value = f"{money(o['salary'])}\n\u21B3 {money(weekly)} per week \u2014 paid all season, breaks included"
        range_lo, range_hi = o.get("suggested_weekly") or (0, 0)
        if range_lo:
            if weekly < range_lo:
                sal_value += "\n\u26A0\uFE0F Below the suggested range"
            elif weekly > range_hi:
                sal_value += "\n\u26A0\uFE0F Above the suggested range"
        embed.add_field(name="\U0001F4B0 Annual salary", value=sal_value, inline=True)
        embed.add_field(name="\U0001F381 Signing bonus", value=money(o["signing_bonus"]), inline=True)
        embed.add_field(
            name="\U0001F6AA Termination fee",
            value=money(o["termination_fee"]) if o["termination_fee"] > 0 else "Not set \u2014 value + remaining salary + 20%",
            inline=True,
        )
        if range_lo:
            embed.add_field(
                name="\U0001F4CA Suggested range",
                value=(
                    f"Worth: {money(o.get('worth') or 0)}\n"
                    f"{money(range_lo)}\u2013{money(range_hi)} per week\n"
                    f"({money(range_lo * PAY_WEEKS)}\u2013{money(range_hi * PAY_WEEKS)} per season)"
                ),
                inline=True,
            )
        bonuses = (
            f"\U0001F3C6 Win: {money(o['win_bonus'])}\n"
            f"\U0001F948 Podium: {money(o['podium_bonus'])}\n"
            f"\u23F1\uFE0F Pole: {money(o['pole_bonus'])}"
        )
        embed.add_field(name="\U0001F396\uFE0F Bonuses", value=bonuses, inline=False)
        if o.get("clauses"):
            embed.add_field(name="\U0001F4DC Clauses", value=o["clauses"], inline=False)
        embed.add_field(name="\U0001F4E8 Sent by", value=self.sent_by, inline=False)

        if status == "pending":
            confirm = "Board: \u2705\nDriver: \u23F3 pending"
        elif status == "signed":
            confirm = "Board: \u2705\nDriver: \u2705"
        else:
            confirm = "Board: \u2705\nDriver: \u274C"
        if status == "signed" and o.get("pay_line"):
            confirm += f"\n\n{o['pay_line']}"
        embed.add_field(name="\u2705 Confirmations", value=confirm, inline=False)
        embed.set_footer(text=f"Contract #{self.contract_no}")
        return embed

    async def _finish(self, interaction: discord.Interaction, status: str, color: discord.Color):
        self.done = True
        for item in self.children:
            item.disabled = True
        embed = await self.build_embed(status)
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    @ui.button(label="Accept", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, button: ui.Button):
        o = self.offer
        guild = interaction.guild
        assignment = await self.cog.db.get_division_assignment(guild.id, o["driver"].id, o["division"])
        if assignment and assignment["team_name"].lower() != o["team"].lower():
            o["pay_line"] = ""
            await self._finish(interaction, "declined", discord.Color.red())
            await interaction.followup.send(
                f"⚠️ Contract void — {o['driver'].mention} is still signed for **{assignment['team_name']}**. "
                f"Use `/transfer` or `/terminate` first.",
                ephemeral=True,
            )
            return
        role = o.get("role") or "driver"
        await self.cog.db.assign_division_team(guild.id, o["driver"].id, o["division"], o["team"], role)
        await self.cog.db.upsert_contract(
            guild.id, o["driver"].id, o["division"], o["salary"] // PAY_WEEKS,
            signing_bonus=o["signing_bonus"], win_bonus=o["win_bonus"],
            podium_bonus=o["podium_bonus"], pole_bonus=o["pole_bonus"],
            termination_fee=o["termination_fee"], duration=o["duration"],
            clauses=o.get("clauses"),
        )
        o["pay_line"] = ""
        if o["signing_bonus"] > 0:
            team_balance = await self.cog.db.change_team_balance(guild.id, o["team"], o["division"], -o["signing_bonus"])
            driver_cash = await self.cog.db.change_driver_cash(guild.id, o["driver"].id, o["signing_bonus"])
            o["pay_line"] = (
                f"💰 Signing bonus **{money(o['signing_bonus'])}** paid — "
                f"{o['team']}: {money(team_balance)} • {o['driver'].display_name}: {money(driver_cash)}"
            )
        await self.cog.db.log_economy(
            guild.id, o["driver"].id, "contract",
            f"Signed for {o['team']} (D{o['division']}): {money(o['salary'])}/season "
            f"x{o['duration']}, signing {money(o['signing_bonus'])}, "
            f"win {money(o['win_bonus'])}, podium {money(o['podium_bonus'])}, pole {money(o['pole_bonus'])}",
            0,
        )
        await self._finish(interaction, "signed", discord.Color.green())

    @ui.button(label="Decline", style=discord.ButtonStyle.danger, emoji="❌")
    async def decline(self, interaction: discord.Interaction, button: ui.Button):
        self.offer["pay_line"] = ""
        await self._finish(interaction, "declined", discord.Color.red())

    async def on_timeout(self):
        if self.done:
            return
        for item in self.children:
            item.disabled = True
        if self.message is None:
            return
        try:
            await self.message.edit(embed=await self.build_embed("expired"), view=self)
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
        salary="Annual salary (guideline: sliding % of driver worth — see /salaryrange)",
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
                f"Use `/transfer` or `/terminate` first.",
                ephemeral=True,
            )
            return
        if clauses and len(clauses) > 600:
            await interaction.response.send_message("Clauses must be 600 characters or fewer.", ephemeral=True)
            return
        worth = await self.db.get_driver_worth(guild.id, driver.id, division.value) or 0
        range_lo, range_hi = await self.db.salary_range(guild.id, worth, division.value)
        season = await self.db.get_active_season(guild.id)
        contract_no = await self.db.count_contracts(guild.id) + 1
        offer = {
            "guild_id": guild.id, "team": team, "division": division.value, "driver": driver,
            "salary": salary, "duration": duration, "role": role.value if role else "driver",
            "signing_bonus": signing_bonus, "win_bonus": win_bonus,
            "podium_bonus": podium_bonus, "pole_bonus": pole_bonus,
            "termination_fee": termination_fee, "clauses": clauses,
            "start_season": season,
            "worth": worth, "suggested_weekly": (range_lo, range_hi),
        }
        if is_mod(interaction.user):
            sent_by = f"{interaction.user.display_name} — Moderator"
        else:
            sent_by = f"{interaction.user.display_name} — {team} Team Principal"
        view = ContractOfferView(self, offer, contract_no, sent_by)
        embed = await view.build_embed("pending")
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

    @app_commands.command(name="cleargrid", description="[Mod] Season reset: save the grid into history, then clear assignments + contracts.")
    @app_commands.describe(season="Season the CURRENT grid belongs to (default: the active season)")
    @mod_only()
    async def cleargrid(self, interaction: discord.Interaction, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        season = season or active
        count = await self.db.clear_grid(interaction.guild_id, season)
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"Season {season} grid archived \u2014 {count} team assignment(s) and all contracts cleared",
        )
        await interaction.response.send_message(
            f"\U0001F9F9 Season {season} grid archived and cleared \u2014 **{count}** team assignment(s) removed, "
            f"every contract cleared. The old grid is saved under Season {season} (view with `/pastgrid`).\n"
            f"Everyone is now a free agent; hand out new deals with `/sendcontract`."
        )

    @app_commands.command(name="pastgrid", description="View a past season's grid.")
    @app_commands.describe(season="Season to view (leave out to list saved seasons)")
    async def pastgrid(self, interaction: discord.Interaction, season: int = None):
        if season is None:
            seasons = await self.db.list_grid_seasons(interaction.guild_id)
            if not seasons:
                await interaction.response.send_message(
                    "No saved grids yet \u2014 they're stored automatically when `/cleargrid` runs.", ephemeral=True
                )
                return
            lines = [f"\U0001F4C5 Season {s}: **{n}** driver(s), **{t}** team(s)" for s, n, t in seasons]
            await interaction.response.send_message(
                "\U0001F5C4\uFE0F Saved grids:\n" + "\n".join(lines) + "\nUse `/pastgrid season:<n>` to view one."
            )
            return
        rows = await self.db.get_grid_history(interaction.guild_id, season)
        if not rows:
            await interaction.response.send_message(
                f"No saved grid for Season {season}.", ephemeral=True
            )
            return
        embed = discord.Embed(
            title=f"\U0001F5C4\uFE0F Season {season} grid",
            color=discord.Color.blurple(),
        )
        for div in sorted({r["division"] for r in rows}):
            div_rows = [r for r in rows if r["division"] == div]
            by_team = {}
            for r in div_rows:
                by_team.setdefault(r["team_name"], []).append(r)
            lines = []
            for team, drivers in by_team.items():
                emoji = get_team_emoji(interaction.guild, team)
                names = ", ".join(
                    (r["driver_name"] or f"<@{r['user_id']}>" ) + (" (reserve)" if r["role"] == "reserve" else "")
                    for r in drivers
                )
                lines.append(f"{emoji} **{team}** \u2014 {names}")
            for chunk in chunk_lines(lines):
                embed.add_field(name=f"Division {div}", value=chunk, inline=False)
        embed.set_footer(text=f"{len(rows)} driver(s) signed in Season {season}")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="restoregrid", description="[Mod] Put drivers back into their teams and divisions from the signing log.")
    @app_commands.describe(season="Season the restored grid belongs to, e.g. 1")
    @mod_only()
    async def restoregrid(self, interaction: discord.Interaction, season: int):
        await interaction.response.defer()
        results = await self.db.restore_season_grid(interaction.guild_id, season)
        live = [r for r in results if r["restored"]]
        await self.db.log_economy(
            interaction.guild_id, None, "economy_admin",
            f"Grid restored from signing log for Season {season}: {len(live)} driver(s) assigned",
        )
        lines = []
        for r in results:
            emoji = get_team_emoji(interaction.guild, r["team_name"])
            tag = "" if r["restored"] else " (already signed)"
            role_tag = " (reserve)" if r["role"] == "reserve" else ""
            lines.append(
                f"{emoji} **{r['driver_name'] or r['user_id']}** \u2192 {r['team_name']} (D{r['division']}){role_tag}{tag}"
            )
        embed = discord.Embed(
            title=f"\U0001FA93 Grid restored \u2014 Season {season}",
            color=discord.Color.green() if live else discord.Color.orange(),
        )
        if lines:
            for chunk in chunk_lines(lines):
                embed.add_field(name="Drivers", value=chunk, inline=False)
        else:
            embed.description = "*No signings found in the log \u2014 nothing to restore.*"
        embed.set_footer(
            text=f"{len(live)} driver(s) put back into teams \u2022 no contracts restored \u2014 use /sendcontract"
        )
        await interaction.followup.send(embed=embed)

    @staticmethod
    def _clean_driver_name(raw: str) -> str:
        name = raw.strip().strip("@").strip()
        name = name.split("\u2502")[0]        # drop the "\u2502#number" part
        name = name.split("/")[0].strip()      # drop role/team decorations
        name = name.replace("\u2705", "").replace("(:", "(").strip()
        name = name.split("(")[0].strip()      # drop trailing brackets
        return re.sub(r"\s+", " ", name)

    @app_commands.command(name="setgrid", description="[Mod] Save a division's lineups: live grid, or a past season's record with season set.")
    @app_commands.describe(
        division="Division to assign",
        grid="One team per line, e.g. 'McLaren: George, Calisto'",
        season="Fill in to store as a PAST season's grid (profile history) instead of the live grid",
        clear="Clear this division's current live lineups first (default: no; ignored with season)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setgrid(
        self, interaction: discord.Interaction,
        division: app_commands.Choice[int], grid: str,
        season: int = None, clear: bool = False,
    ):
        await interaction.response.defer()
        guild = interaction.guild
        if clear and not season:
            await self.db.clear_division_lineups(guild.id, division.value)
        teams = {t["name"].lower(): t["name"] for t in await self.db.list_teams(guild.id, division.value)}
        assigned, unknown_names, unknown_teams, skipped = [], [], [], []
        used_members = set()
        current_team = None

        async def process_names(real_team, names_part):
            for raw_name in re.split(r"[,;]", names_part):
                name = self._clean_driver_name(raw_name)
                if not name:
                    continue
                member = None
                for m in guild.members:
                    candidates = {
                        (m.display_name or "").lower(),
                        (m.name or "").lower(),
                        (m.global_name or "").lower(),
                    }
                    if name.lower() in candidates:
                        member = m
                        break
                if member is None:
                    for m in guild.members:
                        if m.id in used_members:
                            continue
                        if m.display_name.lower().startswith(name.lower()) or m.name.lower().startswith(name.lower()):
                            member = m
                            break
                if member is None:
                    unknown_names.append(f"{name} ({real_team})")
                    continue
                used_members.add(member.id)
                emoji = get_team_emoji(guild, real_team)
                if season:
                    await self.db.save_grid_entry(guild.id, season, division.value, member.id, real_team, "driver")
                    assigned.append(f"{emoji} {member.mention} \u2192 **{real_team}** \u2014 Season {season} record")
                else:
                    await self.db.assign_division_team(guild.id, member.id, division.value, real_team, "driver")
                    assigned.append(f"{emoji} {member.mention} \u2192 **{real_team}**")

        for raw in grid.splitlines():
            line = raw.strip()
            if not line:
                continue
            names_part = ""
            if ":" in line:
                header = re.match(r"^:([^:]+):\s*(.*)$", line)
                if header:
                    team_label, names_part = header.group(1), header.group(2)
                else:
                    team_label, _, names_part = line.partition(":")
                    team_label = team_label.strip().strip(":")
                current_team = team_label.replace("_", " ").strip()
                real_team = teams.get(current_team.lower())
                if not real_team:
                    unknown_teams.append(current_team[:60])
                    current_team = None
                    continue
                await process_names(real_team, names_part)
            elif current_team and teams.get(current_team.lower()):
                # driver-only line under the current team header
                await process_names(teams.get(current_team.lower()), line)
            else:
                skipped.append(line[:80])

        await self.db.log_economy(
            guild.id, None, "economy_admin",
            f"D{division.value} grid " + (f"(Season {season} record)" if season else "(live)") + f": {len(assigned)} driver(s)",
        )
        embed = discord.Embed(
            title=f"\U0001F3C1 Division {division.value} grid "
            + (f"\u2014 Season {season} record" if season else "set"),
            color=discord.Color.green() if assigned else discord.Color.orange(),
        )
        if assigned:
            for chunk in chunk_lines(assigned):
                embed.add_field(name="Assigned", value=chunk, inline=False)
        if unknown_names:
            for chunk in chunk_lines(unknown_names):
                embed.add_field(name="\u26A0\uFE0F Couldn't match a member", value=chunk, inline=False)
        if unknown_teams:
            embed.add_field(name="\u26A0\uFE0F Unknown teams", value="\n".join(unknown_teams)[:1000], inline=False)
        if skipped:
            embed.add_field(name="Skipped lines", value="\n".join(skipped)[:1000], inline=False)
        embed.set_footer(
            text=f"{len(assigned)} driver(s) \u2022 everyone as Driver role \u2022 "
            + (f"stored as Season {season} history" if season else "live grid \u2014 no contracts created")
        )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="transfer", description="[Mod] Transfer a signed driver to another team.")
    @app_commands.describe(
        member="Driver to transfer", division="Division", new_team="Team buying the driver",
        fee="Override the cost (default: contract termination fee + driver value, paid to the old team)",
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
        contract = await self.db.get_contract(guild.id, member.id, division.value)
        contract_fee = (contract.get("termination_fee") or 0) if contract else 0
        if fee is None:
            fee = contract_fee + worth
            cost_breakdown = (
                f"Termination fee {money(contract_fee)} + driver value {money(worth)} = **{money(fee)}**"
            )
        else:
            cost_breakdown = f"Custom fee: **{money(fee)}**"
        if fee:
            buyer_balance = await self.db.change_team_balance(guild.id, new_team, division.value, -fee)
            old_balance = await self.db.change_team_balance(guild.id, old_team, division.value, fee)
        buyer_emoji = get_team_emoji(guild, new_team)
        old_emoji = get_team_emoji(guild, old_team)
        await self.db.assign_division_team(guild.id, member.id, division.value, new_team, assignment["role"])
        if salary is not None:
            await self.db.upsert_contract(guild.id, member.id, division.value, salary // PAY_WEEKS)
        new_salary = await self.db.get_weekly_salary(guild.id, member.id, division.value)
        await self.db.log_economy(
            guild.id, member.id, "contract",
            f"Transferred {old_team} -> {new_team} (D{division.value}) for {money(fee)}", 0,
        )
        await interaction.response.send_message(
            f"🔁 {buyer_emoji} **{member.mention}** transfers {old_emoji} **{old_team}** → **{new_team}** (D{division.value}).\n"
            f"💵 {cost_breakdown} — {new_team} → {old_team}"
            + (f"\n🏟️ {new_team}: {money(buyer_balance)} • {old_team}: {money(old_balance)}" if fee else "")
            + f"\n✍️ Salary: **{money(new_salary)}/week** ({money(new_salary * PAY_WEEKS)}/season)"
        )

    @app_commands.command(name="terminate", description="[Mod] Terminate a contract — team pays owed salary, quitting driver pays the fee.")
    @app_commands.describe(
        member="Driver to release", division="Division",
        paid_by="Who breaks the contract and pays the compensation",
    )
    @app_commands.choices(
        division=DIVISION_CHOICES,
        paid_by=[
            app_commands.Choice(name="Team terminates contract", value="team"),
            app_commands.Choice(name="Driver quits", value="driver"),
        ],
    )
    @mod_only()
    async def terminate(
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
        # paid weeks remaining: races left plus the share of break weeks still ahead
        weeks_left = int(round(races_left * PAY_WEEKS / RACES_PER_SEASON))
        remaining = salary * weeks_left
        contract_fee = (contract.get("termination_fee") or 0) if contract else 0
        who = paid_by.value if paid_by else "team"
        if who == "team":
            # Real-life rule: a team cutting a driver owes him what the contract
            # still guarantees — his remaining salary. No fee, no windfall.
            compensation = remaining
            breakdown = (
                f"Owed by the team: remaining salary **{money(remaining)}** "
                f"({races_left} races ≈ {weeks_left} paid weeks × {money(salary)})"
            )
        else:
            # Real-life rule: a driver breaking his contract pays damages —
            # the contract's termination fee, or the buyout formula if none was set.
            if contract_fee > 0:
                compensation = contract_fee
                breakdown = f"Contract termination fee: **{money(compensation)}**"
            else:
                compensation = int((worth + remaining) * 1.2)
                breakdown = (
                    f"Breakdown: value {money(worth)} + remaining salary {money(remaining)} "
                    f"({races_left} races ≈ {weeks_left} paid weeks × {money(salary)}) + 20% fee = **{money(compensation)}**"
                )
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
            f"Contract terminated with {team} (D{division.value}) — {who} paid {money(compensation)}", 0,
        )
        await interaction.response.send_message(
            f"📄 {emoji} **{member.mention}**'s contract with **{team}** (D{division.value}) is terminated.\n"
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
                    f"{money(salary)}/week ({money(salary * PAY_WEEKS)}/season), "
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

    @app_commands.command(name="salaryrange", description="View the suggested salary scale per division (% of worth, slides with value).")
    @app_commands.describe(division="Which division's scale to view (both if empty)")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def salaryrange(self, interaction: discord.Interaction, division: app_commands.Choice[int] = None):
        divisions = [division.value] if division else [1, 2]
        embed = discord.Embed(
            title="📊 Suggested salary scale",
            description=(
                "Weekly salary = **worth × a % that slides with value**: a higher % for "
                "cheap drivers, gliding down to a lower % for the most valuable "
                "($1M → $100M, smooth curve, no jumps).\n"
                "Advisory only — any salary can still be signed."
            ),
            color=discord.Color.blurple(),
        )
        example_worths = (150_000_000, 60_000_000, 25_000_000, 11_000_000)
        for div in divisions:
            cfg = await self.db.get_salary_range_config(interaction.guild_id, div)
            top_pct = min(cfg["min_pct"], cfg["max_pct"])
            cheap_pct = max(cfg["min_pct"], cfg["max_pct"])
            lines = [f"Scale: {cheap_pct}% (cheap) → {top_pct}% (top)"]
            for worth in example_worths:
                lo, hi = await self.db.salary_range(interaction.guild_id, worth, div)
                lines.append(
                    f"${worth:,} → {money(lo)}–{money(hi)} per week "
                    f"({money(lo * PAY_WEEKS)}–{money(hi * PAY_WEEKS)} per season)"
                )
            embed.add_field(name=f"Division {div}", value="\n".join(lines), inline=False)
        embed.set_footer(text="Change it with /setsalaryrange (mod) — each division has its own scale")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="setsalaryrange", description="[Mod] Set a division's salary scale: min % for top drivers, max for cheap.")
    @app_commands.describe(
        division="Which division's scale to set",
        min_pct="Percent of worth for the most valuable drivers (e.g. 0.3)",
        max_pct="Percent of worth for the cheapest drivers (e.g. 0.6)",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def setsalaryrange(
        self,
        interaction: discord.Interaction,
        division: app_commands.Choice[int],
        min_pct: app_commands.Range[float, 0.01, 100.0],
        max_pct: app_commands.Range[float, 0.01, 100.0],
    ):
        if max_pct < min_pct:
            await interaction.response.send_message("Max % must be at least the min %.", ephemeral=True)
            return
        cfg = await self.db.set_salary_range_config(interaction.guild_id, min_pct, max_pct, division.value)
        top_pct = min(cfg["min_pct"], cfg["max_pct"])
        cheap_pct = max(cfg["min_pct"], cfg["max_pct"])
        await interaction.response.send_message(
            f"✅ Division {division.value} salary scale set: **{cheap_pct}% of worth for cheap "
            f"drivers, gliding down to {top_pct}% for top drivers** (smooth curve). "
            "Shown on contract cards from now on."
        )

    @app_commands.command(name="driversalaryrange", description="Show a driver's suggested salary range and bonuses from their worth.")
    @app_commands.describe(driver="The driver to calculate for", division="Only show this division (default: all divisions with a worth)")
    @app_commands.choices(division=DIVISION_CHOICES)
    async def driversalaryrange(
        self,
        interaction: discord.Interaction,
        driver: discord.Member,
        division: app_commands.Choice[int] = None,
    ):
        worths = await self.db.get_driver_worths(interaction.guild_id, driver.id)
        if division:
            worths = [(d, w) for d, w in worths if d == division.value]
        if not worths:
            where = f" in Division {division.value}" if division else ""
            await interaction.response.send_message(
                f"{driver.mention} has no worth set{where}. Add one with `/adddriverworth` first.",
                ephemeral=True,
            )
            return

        def k(amount: int) -> int:
            return max(1_000, int(round(amount / 1000.0)) * 1000)

        embed = discord.Embed(
            title=f"📊 Suggested contract terms — {driver.display_name}",
            color=discord.Color.blurple(),
        )
        for div, worth in worths:
            lo, hi = await self.db.salary_range(interaction.guild_id, worth, div)
            mid = (lo + hi) // 2
            # win multiple slides down as value rises (same anchors as the salary scale)
            low, high = math.log10(self.db.SALARY_SLIDE_LOW), math.log10(self.db.SALARY_SLIDE_HIGH)
            t = min(1.0, max(0.0, (math.log10(worth) - low) / (high - low)))
            win_mult = WIN_MULT_CHEAP + (WIN_MULT_TOP - WIN_MULT_CHEAP) * t
            win = k(mid * win_mult)
            podium = k(win // 2)
            pole = k(win // 4)
            value = (
                f"💰 Worth: {money(worth)}\n"
                f"📊 Salary: {money(lo)}–{money(hi)} per race week "
                f"({money(lo * PAY_WEEKS)}–{money(hi * PAY_WEEKS)} per season)\n"
                f"🏆 Win bonus: ~{money(win)} (≈{win_mult:.1f}× weekly)\n"
                f"🥈 Podium bonus: ~{money(podium)}\n"
                f"⏱️ Pole bonus: ~{money(pole)}\n"
                f"🎁 Signing bonus: ~{money(k(mid * 2))} (one-off)"
            )
            embed.add_field(name=f"Division {div}", value=value, inline=False)
        embed.set_footer(
            text="Advisory only — every field is optional in /sendcontract and any amount can be signed."
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Contracts(bot))
