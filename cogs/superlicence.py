import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only


def money(amount: int) -> str:
    return f"${amount:,}"


def chunk_lines(lines, limit=1000):
    chunks, cur = [], []
    size = 0
    for line in lines:
        extra = len(line) + 1
        if cur and size + extra > limit:
            chunks.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += extra
    if cur:
        chunks.append("\n".join(cur))
    return chunks


LICENCE_STATUS_LABEL = {
    "valid": "✅ Valid",
    "pending": "🟡 Pending payment",
    "insufficient": "🔴 Insufficient funds",
    "expired": "⛔ Expired",
}

STATUS_CHOICES = [
    app_commands.Choice(name="Valid (paid)", value="valid"),
    app_commands.Choice(name="Pending (awaiting payment)", value="pending"),
    app_commands.Choice(name="Insufficient funds", value="insufficient"),
    app_commands.Choice(name="Expired", value="expired"),
]


class PayLicenceView(discord.ui.View):
    def __init__(self, cog, guild_id: int, user_id: int, season: int, fee: int):
        super().__init__(timeout=180)
        self.cog = cog
        self.guild_id = guild_id
        self.user_id = user_id
        self.season = season
        self.fee = fee

    @discord.ui.button(label=f"Pay {money(0)}", style=discord.ButtonStyle.success)
    async def pay(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("Only the licence owner can pay for it.", ephemeral=True)
            return
        result = await self.cog.db.pay_licence(self.guild_id, self.user_id, self.season)
        if not result["ok"]:
            reason = {
                "already_paid": "This licence is already paid and valid.",
                "exempt": "This licence is exempt — no payment needed.",
                "expired": "This licence has expired. Ask a mod to reopen your renewal.",
                "insufficient": f"You don't have enough cash. Fee: **{money(result['fee'])}**, balance: **{money(result['cash'])}**.",
                "no_licence": "No licence renewal is open for you yet. Wait for a mod to run `/openlicences`.",
            }.get(result["reason"], "Payment failed.")
            await interaction.response.send_message(f"❌ {reason}", ephemeral=True)
            return
        button.disabled = True
        button.label = "Paid ✅"
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(
            f"✅ Super Licence paid for **Season {self.season}** — {money(result['fee'])} deducted. "
            f"Remaining balance: **{money(result['remaining'])}**.",
            ephemeral=True,
        )


class SuperLicence(commands.Cog):
    """FIA-style Super Licence: annual renewal fee = base + points × per-point rate."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    def fee_text(self, info: dict) -> str:
        return (
            f"{money(info['weekly_salary'])}/week × {info['salary_multiplier']} "
            f"+ {info['penalty_points']} penalty pts × {money(info['penalty_fine'])} "
            f"= **{money(info['fee'])}**"
        )

    async def build_licence_embed(self, guild: discord.Guild, member: discord.Member, season: int) -> discord.Embed:
        driver = await self.db.get_driver(guild.id, member.id)
        name = (driver or {}).get("driver_name") or member.display_name
        lic = await self.db.get_licence(guild.id, member.id, season)
        info = await self.db.calculate_licence_fee(guild.id, member.id, season - 1)

        embed = discord.Embed(
            title=f"🪪 Super Licence — {name}",
            color=discord.Color.gold(),
        )
        if lic:
            if lic["division"] and lic["division"] >= 3:
                embed.add_field(name="Status", value="➖ N/A — D3 requires no licence", inline=True)
                embed.add_field(name="Season", value=f"Season {lic['season']}", inline=True)
                embed.add_field(name="Division", value=f"D{lic['division']}", inline=True)
                embed.add_field(name="Renewal fee", value="N/A", inline=True)
            else:
                status = "🏅 Exempt" if lic["exempt"] else LICENCE_STATUS_LABEL.get(lic["status"], lic["status"])
                embed.add_field(name="Status", value=status, inline=True)
                embed.add_field(name="Season", value=f"Season {lic['season']}", inline=True)
                embed.add_field(name="Division", value=f"D{lic['division']}" if lic["division"] else "N/A", inline=True)
                embed.add_field(name="Points (last season)", value=str(lic["points"]), inline=True)
                embed.add_field(name="Renewal fee", value=money(lic["fee"]), inline=True)
            paid = lic["paid_at"][:10] if lic["paid_at"] else "—"
            embed.add_field(name="Paid on", value=paid, inline=True)
        else:
            embed.add_field(name="Status", value="⚪ No licence on file", inline=True)
            embed.add_field(
                name="Next renewal (preview)",
                value=f"D{info['division']} • {self.fee_text(info)}",
                inline=False,
            )
            embed.add_field(
                name="Renewal",
                value="Not open yet — a mod starts it with `/openlicences`.",
                inline=False,
            )

        cash = (driver or {}).get("cash") or 0
        embed.add_field(name="💰 Personal balance", value=money(cash), inline=True)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text=f"Super Licence • Season {season}")
        return embed

    @app_commands.command(name="licence", description="View your Super Licence and pay the renewal fee.")
    @app_commands.describe(member="Driver to look up (optional)")
    async def licence(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        season = await self.db.get_active_season(interaction.guild_id) + 1
        embed = await self.build_licence_embed(interaction.guild, target, season)
        lic = await self.db.get_licence(interaction.guild_id, target.id, season)
        view = None
        if target.id == interaction.user.id and lic and lic["status"] in ("pending", "insufficient") and not lic["exempt"]:
            view = PayLicenceView(self, interaction.guild_id, target.id, season, lic["fee"])
            view.pay.label = f"Pay {money(lic['fee'])}"
        if view:
            await interaction.response.send_message(embed=embed, view=view)
        else:
            await interaction.response.send_message(embed=embed)

    @app_commands.command(name="openlicences", description="[Mod] Open Super Licence renewals for the next season.")
    @app_commands.describe(season="Season the licences are for (default: next season)")
    @mod_only()
    async def openlicences(self, interaction: discord.Interaction, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        await interaction.response.defer()
        rows = await self.db.open_licence_renewal(interaction.guild_id, target_season, active)
        names = {d["user_id"]: d.get("driver_name") for d in await self.db.list_all_drivers(interaction.guild_id)}
        for r in rows:
            r["driver_name"] = names.get(r["user_id"])

        counts = {"valid": 0, "pending": 0, "insufficient": 0, "expired": 0}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1

        lines = []
        for r in sorted(rows, key=lambda x: -x["fee"]):
            if r["exempt"]:
                status = "🏅 exempt"
            else:
                status = LICENCE_STATUS_LABEL.get(r["status"], r["status"]).split(" ", 1)[1]
            lines.append(f"`S{r['season']}` **{r.get('driver_name') or r['user_id']}** (D{r['division']}) — {money(r['fee'])} • {status}")

        embed = discord.Embed(
            title=f"🪪 Super Licence renewals opened — Season {target_season}",
            description=(
                f"Fees are based on Season {active} points.\n"
                f"✅ {counts['valid']} valid • 🟡 {counts['pending']} pending • "
                f"🔴 {counts['insufficient']} insufficient • ⛔ {counts['expired']} expired"
            ),
            color=discord.Color.gold(),
        )
        if not lines:
            lines = ["*No drivers*"]
        shown = lines[:40]
        for i, chunk in enumerate(chunk_lines(shown)):
            embed.add_field(name="Fees" if i == 0 else "Fees (cont.)", value=chunk, inline=False)
        if len(lines) > 40:
            embed.add_field(name="…and more", value=f"{len(lines) - 40} additional drivers — see `/licences`.", inline=False)
        embed.set_footer(text="Drivers pay with /licence. Unpaid licences can be expired with /closelicences.")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="closelicences", description="[Mod] Expire all unpaid Super Licences for a season.")
    @app_commands.describe(season="Season the licences are for (default: next season)")
    @mod_only()
    async def closelicences(self, interaction: discord.Interaction, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        n = await self.db.expire_unpaid_licences(interaction.guild_id, target_season)
        await self.db.log_economy(
            interaction.guild_id, None, "licence_admin", f"Expired {n} unpaid licences for Season {target_season}"
        )
        await interaction.response.send_message(
            f"⛔ {n} unpaid Super Licence(s) for Season {target_season} are now **expired**. "
            f"Drivers with expired licences can't enter official races until they renew."
        )

    @app_commands.command(name="recalculatelicences", description="[Mod] Recalculate licence fees after results were corrected.")
    @app_commands.describe(season="Season the licences are for (default: next season)")
    @mod_only()
    async def recalculatelicences(self, interaction: discord.Interaction, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        changed = await self.db.recalculate_licence_fees(interaction.guild_id, target_season, active)
        await self.db.log_economy(
            interaction.guild_id, None, "licence_admin", f"Recalculated {changed} licence fees for Season {target_season}"
        )
        await interaction.response.send_message(
            f"🔄 Recalculated **{changed}** Super Licence fee(s) for Season {target_season} "
            f"from Season {active} points. Paid licences were left untouched."
        )

    @app_commands.command(name="licences", description="[Mod] Overview of all Super Licence statuses for a season.")
    @app_commands.describe(season="Season the licences are for (default: next season)")
    @mod_only()
    async def licences(self, interaction: discord.Interaction, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        rows = await self.db.list_licences(interaction.guild_id, target_season)
        counts = {"valid": 0, "pending": 0, "insufficient": 0, "expired": 0}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1

        embed = discord.Embed(
            title=f"🪪 Super Licences — Season {target_season}",
            description=(
                f"✅ {counts['valid']} valid • 🟡 {counts['pending']} pending • "
                f"🔴 {counts['insufficient']} insufficient • ⛔ {counts['expired']} expired • "
                f"🏅 {sum(1 for r in rows if r['exempt'])} exempt"
            ),
            color=discord.Color.gold(),
        )
        for key, label in (("valid", "✅ Valid"), ("pending", "🟡 Pending"), ("insufficient", "🔴 Insufficient"), ("expired", "⛔ Expired")):
            group = [r for r in rows if r["status"] == key and not r["exempt"]]
            if not group:
                continue
            texts = [
                f"**{r.get('driver_name') or r['user_id']}** (D{r['division']}) — "
                + ("N/A" if r["division"] and r["division"] >= 3 else money(r["fee"]))
                for r in group[:25]
            ]
            for i, chunk in enumerate(chunk_lines(texts)):
                embed.add_field(name=label if i == 0 else f"{label} (cont.)", value=chunk, inline=True)
            if len(group) > 25:
                embed.add_field(name=f"{label} (more)", value=f"…and {len(group) - 25} more", inline=True)
        exempt = [r for r in rows if r["exempt"]]
        if exempt:
            embed.add_field(
                name="🏅 Exempt",
                value="\n".join(f"**{r.get('driver_name') or r['user_id']}**" for r in exempt[:20]),
                inline=True,
            )
        if not rows:
            embed.description = "No licences on file yet. Run `/openlicences` first."
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="licencefees", description="View the Super Licence fee formula.")
    async def licencefees(self, interaction: discord.Interaction):
        cfg = await self.db.get_licence_fee_config(interaction.guild_id)
        embed = discord.Embed(title="🪪 Super Licence fee formula", color=discord.Color.gold())
        embed.add_field(
            name="Formula",
            value=(
                f"Fee = weekly salary × **{cfg['salary_multiplier']}** "
                f"+ penalty points × **{money(cfg['penalty_fine'])}**"
            ),
            inline=False,
        )
        embed.add_field(
            name="Example",
            value=(
                f"$500K/week, clean: **{money(500_000 * cfg['salary_multiplier'])}**\n"
                f"$500K/week, 5 penalty points: **{money(500_000 * cfg['salary_multiplier'] + 5 * cfg['penalty_fine'])}**"
            ),
            inline=False,
        )
        embed.set_footer(text="Salary comes from the driver's contract • /setlicencefee changes the formula")
        enforce = await self.db.get_licence_enforce(interaction.guild_id)
        embed.description = f"Race-entry enforcement: {'ON' if enforce else 'OFF'} (/licencetoggle)"
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="setlicencefee", description="[Mod] Set the Super Licence fee formula.")
    @app_commands.describe(
        salary_multiplier="Fee = weekly salary × this (default 2)",
        penalty_fine="Extra cost per penalty point (default 250000)",
    )
    @mod_only()
    async def setlicencefee(
        self, interaction: discord.Interaction,
        salary_multiplier: app_commands.Range[int, 0, 50] = None,
        penalty_fine: int = None,
    ):
        cfg = await self.db.set_licence_fee_config(
            interaction.guild_id,
            salary_multiplier=salary_multiplier,
            penalty_fine=penalty_fine,
        )
        await self.db.log_economy(
            interaction.guild_id, None, "licence_admin",
            f"Licence formula set: salary × {cfg['salary_multiplier']} + {cfg['penalty_fine']}/penalty pt", 0
        )
        await interaction.response.send_message(
            f"✅ Licence fee formula set to: weekly salary × **{cfg['salary_multiplier']}** "
            f"+ penalty points × **{money(cfg['penalty_fine'])}**.\n"
            f"Run `/recalculatelicences` to apply it to unpaid licences."
        )

    @app_commands.command(name="setlicence", description="[Mod] Manually set a driver's licence status.")
    @app_commands.describe(member="Driver", status="New status", season="Season (default: next season)")
    @app_commands.choices(status=STATUS_CHOICES)
    @mod_only()
    async def setlicence(self, interaction: discord.Interaction, member: discord.Member, status: app_commands.Choice[str], season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        await self.db.set_licence_status(interaction.guild_id, member.id, target_season, status.value)
        await self.db.log_economy(
            interaction.guild_id, member.id, "licence_admin",
            f"Status manually set to {status.value} for Season {target_season}", 0
        )
        await interaction.response.send_message(
            f"✅ {member.mention}'s Super Licence for Season {target_season} is now **{status.value}**."
        )

    @app_commands.command(name="exemptlicence", description="[Mod] Grant or remove a Super Licence exemption.")
    @app_commands.describe(member="Driver", grant="True to exempt, False to remove", season="Season (default: next season)")
    @mod_only()
    async def exemptlicence(self, interaction: discord.Interaction, member: discord.Member, grant: bool, season: int = None):
        active = await self.db.get_active_season(interaction.guild_id)
        target_season = season or active + 1
        await self.db.set_licence_exempt(interaction.guild_id, member.id, target_season, grant)
        await self.db.log_economy(
            interaction.guild_id, member.id, "licence_admin",
            f"Exemption {'granted' if grant else 'removed'} for Season {target_season}", 0
        )
        await interaction.response.send_message(
            f"🏅 Exemption {'granted to' if grant else 'removed from'} {member.mention} for Season {target_season}."
        )

    @app_commands.command(name="licencehistory", description="[Mod] Super Licence payment and admin history.")
    @app_commands.describe(member="Filter by driver (optional)")
    @mod_only()
    async def licencehistory(self, interaction: discord.Interaction, member: discord.Member = None):
        rows = await self.db.list_economy_log(interaction.guild_id, member.id if member else None, limit=25)
        if not rows:
            await interaction.response.send_message("No licence history yet.", ephemeral=True)
            return
        lines = [f"`#{r['id']}` {r['created_at'][:16]} — **{r['description']}** ({money(r['amount'])})" for r in rows]
        embed = discord.Embed(
            title="📜 Licence history" + (f" — {member.display_name}" if member else ""),
            description="\n".join(lines),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="licencetoggle", description="[Mod] Toggle licence enforcement for race entries.")
    @app_commands.describe(enabled="True: drivers without a valid licence can't be entered into events")
    @mod_only()
    async def licencetoggle(self, interaction: discord.Interaction, enabled: bool):
        await self.db.set_licence_enforce(interaction.guild_id, enabled)
        await self.db.log_economy(
            interaction.guild_id, None, "licence_admin",
            f"Licence enforcement {'enabled' if enabled else 'disabled'}", 0
        )
        await interaction.response.send_message(
            f"🪪 Licence enforcement is now **{'ON' if enabled else 'OFF'}**. "
            + (
                "Drivers without a valid (or exempt) licence can't be entered into betting events."
                if enabled
                else "Race entries are no longer blocked by licence status."
            )
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(SuperLicence(bot))
