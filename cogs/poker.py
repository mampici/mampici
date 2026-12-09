"""No-Limit Texas Hold'em poker for the league.

Real cash, fixed buy-in (set by mods with /setpoker), everyone can start a
table. Sit & Go style: everyone buys in, play hands until one player has all
the chips, winner is paid their stack. Hole cards are sent by DM.
"""

import asyncio
import itertools
import logging
import random

import discord
from discord import app_commands
from discord.ext import commands

from permissions import is_mod, mod_only

logger = logging.getLogger("bot.poker")

BUY_IN_DEFAULT = 10_000
MIN_PLAYERS = 2
MAX_PLAYERS = 9
TURN_SECONDS = 90      # auto check/fold after this long on your turn
PAUSE_SECONDS = 12     # pause between hands so results can be read

SUITS = "\u2660\u2665\u2666\u2663"  # spades hearts diamonds clubs
RANK_NAMES = {2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9",
              10: "10", 11: "J", 12: "Q", 13: "K", 14: "A"}
HAND_NAMES = ["High Card", "Pair", "Two Pair", "Three of a Kind", "Straight",
              "Flush", "Full House", "Four of a Kind", "Straight Flush"]


def money(amount) -> str:
    return f"${int(amount):,}"


def card_str(card) -> str:
    return f"{RANK_NAMES[card[0]]}{SUITS[card[1]]}"


def cards_str(cards) -> str:
    return " ".join(card_str(c) for c in cards) if cards else "\u2014"


# ---------------- Hand evaluation ----------------

