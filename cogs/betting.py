import discord
from discord import app_commands
from discord.ext import commands

from permissions import mod_only
from config import MOD_ROLE_NAMES


def is_mod(member) -> bool:
    """Checks the member directly (role names / admin), independent of permissions.py."""
    if member.guild_permissions.administrator:
        return True
    return any(role.name.lower() in MOD_ROLE_NAMES for role in member.roles)
from cogs.divisions import DIVISION_CHOICES

MAX_BETS_PER_EVENT = 3

MARKET_CHOICES = [
    app_commands.Choice(name="Exact finishing position", value="exact"),
    app_commands.Choice(name="Wins the race", value="win"),
    app_commands.Choice(name="Finishes on the podium (P1-P3)", value="podium"),
    app_commands.Choice(name="Finishes in the top 10", value="top10"),
    app_commands.Choice(name="DNF (does not finish)", value="dnf"),
]
MARKET_NAMES = {c.value: c.name for c in MARKET_CHOICES}

DEFAULT_RATES = {"exact": 10.0, "win": 5.0, "podium": 2.0, "top10": 1.5, "dnf": 4.0}
Rate = app_commands.Range[float, 1.01, 1000.0]

STATUS_STYLE = {
    "pending": ("⏳ Waiting for a mod", discord.Color.gold()),
    "accepted": ("✅ Accepted", discord.Color.green()),
    "declined": ("❌ Declined (stake refunded)", discord.Color.red()),
    "won": ("🏆 Won", discord.Color.green()),
    "lost": ("💔 Lost", discord.Color.dark_grey()),
    "void": ("↩️ Void (stake refunded)", discord.Color.dark_grey()),
}
STATUS_EMOJI = {"pending": "⏳", "accepted": "✅", "declined": "❌", "won": "🏆", "lost": "💔", "void": "↩️"}


def money(amount) -> str:
    return f"${int(amount):,}"


def bet_label(market: str, position) -> str:
    if market == "exact":
        return f"Finishes exactly P{position}"
    return MARKET_NAMES[market]


def bet_wins(bet: dict, result: dict) -> bool:
    if bet["market"] == "dnf":
        return result["dnf"]
    if result["dnf"] or result["position"] is None:
        return False
    pos = result["position"]
    if bet["market"] == "exact":
        return pos == bet["position"]
    if bet["market"] == "win":
        return pos == 1
    if bet["market"] == "podium":
        return pos <= 3
    if bet["market"] == "top10":
        return pos <= 10
    return False


class BetReviewView(discord.ui.View):
    """Persistent Accept / Decline buttons shown to mods in the bets channel."""

    def __init__(self, cog: "Betting"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="Accept", emoji="✅", style=discord.ButtonStyle.success, custom_id="bet:accept")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_review(interaction, accept=True)

    @discord.ui.button(label="Decline", emoji="❌", style=discord.ButtonStyle.danger, custom_id="bet:decline")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_review(interaction, accept=False)


class Betting(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def cog_load(self):
        self.bot.add_view(BetReviewView(self))

    # ---------------- Helpers ----------------

    async def _name(self, guild_id: int, user_id: int) -> str:
        driver = await self.db.get_driver(guild_id, user_id)
        return (driver or {}).get("driver_name") or f"<@{user_id}>"

    async def _refund(self, bet: dict):
        await self.db.change_driver_cash(bet["guild_id"], bet["bettor_id"], bet["stake"], allow_negative=True)

    async def _dm(self, user_id: int, text: str):
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(text)
        except (discord.Forbidden, discord.HTTPException, discord.NotFound):
            pass

    async def build_event_embed(self, guild: discord.Guild, ev: dict) -> discord.Embed:
        status_text = {
            "open": ("🟢 Betting is open", discord.Color.green()),
            "closed": ("🔒 Betting closed", discord.Color.orange()),
            "settled": ("🏁 Settled", discord.Color.dark_grey()),
            "cancelled": ("🚫 Cancelled (all stakes refunded)", discord.Color.dark_grey()),
        }[ev["status"]]
        embed = discord.Embed(
            title=f"🎲 {ev['name']} — Division {ev['division']}",
            description=f"**{status_text[0]}**\nPlace a bet with `/bet` (max {MAX_BETS_PER_EVENT} per person). "
                        f"A mod has to accept each bet.",
            color=status_text[1],
        )
        embed.add_field(
            name="Payout rates (stake × rate)",
            value=(
                f"🎯 Exact position: **×{ev['rate_exact']:g}**\n"
                f"🥇 Win: **×{ev['rate_win']:g}**\n"
                f"🥉 Podium: **×{ev['rate_podium']:g}**\n"
                f"🔟 Top 10: **×{ev['rate_top10']:g}**\n"
                f"💥 DNF: **×{ev['rate_dnf']:g}**"
            ),
            inline=False,
        )
        odds = await self.db.get_event_odds(ev["id"])
        if odds:
            lines = []
            for (uid, market), rate in list(odds.items())[:12]:
                lines.append(f"{await self._name(guild.id, uid)} — {MARKET_NAMES[market]}: ×{rate:g}")
            embed.add_field(name="Special rates", value="\n".join(lines)[:1000], inline=False)
        entries = await self.db.get_event_entries(ev["id"])
        names = ", ".join(e["driver_name"] or f"<@{e['user_id']}>" for e in entries)
        embed.add_field(name=f"Drivers ({len(entries)})", value=names[:1000] or "—", inline=False)
        bets = await self.db.list_event_bets(ev["id"], ["pending", "accepted"])
        if bets:
            bets.sort(key=lambda b: (b["status"] != "accepted", -b["stake"]))
            lines, total_accepted = [], 0
            for b in bets:
                bettor = await self._name(guild.id, b["bettor_id"])
                pick = await self._name(guild.id, b["driver_id"])
                mark = "✅" if b["status"] == "accepted" else "⏳"
                if b["status"] == "accepted":
                    total_accepted += b["stake"]
                lines.append(
                    f"{mark} **{bettor}** — {money(b['stake'])} on **{pick}** "
                    f"{bet_label(b['market'], b['position'])}"
                )
            embed.add_field(
                name=f"Bets ({len(bets)}) — {money(total_accepted)} accepted",
                value="\n".join(lines)[:1000],
                inline=False,
            )
        embed.set_footer(text=f"Event #{ev['id']}")
        return embed

    async def _refresh_event_message(self, guild: discord.Guild, ev: dict):
        if not ev.get("channel_id") or not ev.get("message_id"):
            return
        channel = guild.get_channel(ev["channel_id"])
        if channel is None:
            return
        try:
            fresh = await self.db.get_event(guild.id, ev["id"])
            message = await channel.fetch_message(ev["message_id"])
            await message.edit(embed=await self.build_event_embed(guild, fresh))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

    async def build_bet_embed(self, guild: discord.Guild, bet: dict, ev: dict) -> discord.Embed:
        status_text, color = STATUS_STYLE[bet["status"]]
        bettor_name = await self._name(guild.id, bet["bettor_id"])
        pick_name = await self._name(guild.id, bet["driver_id"])
        embed = discord.Embed(
            title=f"🎲 Bet #{bet['id']} — {ev['name']} (Division {ev['division']})",
            description=f"**{status_text}**",
            color=color,
        )
        embed.add_field(name="Bettor", value=f"{bettor_name} (<@{bet['bettor_id']}>)", inline=False)
        embed.add_field(name="Pick", value=f"**{pick_name}**\n{bet_label(bet['market'], bet['position'])}", inline=False)
        embed.add_field(name="Stake", value=money(bet["stake"]), inline=True)
        embed.add_field(name="Rate", value=f"×{bet['rate']:g}", inline=True)
        embed.add_field(name="Pays out", value=money(round(bet["stake"] * bet["rate"])), inline=True)
        if bet["status"] in ("won", "lost"):
            embed.add_field(name="Result", value=f"Paid **{money(bet['payout'])}**" if bet["status"] == "won" else "No payout", inline=False)

        # Warn mods if the bettor races in this division (they decide whether to accept).
        assignment = await self.db.get_division_assignment(guild.id, bet["bettor_id"], ev["division"])
        if assignment:
            note = f"⚠️ The bettor drives for **{assignment['team_name']}** in Division {ev['division']}."
            if bet["bettor_id"] == bet["driver_id"]:
                note += " They are betting on **themselves**."
            embed.add_field(name="Heads up", value=note, inline=False)
        embed.set_footer(text=f"Event #{ev['id']}")
        return embed

    # ---------------- Review buttons ----------------

    async def handle_review(self, interaction: discord.Interaction, accept: bool):
        if not is_mod(interaction.user):
            await interaction.response.send_message("Only mods can review bets.", ephemeral=True)
            return
        bet = await self.db.get_bet_by_message(interaction.message.id)
        if not bet:
            await interaction.response.send_message("I can't find this bet any more.", ephemeral=True)
            return
        new_status = "accepted" if accept else "declined"
        if not await self.db.set_bet_status_if(bet["id"], "pending", new_status):
            await interaction.response.send_message("Someone already handled this bet.", ephemeral=True)
            return
        if not accept:
            await self._refund(bet)

        ev = await self.db.get_event(interaction.guild_id, bet["event_id"])
        fresh = await self.db.get_bet(interaction.guild_id, bet["id"])
        await interaction.response.edit_message(embed=await self.build_bet_embed(interaction.guild, fresh, ev), view=None)
        await self._refresh_event_message(interaction.guild, ev)

        pick = await self._name(interaction.guild_id, bet["driver_id"])
        if accept:
            await self._dm(bet["bettor_id"], f"✅ Your bet #{bet['id']} on **{pick}** ({bet_label(bet['market'], bet['position'])}) was accepted.")
        else:
            await self._dm(
                bet["bettor_id"],
                f"❌ Your bet #{bet['id']} on **{pick}** was declined. Your {money(bet['stake'])} stake was refunded.",
            )

    # ---------------- Autocomplete ----------------

    async def _event_choices(self, interaction, current, statuses):
        events = await self.db.list_events(interaction.guild_id, statuses)
        out = []
        for ev in events:
            label = f"#{ev['id']} {ev['name']} (D{ev['division']})"
            if current.lower() in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=ev["id"]))
        return out[:25]

    async def _driver_choices(self, interaction, current):
        event_id = getattr(interaction.namespace, "event", None)
        if not isinstance(event_id, int):
            return []
        entries = await self.db.get_event_entries(event_id)
        out = []
        for e in entries:
            name = e["driver_name"] or str(e["user_id"])
            if current.lower() in name.lower():
                out.append(app_commands.Choice(name=name[:100], value=str(e["user_id"])))
        return out[:25]

    async def _parse_driver(self, interaction, event_id: int, driver: str):
        """Returns (user_id, error). The driver must be on the event's entry list."""
        try:
            uid = int(driver)
        except ValueError:
            return None, "Pick a driver from the list that appears while you type."
        entries = await self.db.get_event_entries(event_id)
        if uid not in {e["user_id"] for e in entries}:
            return None, "That driver isn't on this event's entry list."
        return uid, None

    # ---------------- Player commands ----------------

    @app_commands.command(name="bet", description="Bet your personal cash on how a driver finishes in an event.")
    @app_commands.describe(
        event="The event to bet on",
        driver="The driver you're betting on",
        market="What you think will happen",
        stake="How much of your cash to bet",
        position="Finishing position (only for 'Exact finishing position')",
    )
    @app_commands.choices(market=MARKET_CHOICES)
    async def bet(
        self,
        interaction: discord.Interaction,
        event: int,
        driver: str,
        market: app_commands.Choice[str],
        stake: app_commands.Range[int, 1],
        position: app_commands.Range[int, 1, 20] = None,
    ):
        guild = interaction.guild
        settings = await self.db.get_economy_settings(guild.id)
        bets_channel = guild.get_channel(settings["bets_channel_id"]) if settings["bets_channel_id"] else None
        if bets_channel is None:
            await interaction.response.send_message(
                "Betting isn't set up yet. A mod needs to choose the bets channel with `/economysetup`.", ephemeral=True
            )
            return

        me = await self.db.get_driver(guild.id, interaction.user.id)
        if not me or not me.get("driver_name"):
            await interaction.response.send_message(
                "You need a driver profile (and some cash) to bet. Ask a mod to set one up.", ephemeral=True
            )
            return

        ev = await self.db.get_event(guild.id, event)
        if not ev:
            await interaction.response.send_message("I can't find that event.", ephemeral=True)
            return
        if ev["status"] != "open":
            await interaction.response.send_message("Betting on this event is closed.", ephemeral=True)
            return

        driver_id, err = await self._parse_driver(interaction, ev["id"], driver)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        market_value = market.value
        if market_value == "exact" and position is None:
            await interaction.response.send_message(
                "For an exact-position bet, fill in the **position** option (1-20).", ephemeral=True
            )
            return
        if market_value != "exact":
            position = None

        if await self.db.count_active_user_bets(ev["id"], interaction.user.id) >= MAX_BETS_PER_EVENT:
            await interaction.response.send_message(
                f"You already have {MAX_BETS_PER_EVENT} bets on this event, which is the maximum.", ephemeral=True
            )
            return

        new_cash = await self.db.change_driver_cash(guild.id, interaction.user.id, -stake)
        if new_cash is None:
            await interaction.response.send_message(
                f"You don't have enough cash. You have **{money(me.get('cash') or 0)}**.", ephemeral=True
            )
            return

        odds = await self.db.get_event_odds(ev["id"])
        rate = odds.get((driver_id, market_value), ev[f"rate_{market_value}"])
        bet_id = await self.db.create_bet(
            guild.id, ev["id"], interaction.user.id, driver_id, market_value, position, stake, rate
        )
        bet = await self.db.get_bet(guild.id, bet_id)

        try:
            message = await bets_channel.send(
                embed=await self.build_bet_embed(guild, bet, ev), view=BetReviewView(self)
            )
        except (discord.Forbidden, discord.HTTPException):
            await self._refund(bet)
            await self.db.set_bet_status(bet_id, "void")
            await interaction.response.send_message(
                "I couldn't post your bet to the mods' channel, so nothing was taken. Tell a mod.", ephemeral=True
            )
            return
        await self.db.set_bet_message(bet_id, message.channel.id, message.id)
        await self._refresh_event_message(guild, ev)

        pick = await self._name(guild.id, driver_id)
        await interaction.response.send_message(
            f"🎲 Bet **#{bet_id}** sent to the mods for review.\n"
            f"**{pick}** — {bet_label(market_value, position)}\n"
            f"Stake **{money(stake)}** (held now, refunded if declined) • ×{rate:g} → "
            f"pays **{money(round(stake * rate))}** if it wins.\n"
            f"Your cash: **{money(new_cash)}**",
            ephemeral=True,
        )

    @bet.autocomplete("event")
    async def bet_event_ac(self, interaction: discord.Interaction, current: str):
        return await self._event_choices(interaction, current, ("open",))

    @bet.autocomplete("driver")
    async def bet_driver_ac(self, interaction: discord.Interaction, current: str):
        return await self._driver_choices(interaction, current)

    @app_commands.command(name="mybets", description="Show your recent bets.")
    async def mybets(self, interaction: discord.Interaction):
        rows = await self.db.list_user_bets(interaction.guild_id, interaction.user.id)
        if not rows:
            await interaction.response.send_message("You haven't placed any bets yet.", ephemeral=True)
            return
        lines, event_names = [], {}
        for b in rows:
            if b["event_id"] not in event_names:
                ev = await self.db.get_event(interaction.guild_id, b["event_id"])
                event_names[b["event_id"]] = ev["name"] if ev else "?"
            pick = await self._name(interaction.guild_id, b["driver_id"])
            tail = f" → won **{money(b['payout'])}**" if b["status"] == "won" else ""
            lines.append(
                f"{STATUS_EMOJI[b['status']]} **#{b['id']}** {event_names[b['event_id']]}: {pick} — "
                f"{bet_label(b['market'], b['position'])} • {money(b['stake'])} ×{b['rate']:g}{tail}"
            )
        await interaction.response.send_message("\n".join(lines)[:1990], ephemeral=True)

    @app_commands.command(name="balance", description="Check your personal cash balance.")
    async def balance(self, interaction: discord.Interaction):
        me = await self.db.get_driver(interaction.guild_id, interaction.user.id)
        if not me or not me.get("driver_name"):
            await interaction.response.send_message(
                "You don't have a driver profile yet, so no personal cash either. "
                "Ask a mod to set one up with `/setdriver`.",
                ephemeral=True,
            )
            return
        cash = me.get("cash") or 0
        await interaction.response.send_message(
            f"\U0001F4B5 Your personal cash: **{money(cash)}**",
            ephemeral=True,
        )

    # ---------------- Mod commands ----------------

    async def _cash_target(self, interaction, member):
        driver = await self.db.get_driver(interaction.guild_id, member.id)
        if not driver or not driver.get("driver_name"):
            await interaction.response.send_message(
                f"{member.mention} doesn't have a driver profile yet. Set one first with `/setdriver`.",
                ephemeral=True,
            )
            return None
        return driver

    @app_commands.command(name="addcash", description="[Mod] Give a driver betting cash.")
    @app_commands.describe(member="Driver", amount="Cash to give")
    @mod_only()
    async def addcash(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1]):
        driver = await self._cash_target(interaction, member)
        if not driver:
            return
        new_cash = await self.db.change_driver_cash(interaction.guild_id, member.id, amount, allow_negative=True)
        await interaction.response.send_message(
            f"\U0001F4B0 Gave **{money(amount)}** to **{driver['driver_name']}**. "
            f"New cash: **{money(new_cash)}**"
        )

    @app_commands.command(name="removecash", description="[Mod] Take betting cash from a driver.")
    @app_commands.describe(member="Driver", amount="Cash to take")
    @mod_only()
    async def removecash(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1]):
        driver = await self._cash_target(interaction, member)
        if not driver:
            return
        new_cash = await self.db.change_driver_cash(interaction.guild_id, member.id, -amount)
        if new_cash is None:
            await interaction.response.send_message(
                f"**{driver['driver_name']}** only has **{money(driver.get('cash') or 0)}**.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"\U0001F4B8 Removed **{money(amount)}** from **{driver['driver_name']}**. "
            f"New cash: **{money(new_cash)}**"
        )

    @app_commands.command(name="setcash", description="[Mod] Set a driver's betting cash to an exact amount.")
    @app_commands.describe(member="Driver", amount="Exact cash to set")
    @mod_only()
    async def setcash(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 0]):
        driver = await self._cash_target(interaction, member)
        if not driver:
            return
        await self.db.set_driver_cash(interaction.guild_id, member.id, amount)
        await interaction.response.send_message(
            f"\U0001F4B0 Set **{driver['driver_name']}**'s cash to **{money(amount)}**."
        )

    @app_commands.command(name="events", description="List recent betting events.")
    async def events(self, interaction: discord.Interaction):
        rows = await self.db.list_events(interaction.guild_id, ("open", "closed", "settled"))
        if not rows:
            await interaction.response.send_message("No events yet. A mod can create one with `/createevent`.")
            return
        icon = {"open": "\U0001F7E2", "closed": "\U0001F512", "settled": "\U0001F3C1"}
        lines = [
            f"{icon.get(e['status'], '')} **#{e['id']} {e['name']}** \u2014 Division {e['division']} \u2014 {e['status']}"
            for e in rows[:15]
        ]
        await interaction.response.send_message("\n".join(lines))

    @app_commands.command(
        name="viewevent",
        description="Show an event's live betting window here (updates automatically as bets come in).",
    )
    @app_commands.describe(event="Event")
    async def viewevent(self, interaction: discord.Interaction, event: int):
        ev = await self.db.get_event(interaction.guild_id, event)
        if not ev:
            await interaction.response.send_message("I can't find that event. Check the number with `/events`.", ephemeral=True)
            return
        await interaction.response.send_message(embed=await self.build_event_embed(interaction.guild, ev))
        if ev["status"] in ("open", "closed"):
            message = await interaction.original_response()
            await self.db.set_event_message(ev["id"], message.channel.id, message.id)

    @app_commands.command(name="economysetup", description="[Mod] Choose the channel where bets are posted for review.")
    @app_commands.describe(channel="Channel for bet review messages")
    @mod_only()
    async def economysetup(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await self.db.set_bets_channel(interaction.guild_id, channel.id)
        await interaction.response.send_message(
            f"\U0001F3E6 Betting set up. Bets will be posted in {channel.mention} for review."
        )

    @app_commands.command(name="createevent", description="[Mod] Open betting on a race. The entry list is that division's drivers.")
    @app_commands.describe(
        name="Race name (e.g. Hungarian GP)",
        division="Which division is racing",
        rate_win="Payout multiplier if the pick wins (e.g. 5 = stake ×5)",
        rate_podium="Payout multiplier for a podium",
        rate_top10="Payout multiplier for a top 10 finish",
        rate_dnf="Payout multiplier for a DNF",
        rate_exact="Payout multiplier for an exact position",
    )
    @app_commands.choices(division=DIVISION_CHOICES)
    @mod_only()
    async def createevent(
        self,
        interaction: discord.Interaction,
        name: str,
        division: app_commands.Choice[int],
        rate_win: Rate = DEFAULT_RATES["win"],
        rate_podium: Rate = DEFAULT_RATES["podium"],
        rate_top10: Rate = DEFAULT_RATES["top10"],
        rate_dnf: Rate = DEFAULT_RATES["dnf"],
        rate_exact: Rate = DEFAULT_RATES["exact"],
    ):
        lineup = await self.db.get_division_lineup(interaction.guild_id, division.value)
        entry_ids = [r["user_id"] for r in lineup if r["role"] == "driver" and r["driver_name"]]
        if not entry_ids:
            await interaction.response.send_message(
                f"Division {division.value} has no drivers in its lineup yet.", ephemeral=True
            )
            return
        if await self.db.get_licence_enforce(interaction.guild_id):
            season = await self.db.get_active_season(interaction.guild_id)
            unlicensed = [
                r["driver_name"] for r in lineup
                if r["role"] == "driver" and r["driver_name"]
                and not await self.db.has_valid_licence(interaction.guild_id, r["user_id"], season)
            ]
            if unlicensed:
                await interaction.response.send_message(
                    "🪪 Licence enforcement is ON — these drivers don't have a valid Super Licence for "
                    f"Season {season}: **{', '.join(unlicensed)}**.\n"
                    "Have them pay with `/licence`, exempt them with `/exemptlicence`, or turn enforcement "
                    "off with `/licencetoggle`.",
                    ephemeral=True,
                )
                return
        event_id = await self.db.create_event(
            interaction.guild_id, name, division.value, interaction.channel_id,
            {"exact": rate_exact, "win": rate_win, "podium": rate_podium, "top10": rate_top10, "dnf": rate_dnf},
            entry_ids,
        )
        ev = await self.db.get_event(interaction.guild_id, event_id)
        await interaction.response.send_message(embed=await self.build_event_embed(interaction.guild, ev))
        message = await interaction.original_response()
        await self.db.set_event_message(event_id, message.channel.id, message.id)

    @app_commands.command(name="setodds", description="[Mod] Give one driver a special payout rate for one bet type.")
    @app_commands.describe(event="Event", driver="Driver", market="Bet type", rate="Payout multiplier (applies to new bets only)")
    @app_commands.choices(market=MARKET_CHOICES)
    @mod_only()
    async def setodds(
        self, interaction: discord.Interaction, event: int, driver: str, market: app_commands.Choice[str], rate: Rate
    ):
        ev = await self.db.get_event(interaction.guild_id, event)
        if not ev or ev["status"] not in ("open", "closed"):
            await interaction.response.send_message("I can't find an active event with that number.", ephemeral=True)
            return
        driver_id, err = await self._parse_driver(interaction, ev["id"], driver)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await self.db.set_event_odds(ev["id"], driver_id, market.value, rate)
        await self._refresh_event_message(interaction.guild, ev)
        await interaction.response.send_message(
            f"✅ {await self._name(interaction.guild_id, driver_id)} — {market.name}: **×{rate:g}** "
            f"(only affects bets placed from now on)."
        )

    @app_commands.command(name="closebets", description="[Mod] Stop accepting new bets on an event.")
    @app_commands.describe(event="Event")
    @mod_only()
    async def closebets(self, interaction: discord.Interaction, event: int):
        ev = await self.db.get_event(interaction.guild_id, event)
        if not ev:
            await interaction.response.send_message("I can't find that event.", ephemeral=True)
            return
        if not await self.db.set_event_status_if(ev["id"], ("open",), "closed"):
            await interaction.response.send_message("That event isn't open.", ephemeral=True)
            return
        await self._refresh_event_message(interaction.guild, ev)
        await interaction.response.send_message(f"🔒 Betting on **{ev['name']}** is now closed.")

    @app_commands.command(name="setresult", description="[Mod] Enter how a driver finished (needed for drivers people bet on).")
    @app_commands.describe(event="Event", driver="Driver", position="Finishing position", dnf="Tick if the driver did not finish")
    @mod_only()
    async def setresult(
        self,
        interaction: discord.Interaction,
        event: int,
        driver: str,
        position: app_commands.Range[int, 1, 20] = None,
        dnf: bool = False,
    ):
        ev = await self.db.get_event(interaction.guild_id, event)
        if not ev or ev["status"] not in ("open", "closed"):
            await interaction.response.send_message("I can't find an unsettled event with that number.", ephemeral=True)
            return
        driver_id, err = await self._parse_driver(interaction, ev["id"], driver)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        if not dnf and position is None:
            await interaction.response.send_message("Give a **position**, or tick **dnf**.", ephemeral=True)
            return
        await self.db.set_event_result(ev["id"], driver_id, None if dnf else position, dnf)
        name = await self._name(interaction.guild_id, driver_id)
        await interaction.response.send_message(
            f"📋 {name}: **{'DNF' if dnf else f'P{position}'}** saved for {ev['name']}.", ephemeral=True
        )

    @app_commands.command(name="settleevent", description="[Mod] Pay out the winning bets for an event.")
    @app_commands.describe(event="Event")
    @mod_only()
    async def settleevent(self, interaction: discord.Interaction, event: int):
        guild = interaction.guild
        ev = await self.db.get_event(guild.id, event)
        if not ev:
            await interaction.response.send_message("I can't find that event.", ephemeral=True)
            return
        if ev["status"] not in ("open", "closed"):
            await interaction.response.send_message(f"That event is already **{ev['status']}**.", ephemeral=True)
            return

        accepted = await self.db.list_event_bets(ev["id"], ["accepted"])
        results = await self.db.get_event_results(ev["id"])
        missing = {b["driver_id"] for b in accepted} - set(results)
        if missing:
            names = [await self._name(guild.id, uid) for uid in missing]
            await interaction.response.send_message(
                "Enter results first with `/setresult` for: " + ", ".join(f"**{n}**" for n in names), ephemeral=True
            )
            return

        await interaction.response.defer()
        if not await self.db.set_event_status_if(ev["id"], ("open", "closed"), "settled"):
            await interaction.followup.send("Someone else is settling this event.", ephemeral=True)
            return

        # Bets nobody reviewed are refunded.
        voided = 0
        for b in await self.db.list_event_bets(ev["id"], ["pending"]):
            if await self.db.set_bet_status_if(b["id"], "pending", "void"):
                await self._refund(b)
                voided += 1

        winners, lost, total_paid, total_staked = [], 0, 0, 0
        for b in accepted:
            total_staked += b["stake"]
            if bet_wins(b, results[b["driver_id"]]):
                payout = round(b["stake"] * b["rate"])
                if await self.db.set_bet_status_if(b["id"], "accepted", "won", payout):
                    await self.db.change_driver_cash(guild.id, b["bettor_id"], payout, allow_negative=True)
                    total_paid += payout
                    pick = await self._name(guild.id, b["driver_id"])
                    winners.append(
                        f"🏆 <@{b['bettor_id']}> won **{money(payout)}** — {pick}: {bet_label(b['market'], b['position'])}"
                    )
            else:
                if await self.db.set_bet_status_if(b["id"], "accepted", "lost", 0):
                    lost += 1

        bonuses = await self.db.settle_event_bonuses(guild.id, ev["id"])

        embed = discord.Embed(
            title=f"🏁 {ev['name']} — bets settled", color=discord.Color.gold()
        )
        res_lines = []
        for uid, r in results.items():
            res_lines.append(f"{await self._name(guild.id, uid)}: {'DNF' if r['dnf'] else 'P' + str(r['position'])}")
        if res_lines:
            embed.add_field(name="Results used", value="\n".join(res_lines)[:1000], inline=False)
        embed.add_field(
            name="Winners" if winners else "Winners",
            value="\n".join(winners)[:1000] if winners else "Nobody won this time.",
            inline=False,
        )
        if bonuses:
            bonus_lines = []
            for team, name, _uid, bonus_type, amount, _tb, _dc in bonuses:
                icon = "🏆" if bonus_type == "win" else "🥈"
                bonus_lines.append(
                    f"{icon} **{name}** — {money(amount)} {bonus_type} bonus → {team}"
                )
            embed.add_field(name="Contract bonuses", value="\n".join(bonus_lines)[:1000], inline=False)
        embed.add_field(
            name="Totals",
            value=f"Staked {money(total_staked)} • Paid out {money(total_paid)} • {len(winners)} won, {lost} lost"
                  + (f" • {voided} unreviewed bet(s) refunded" if voided else ""),
            inline=False,
        )
        await interaction.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=True))
        ev_fresh = await self.db.get_event(guild.id, ev["id"])
        await self._refresh_event_message(guild, ev_fresh)

    @app_commands.command(name="cancelevent", description="[Mod] Cancel an event and refund every stake.")
    @app_commands.describe(event="Event")
    @mod_only()
    async def cancelevent(self, interaction: discord.Interaction, event: int):
        ev = await self.db.get_event(interaction.guild_id, event)
        if not ev:
            await interaction.response.send_message("I can't find that event.", ephemeral=True)
            return
        await interaction.response.defer()
        if not await self.db.set_event_status_if(ev["id"], ("open", "closed"), "cancelled"):
            await interaction.followup.send(f"That event is already **{ev['status']}**.", ephemeral=True)
            return
        refunded = 0
        for b in await self.db.list_event_bets(ev["id"], ["pending", "accepted"]):
            if await self.db.set_bet_status_if(b["id"], b["status"], "void"):
                await self._refund(b)
                refunded += 1
        await self._refresh_event_message(interaction.guild, ev)
        await interaction.followup.send(f"🚫 **{ev['name']}** was cancelled. {refunded} bet(s) refunded.")

    @setodds.autocomplete("event")
    @setresult.autocomplete("event")
    @closebets.autocomplete("event")
    @settleevent.autocomplete("event")
    @cancelevent.autocomplete("event")
    @viewevent.autocomplete("event")
    async def mod_event_ac(self, interaction: discord.Interaction, current: str):
        return await self._event_choices(interaction, current, ("open", "closed"))

    @setodds.autocomplete("driver")
    @setresult.autocomplete("driver")
    async def mod_driver_ac(self, interaction: discord.Interaction, current: str):
        return await self._driver_choices(interaction, current)

    # ---------------- Errors ----------------

    @events.error
    @viewevent.error
    @addcash.error
    @removecash.error
    @setcash.error
    @economysetup.error
    @createevent.error
    @setodds.error
    @closebets.error
    @setresult.error
    @settleevent.error
    @cancelevent.error
    @bet.error
    @mybets.error
    async def on_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CheckFailure):
            text = "You don't have permission to use this command."
        else:
            text = f"Something went wrong: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
        if not isinstance(error, app_commands.CheckFailure):
            raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(Betting(bot))