def eval5(cards):
    """Returns a comparable (category, tiebreakers) for the best 5-card value."""
    ranks = sorted((c[0] for c in cards), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    uniq = sorted(set(ranks), reverse=True)
    straight_high = None
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_high = uniq[0]
        elif uniq == [14, 5, 4, 3, 2]:
            straight_high = 5  # the wheel A-2-3-4-5
    counts = {}
    for r in ranks:
        counts[r] = counts.get(r, 0) + 1
    groups = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    kickers = tuple(r for r in ranks if counts[r] == 1)
    if flush and straight_high is not None:
        return (8, (straight_high,))
    if groups[0][1] == 4:
        return (7, (groups[0][0], groups[1][0]))
    if groups[0][1] == 3 and groups[1][1] == 2:
        return (6, (groups[0][0], groups[1][0]))
    if flush:
        return (5, tuple(ranks))
    if straight_high is not None:
        return (4, (straight_high,))
    if groups[0][1] == 3:
        return (3, (groups[0][0],) + kickers)
    if groups[0][1] == 2 and groups[1][1] == 2:
        pair_hi = max(groups[0][0], groups[1][0])
        pair_lo = min(groups[0][0], groups[1][0])
        return (2, (pair_hi, pair_lo) + kickers[:1])
    if groups[0][1] == 2:
        return (1, (groups[0][0],) + kickers)
    return (0, tuple(ranks))


def best7(cards):
    """Best 5-card evaluation from 5-7 cards."""
    if len(cards) <= 5:
        return eval5(cards)
    return eval5(max(itertools.combinations(cards, 5), key=eval5))


def hand_name(eval_result) -> str:
    return HAND_NAMES[eval_result[0]]


def new_deck():
    deck = [(r, s) for r in range(2, 15) for s in range(4)]
    random.shuffle(deck)
    return deck


# ---------------- Players / table ----------------

class Player:
    def __init__(self, user_id: int, name: str):
        self.user_id = user_id
        self.name = name
        self.stack = 0        # tournament chips
        self.bet = 0          # chips in front this street
        self.contrib = 0      # total put in this hand
        self.hole = []
        self.folded = False
        self.allin = False
        self.acted = False
        self.was_raise = False
        self.out = False      # eliminated from the tournament
        self.eval = None      # set at showdown

    @property
    def live(self) -> bool:
        return not self.out

    @property
    def in_play(self) -> int:
        """Chips that still belong to them (stack + this hand's contributions)."""
        return self.stack + self.contrib


class PokerTable:
    def __init__(self, cog: "Poker", guild: discord.Guild, channel, host_id: int, buy_in: int):
        self.cog = cog
        self.guild = guild
        self.channel = channel
        self.host_id = host_id
        self.buy_in = buy_in
        self.sb = max(10, buy_in // 100)
        self.bb = self.sb * 2
        self.phase = "lobby"  # lobby | running | finished
        self.players: list[Player] = []
        self.message = None
        self.view = None
        self.task = None
        # per-hand state
        self.deck = []
        self.board = []
        self.pot = 0
        self.current_bet = 0
        self.min_raise = self.bb
        self.dealer = -1
        self.turn_event = None
        self._turn_idx = None
        self.stage = "Pre-flop"
        self.paid = False

    # ---------- helpers ----------

    def seat_of(self, user_id: int):
        return next((i for i, p in enumerate(self.players) if p.user_id == user_id), None)

    def _current_actor(self):
        if self.phase != "running" or self._turn_idx is None:
            return None
        if self._turn_idx >= len(self.players):
            return None
        p = self.players[self._turn_idx]
        if p.folded or p.allin or p.out:
            return None
        return p

    def contenders(self):
        return [p for p in self.players if not p.folded]

    def folded_out(self) -> bool:
        return len(self.contenders()) <= 1

    def can_bet(self) -> bool:
        live = self.contenders()
        if len(live) <= 1:
            return False
        return len([p for p in live if not p.allin]) >= 2

    async def add_cash(self, user_id: int, amount: int):
        await self.cog.db.change_driver_cash(self.guild.id, user_id, amount)

    async def pay_all_in_play(self):
        """Pay every seated player the chips that still belong to them."""
        for p in self.players:
            if p.in_play > 0:
                await self.add_cash(p.user_id, p.in_play)
                p.stack = 0
                p.contrib = 0

    # ---------- rendering ----------

    def lobby_embed(self) -> discord.Embed:
        e = discord.Embed(
            title="\U0001f0cf Poker table \u2014 lobby",
            description=(
                f"Buy-in: **{money(self.buy_in)}** (taken from your cash when you sit down)\n"
                f"Blinds: {money(self.sb)} / {money(self.bb)} \u00b7 "
                f"{MIN_PLAYERS}-{MAX_PLAYERS} players \u00b7 No-Limit Texas Hold'em\n"
                f"Winner takes all. Hole cards arrive in your DMs \u2014 make sure they're open!"
            ),
            color=discord.Color.dark_green(),
        )
        if self.players:
            e.add_field(name=f"Seated ({len(self.players)}/{MAX_PLAYERS})",
                        value="\n".join(p.name for p in self.players), inline=False)
        e.set_footer(text="Host presses Start when everyone is seated.")
        return e

    def table_embed(self, result: str | None = None) -> discord.Embed:
        e = discord.Embed(title="\U0001f0cf Poker \u2014 No-Limit Hold'em",
                          color=discord.Color.dark_green())
        if result:
            e.add_field(name="\U0001f3c6 Hand result", value=result, inline=False)
        else:
            e.description = (f"**{self.stage}** \u00b7 Board: {cards_str(self.board)} "
                             f"\u00b7 Pot: {money(self.pot)}")
        lines = []
        for i, p in enumerate(self.players):
            marks = []
            if i == self.dealer and self.phase == "running":
                marks.append("\U0001f534")
            if p.folded and self.phase == "running":
                marks.append("folded")
            if p.allin and self.phase == "running":
                marks.append("ALL-IN")
            mark = f" ({', '.join(marks)})" if marks else ""
            bet = f" \u00b7 bet {money(p.bet)}" if p.bet and not p.folded else ""
            turn = " \u27a1\ufe0f" if self._current_actor() is p else ""
            lines.append(f"{turn}**{p.name}**{mark} \u00b7 {money(p.stack)}{bet}")
        e.add_field(name=f"Players ({len([p for p in self.players if p.live])})",
                    value="\n".join(lines) or "\u2014", inline=False)
        if self.phase == "running" and not result and self._turn_idx is not None:
            actor = self._current_actor()
            if actor is not None:
                call = self.current_bet - actor.bet
                what = f"call {money(call)}" if call > 0 else "check"
                e.set_footer(text=f"{actor.name} to act ({what}) \u00b7 auto after {TURN_SECONDS}s")
        return e

    async def render(self, result: str | None = None):
        if self.channel is None or self.message is None:
            return
        try:
            await self.message.edit(embed=self.table_embed(result), view=self.view)
        except discord.HTTPException:
            pass

    # ---------- lobby actions ----------

    async def join(self, interaction: discord.Interaction):
        if self.phase != "lobby":
            return await interaction.response.send_message(
                "The game already started.", ephemeral=True)
        if self.seat_of(interaction.user.id) is not None:
            return await interaction.response.send_message("You're already seated.", ephemeral=True)
        if len(self.players) >= MAX_PLAYERS:
            return await interaction.response.send_message("The table is full (9).", ephemeral=True)
        driver = await self.cog.db.get_driver(self.guild.id, interaction.user.id)
        cash = (driver or {}).get("cash") or 0
        if cash < self.buy_in:
            return await interaction.response.send_message(
                f"You need {money(self.buy_in)} in cash to sit down (you have {money(cash)}). "
                f"Check /balance.", ephemeral=True)
        await self.add_cash(interaction.user.id, -self.buy_in)
        p = Player(interaction.user.id, interaction.user.display_name)
        p.stack = self.buy_in  # the cash taken above becomes their table chips
        self.players.append(p)
        await interaction.response.send_message(
            f"\U0001f0cf {interaction.user.display_name} sat down "
            f"(\u2212{money(self.buy_in)}). {len(self.players)}/{MAX_PLAYERS} seats taken.")
        await self.render()

    async def leave(self, interaction: discord.Interaction):
        if self.phase != "lobby":
            return await interaction.response.send_message(
                "The game already started \u2014 you can't leave now.", ephemeral=True)
        for p in self.players:
            if p.user_id == interaction.user.id:
                self.players.remove(p)
                await self.add_cash(interaction.user.id, self.buy_in)
                await interaction.response.send_message(
                    f"\U0001f6aa {interaction.user.display_name} left the table "
                    f"(buy-in refunded).")
                break
        else:
            return await interaction.response.send_message("You're not seated.", ephemeral=True)
        await self.render()

    async def start(self, interaction: discord.Interaction):
        if self.phase != "lobby":
            return await interaction.response.send_message("Already running.", ephemeral=True)
        if interaction.user.id != self.host_id and not is_mod(interaction.user):
            return await interaction.response.send_message(
                "Only the host (or a mod) can start the game.", ephemeral=True)
        if len(self.players) < MIN_PLAYERS:
            return await interaction.response.send_message(
                f"Need at least {MIN_PLAYERS} players.", ephemeral=True)
        self.phase = "running"
        self.view = GameView(self)
        await interaction.response.defer()
        await interaction.followup.send("\U0001f3b2 Shuffling up! Good luck everyone.")
        self.task = asyncio.create_task(self.run())

    async def cancel(self, interaction: discord.Interaction):
        if self.phase != "lobby":
            return await interaction.response.send_message(
                "Use /pokerclose (mod) to end a running game.", ephemeral=True)
        if interaction.user.id != self.host_id and not is_mod(interaction.user):
            return await interaction.response.send_message(
                "Only the host (or a mod) can cancel the table.", ephemeral=True)
        self.paid = True
        await self.pay_all_in_play()
        self.phase = "finished"
        self.cog.tables.pop(self.guild.id, None)
        await interaction.response.send_message(
            "\U0001f6d1 Table cancelled \u2014 all buy-ins refunded.")
        await self.render()

    # ---------- the tournament ----------

    async def run(self):
        try:
            while True:
                alive = [p for p in self.players if p.live]
                if len(alive) < 2:
                    break
                await self.play_hand()
                for p in self.players:
                    if p.live and p.stack == 0:
                        p.out = True
                await asyncio.sleep(PAUSE_SECONDS)
            await self.finish()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Poker table crashed (guild %s)", self.guild.id)
            if not self.paid:
                self.paid = True
                try:
                    await self.pay_all_in_play()
                except Exception:
                    logger.exception("Poker crash refund failed")
            if self.channel:
                try:
                    await self.channel.send("\u26a0\ufe0f The poker game hit an error \u2014 "
                                            "everyone's remaining chips were paid back.")
                except discord.HTTPException:
                    pass
        finally:
            self.phase = "finished"
            self.cog.tables.pop(self.guild.id, None)

    async def finish(self):
        self.paid = True
        alive = [p for p in self.players if p.live]
        if len(alive) != 1:
            await self.pay_all_in_play()
            return
        w = alive[0]
        total = w.stack + w.contrib
        w.stack = 0
        w.contrib = 0
        await self.add_cash(w.user_id, total)  # pay first, UI after
        e = discord.Embed(
            title="\U0001f3c6 Poker tournament over!",
            description=f"**{w.name}** wins it all: **{money(total)}** paid to their cash.",
            color=discord.Color.gold())
        try:
            if self.message:
                await self.message.edit(embed=e, view=None)
        except Exception:
            pass
        if self.channel:
            try:
                member = self.guild.get_member(w.user_id)
                who = member.mention if member else w.name
                await self.channel.send(f"\U0001f3c6 {who} takes down the poker "
                                        f"tournament \u2014 {money(total)}!")
            except Exception:
                pass

    def rotate_dealer(self):
        if self.dealer < 0:
            self.dealer = random.randrange(len(self.players))
        for _ in range(len(self.players)):
            if self.players[self.dealer].live:
                return
            self.dealer = (self.dealer + 1) % len(self.players)

    async def play_hand(self):
        self.rotate_dealer()
        self.deck = new_deck()
        self.board = []
        self.pot = 0
        self.current_bet = 0
        self.min_raise = self.bb
        self.stage = "Pre-flop"
        self._turn_idx = None
        for p in self.players:
            p.bet = 0
            p.contrib = 0
            p.folded = not p.live
            p.allin = False
            p.acted = False
            p.hole = []
        await self.render()

        n = len(self.players)
        if n == 2:
            sb_i = self.dealer
            bb_i = (self.dealer + 1) % n
        else:
            sb_i = (self.dealer + 1) % n
            bb_i = (self.dealer + 2) % n
        self.post_blind(sb_i, self.sb)
        self.post_blind(bb_i, self.bb)
        if self.folded_out():
            await self.award_fold()
            return

        for p in self.players:
            if not p.folded:
                p.hole = [self.deck.pop(), self.deck.pop()]
                await self.cog.dm_cards(p, self)
        first = bb_i if n > 2 else sb_i  # heads-up: dealer (SB) acts first pre-flop
        await self.betting_round(first)
        if self.folded_out():
            await self.award_fold()
            return

        for stage, count in (("Flop", 3), ("Turn", 1), ("River", 1)):
            self.collect_bets()
            self.stage = stage
            self.board += [self.deck.pop() for _ in range(count)]
            self.current_bet = 0
            self.min_raise = self.bb
            for p in self.players:
                p.acted = False
            await self.render()
            if self.can_bet():
                await self.betting_round(self.first_postflop())
                if self.folded_out():
                    await self.award_fold()
                    return
        self.collect_bets()
        await self.showdown()

    def post_blind(self, idx: int, amount: int):
        p = self.players[idx]
        pay = min(amount, p.stack)
        p.stack -= pay
        p.bet += pay
        p.contrib += pay
        self.pot += pay
        if p.stack == 0:
            p.allin = True
        # a short all-in blind never lowers the bet others must call
        self.current_bet = max(self.current_bet, amount)

    def collect_bets(self):
        for p in self.players:
            p.bet = 0

    def first_postflop(self) -> int:
        n = len(self.players)
        idx = (self.dealer + 1) % n  # heads-up: non-dealer; otherwise left of dealer
        for _ in range(n):
            p = self.players[idx]
            if not p.folded and not p.allin:
                return idx
            idx = (idx + 1) % n
        return (self.dealer + 1) % n

    async def betting_round(self, first_idx: int):
        n = len(self.players)
        order = []
        idx = first_idx
        for _ in range(n):
            p = self.players[idx]
            if not p.folded and not p.allin:
                order.append(idx)
            idx = (idx + 1) % n
        while order and not self.folded_out():
            idx = order.pop(0)
            p = self.players[idx]
            if p.folded or p.allin:
                continue
            if p.bet >= self.current_bet and p.acted:
                continue
            self._turn_idx = idx
            self.turn_event = asyncio.Event()
            await self.render()
            await self.cog.dm_turn(p, self)
            try:
                # the action itself is applied by the button handler before it
                # sets this event; a timeout auto-plays check/fold
                await asyncio.wait_for(self.turn_event.wait(), TURN_SECONDS)
            except asyncio.TimeoutError:
                await self.apply_action(idx, "check" if self.current_bet == p.bet else "fold")
            # a normal raise (not an all-in) re-opens the action for everyone else
            if p.was_raise and not p.allin:
                order = []
                j = (idx + 1) % n
                for _ in range(n - 1):
                    q = self.players[j]
                    if not q.folded and not q.allin:
                        order.append(j)
                    j = (j + 1) % n
            await asyncio.sleep(0.3)
        self._turn_idx = None

    async def apply_action(self, idx: int, action: str, amount: int = 0) -> bool:
        p = self.players[idx]
        p.was_raise = False
        if action == "fold":
            p.folded = True
        elif action == "check":
            if self.current_bet > p.bet:
                return False
        elif action == "call":
            pay = min(self.current_bet - p.bet, p.stack)
            p.stack -= pay
            p.bet += pay
            p.contrib += pay
            self.pot += pay
            if p.stack == 0:
                p.allin = True
        elif action == "raise":
            target = min(amount, p.bet + p.stack)
            if target <= self.current_bet:
                return False
            pay = target - p.bet
            p.stack -= pay
            p.bet = target
            p.contrib += pay
            self.pot += pay
            if p.stack == 0:
                p.allin = True
            else:
                p.was_raise = True
            if p.bet - self.current_bet >= self.min_raise:
                self.min_raise = p.bet - self.current_bet
            self.current_bet = max(self.current_bet, p.bet)
            for q in self.players:
                if q is not p and not q.folded and not q.allin:
                    q.acted = False
        p.acted = True
        return True

    async def award_fold(self):
        winner = self.contenders()[0]
        self.collect_bets()
        total = self.pot
        winner.stack += total
        self.pot = 0
        for p in self.players:
            p.contrib = 0
        self._turn_idx = None
        await self.render(result=f"**{winner.name}** wins {money(total)} "
                                 f"(everyone else folded).")

    def build_pots(self):
        """Side pots from total contributions. Returns [(amount, [eligible players])]."""
        contribs = {id(p): p.contrib for p in self.players if p.contrib > 0}
        pots = []
        while any(v > 0 for v in contribs.values()):
            lvl = min(v for v in contribs.values() if v > 0)
            amount = 0
            for pid, v in list(contribs.items()):
                take = min(v, lvl)
                amount += take
                contribs[pid] -= take
                if contribs[pid] <= 0:
                    del contribs[pid]
            eligible = [p for p in self.players if not p.folded and p.contrib >= lvl]
            pots.append((amount, eligible))
        return pots

    async def showdown(self):
        self.stage = "Showdown"
        self._turn_idx = None
        contenders = self.contenders()
        for p in contenders:
            p.eval = best7(p.hole + self.board)
        self.collect_bets()
        lines = [f"{p.name}: {cards_str(p.hole)} \u2014 {hand_name(p.eval)}"
                 for p in contenders]
        for amount, eligible in self.build_pots():
            if not eligible:
                continue
            best = max(p.eval for p in eligible)
            winners = [p for p in eligible if p.eval == best]
            share = amount // len(winners)
            remainder = amount - share * len(winners)
            for i, w in enumerate(winners):
                w.stack += share + (remainder if i == 0 else 0)
            names = " & ".join(w.name for w in winners)
            lines.append(f"\U0001f3c6 {names} win(s) {money(amount)} with {hand_name(best)}")
        self.pot = 0
        for p in self.players:
            p.contrib = 0
            p.bet = 0
        await self.render(result="\n".join(lines))

    # ---------- in-game actions ----------

    async def handle_button(self, interaction: discord.Interaction, kind: str):
        if self.phase != "running":
            return await interaction.response.send_message(
                "The game isn't running.", ephemeral=True)
        idx = self.seat_of(interaction.user.id)
        if idx is None:
            return await interaction.response.send_message(
                "You're not in this game.", ephemeral=True)
        if self._turn_idx != idx:
            return await interaction.response.send_message("It's not your turn.", ephemeral=True)
        p = self.players[idx]
        if kind == "fold":
            action = "fold"
        elif kind == "checkcall":
            action = "check" if self.current_bet <= p.bet else "call"
        elif p.bet + p.stack <= self.current_bet:
            action = "call"       # all-in below the current bet is just a call
        else:
            action = "raise"
        amount = p.bet + p.stack if kind == "allin" else 0
        if not await self.apply_action(idx, action, amount):
            return await interaction.response.send_message(
                "That move isn't valid right now.", ephemeral=True)
        await interaction.response.defer()
        await self.render()
        if self.turn_event:
            self.turn_event.set()

    async def do_raise(self, interaction: discord.Interaction, amount: int):
        idx = self.seat_of(interaction.user.id)
        if idx is None or self._turn_idx != idx:
            return await interaction.response.send_message("It's not your turn.", ephemeral=True)
        p = self.players[idx]
        min_to = self.current_bet + self.min_raise
        max_to = p.bet + p.stack
        if amount > max_to:
            amount = max_to
        if amount < min_to and amount < max_to:
            return await interaction.response.send_message(
                f"Minimum raise is to {money(min_to)} (or all-in with {money(max_to)}).",
                ephemeral=True)
        if not await self.apply_action(idx, "raise", amount):
            return await interaction.response.send_message(
                "That raise isn't valid.", ephemeral=True)
        await interaction.response.defer()
        await self.render()
        if self.turn_event:
            self.turn_event.set()

    async def mod_close(self):
        self.paid = True
        if self.task:
            self.task.cancel()
        await self.pay_all_in_play()
        self.phase = "finished"
        self.cog.tables.pop(self.guild.id, None)
        if self.channel and self.message:
            try:
                e = discord.Embed(title="\U0001f6d1 Poker table closed by a mod",
                                  description="Remaining chips were paid back to everyone's cash.",
                                  color=discord.Color.red())
                await self.message.edit(embed=e, view=None)
            except discord.HTTPException:
                pass


# ---------------- Views ----------------

class LobbyView(discord.ui.View):
    def __init__(self, table: PokerTable):
        super().__init__(timeout=None)
        self.table = table

    @discord.ui.button(label="Sit down", emoji="\U0001f0cf", style=discord.ButtonStyle.success,
                       custom_id="poker:join")
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.join(interaction)

    @discord.ui.button(label="Leave", emoji="\U0001f6aa", style=discord.ButtonStyle.secondary,
                       custom_id="poker:leave")
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.leave(interaction)

    @discord.ui.button(label="Start game", emoji="\U0001f3b2", style=discord.ButtonStyle.primary,
                       custom_id="poker:start")
    async def start_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.start(interaction)

    @discord.ui.button(label="Cancel", emoji="\U0001f6d1", style=discord.ButtonStyle.danger,
                       custom_id="poker:cancel")
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.cancel(interaction)


class RaiseModal(discord.ui.Modal, title="Raise"):
    amount = discord.ui.TextInput(
        label="Raise TO this total",
        placeholder="e.g. 600",
        max_length=12)

    def __init__(self, table: PokerTable):
        super().__init__()
        self.table = table

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.amount.value).strip().replace(",", "").replace("$", "")
        if not raw.isdigit():
            return await interaction.response.send_message("Enter a plain number.", ephemeral=True)
        await self.table.do_raise(interaction, int(raw))


class GameView(discord.ui.View):
    def __init__(self, table: PokerTable):
        super().__init__(timeout=None)
        self.table = table

    @discord.ui.button(label="Fold", emoji="\U0001f480", style=discord.ButtonStyle.danger,
                       custom_id="poker:fold")
    async def fold_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.handle_button(interaction, "fold")

    @discord.ui.button(label="Check / Call", emoji="\u2705", style=discord.ButtonStyle.success,
                       custom_id="poker:call")
    async def call_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.handle_button(interaction, "checkcall")

    @discord.ui.button(label="Raise", emoji="\U0001f195", style=discord.ButtonStyle.primary,
                       custom_id="poker:raise")
    async def raise_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        table = self.table
        idx = table.seat_of(interaction.user.id)
        if idx is None:
            return await interaction.response.send_message(
                "You're not in this game.", ephemeral=True)
        if table._turn_idx != idx:
            return await interaction.response.send_message("It's not your turn.", ephemeral=True)
        p = table.players[idx]
        if p.stack <= 0:
            return await interaction.response.send_message("You're all-in.", ephemeral=True)
        if p.bet + p.stack <= table.current_bet:
            return await interaction.response.send_message(
                "You can't raise \u2014 only call or fold.", ephemeral=True)
        await interaction.response.send_modal(RaiseModal(table))

    @discord.ui.button(label="All-in", emoji="\U0001f525", style=discord.ButtonStyle.secondary,
                       custom_id="poker:allin")
    async def allin_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.table.handle_button(interaction, "allin")


# ---------------- Cog ----------------

class Poker(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.tables: dict[int, PokerTable] = {}

    @property
    def db(self):
        return self.bot.db

    async def dm_cards(self, p: Player, table: PokerTable):
        # best-effort only: a DM problem must never break the game
        try:
            user = self.bot.get_user(p.user_id) or await self.bot.fetch_user(p.user_id)
            where = table.channel.mention if table.channel else "the table"
            e = discord.Embed(title="\U0001f0cf Your hole cards",
                              description=f"**{cards_str(p.hole)}**\n\n"
                                          f"Table: {where}\n"
                                          f"Stack: {money(p.stack)}",
                              color=discord.Color.dark_green())
            if table.board:
                e.add_field(name="Board", value=cards_str(table.board), inline=False)
            await user.send(embed=e)
        except Exception:
            pass  # they can still act using the buttons; cards show at showdown

    async def dm_turn(self, p: Player, table: PokerTable):
        try:
            call = table.current_bet - p.bet
            what = f"Call {money(call)}" if call > 0 else "Check"
            e = discord.Embed(
                title="\u27a1\ufe0f Your turn!",
                description=(f"{table.stage} \u00b7 Board: {cards_str(table.board)}\n"
                             f"Pot: {money(table.pot)}\n\n"
                             f"Use the buttons under the table message in "
                             f"{table.channel.mention}:\n"
                             f"\u2022 {what}\n\u2022 Raise or All-in\n\u2022 Fold\n\n"
                             f"You have {TURN_SECONDS}s or it auto-plays for you."),
                color=discord.Color.blurple())
            user = self.bot.get_user(p.user_id) or await self.bot.fetch_user(p.user_id)
            await user.send(embed=e)
        except Exception:
            pass

    @app_commands.command(name="poker",
                          description="Open a No-Limit Hold'em poker table in this channel.")
    @app_commands.describe(buy_in="Optional custom buy-in (mods only; empty = server setting)")
    async def poker(self, interaction: discord.Interaction,
                    buy_in: app_commands.Range[int, 100, 100_000_000] = None):
        gid = interaction.guild_id
        existing = self.tables.get(gid)
        if existing and existing.phase != "finished":
            return await interaction.response.send_message(
                f"There's already a poker table in <#{existing.channel.id}>.", ephemeral=True)
        amount = await self.db.get_poker_buy_in(gid)
        if buy_in is not None:
            if not is_mod(interaction.user):
                return await interaction.response.send_message(
                    "Only mods can set a custom buy-in \u2014 leave it empty to use "
                    f"{money(amount)}.", ephemeral=True)
            amount = buy_in
        table = PokerTable(self, interaction.guild, interaction.channel,
                           interaction.user.id, amount)
        self.tables[gid] = table
        table.view = LobbyView(table)
        await interaction.response.send_message(embed=table.lobby_embed(), view=table.view)
        table.message = await interaction.original_response()

    @app_commands.command(name="setpoker",
                          description="[Mod] Set the fixed poker buy-in for the server.")
    @app_commands.describe(buy_in="Buy-in amount every player pays to sit down")
    @mod_only()
    async def setpoker(self, interaction: discord.Interaction,
                       buy_in: app_commands.Range[int, 100, 100_000_000]):
        await self.db.set_poker_buy_in(interaction.guild_id, buy_in)
        sb = max(10, buy_in // 100)
        await interaction.response.send_message(
            f"\U0001f0cf Poker buy-in set to **{money(buy_in)}** "
            f"(blinds {money(sb)}/{money(sb * 2)}).", ephemeral=True)

    @app_commands.command(name="pokerclose",
                          description="[Mod] Force-close the poker table and pay back stacks.")
    @mod_only()
    async def pokerclose(self, interaction: discord.Interaction):
        table = self.tables.get(interaction.guild_id)
        if not table or table.phase == "finished":
            return await interaction.response.send_message(
                "There's no active poker table.", ephemeral=True)
        await table.mod_close()
        await interaction.response.send_message(
            "\U0001f6d1 Poker table closed \u2014 remaining chips paid back.", ephemeral=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(Poker(bot))
