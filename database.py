import math

import aiosqlite


class Database:
    def __init__(self, path: str):
        self.path = path

    @staticmethod
    async def _add_missing_columns(db, table: str, columns: dict):
        """Adds any columns an older database is missing. Returns (existing_columns, added_columns)."""
        cursor = await db.execute(f"PRAGMA table_info({table})")
        existing = {row[1] for row in await cursor.fetchall()}
        added = []
        for name, ddl in columns.items():
            if name not in existing:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
                added.append(name)
        return existing, added

    async def setup(self):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS teams (
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    division INTEGER NOT NULL,
                    balance INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, name, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_principals (
                    guild_id INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, team_name)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_members (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS drivers (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    driver_name TEXT,
                    number TEXT,
                    worth INTEGER NOT NULL DEFAULT 0,
                    cash INTEGER NOT NULL DEFAULT 0,
                    comment TEXT,
                    best_wdc_finish INTEGER,
                    PRIMARY KEY (guild_id, user_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS division_lineups (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'driver',
                    PRIMARY KEY (guild_id, user_id, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS driver_division_stats (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    points REAL NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    podiums INTEGER NOT NULL DEFAULT 0,
                    poles INTEGER NOT NULL DEFAULT 0,
                    race_starts INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id, season, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS driver_worth (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    worth INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id, division)
                )
                """
            )
            cursor = await db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contracts'")
            if await cursor.fetchone():
                info_cur = await db.execute("PRAGMA table_info(contracts)")
                existing_cols = {r[1] for r in await info_cur.fetchall()}
                if "weekly_salary" not in existing_cols:
                    await db.execute("ALTER TABLE contracts RENAME TO contracts_legacy")

            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS contracts (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    weekly_salary INTEGER NOT NULL DEFAULT 0,
                    signing_bonus INTEGER NOT NULL DEFAULT 0,
                    win_bonus INTEGER NOT NULL DEFAULT 0,
                    podium_bonus INTEGER NOT NULL DEFAULT 0,
                    pole_bonus INTEGER NOT NULL DEFAULT 0,
                    termination_fee INTEGER NOT NULL DEFAULT 0,
                    duration INTEGER NOT NULL DEFAULT 1,
                    clauses TEXT,
                    signed_at TEXT NOT NULL DEFAULT (datetime('now')),
                    PRIMARY KEY (guild_id, user_id, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    active_season INTEGER NOT NULL DEFAULT 2
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS superlicences (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    division INTEGER,
                    points INTEGER NOT NULL DEFAULT 0,
                    fee INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    exempt INTEGER NOT NULL DEFAULT 0,
                    paid_at TEXT,
                    updated_at TEXT,
                    PRIMARY KEY (guild_id, user_id, season)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS licence_settings (
                    guild_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    base_fee INTEGER NOT NULL,
                    per_point INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS licence_config (
                    guild_id INTEGER PRIMARY KEY,
                    enforce INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS salary_range_config (
                    guild_id INTEGER,
                    division INTEGER,
                    min_pct REAL NOT NULL DEFAULT 0.3,
                    max_pct REAL NOT NULL DEFAULT 0.6,
                    PRIMARY KEY (guild_id, division)
                )
                """
            )
            # Migrate the old one-scale-per-guild table to per-division rows:
            # the previous percentages carry over to Division 1 and Division 2.
            cur = await db.execute("PRAGMA table_info(salary_range_config)")
            cols = [r[1] for r in await cur.fetchall()]
            if cols and "division" not in cols:
                await db.execute(
                    """
                    CREATE TABLE salary_range_config_new (
                        guild_id INTEGER,
                        division INTEGER,
                        min_pct REAL NOT NULL DEFAULT 0.3,
                        max_pct REAL NOT NULL DEFAULT 0.6,
                        PRIMARY KEY (guild_id, division)
                    )
                    """
                )
                for division in (1, 2):
                    await db.execute(
                        """
                        INSERT INTO salary_range_config_new (guild_id, division, min_pct, max_pct)
                        SELECT guild_id, ?, min_pct, max_pct FROM salary_range_config
                        """,
                        (division,),
                    )
                await db.execute("DROP TABLE salary_range_config")
                await db.execute("ALTER TABLE salary_range_config_new RENAME TO salary_range_config")
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS licence_fee_config (
                    guild_id INTEGER PRIMARY KEY,
                    salary_multiplier INTEGER NOT NULL DEFAULT 2,
                    penalty_fine INTEGER NOT NULL DEFAULT 250000
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_cost_settings (
                    guild_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    weekly_running INTEGER NOT NULL DEFAULT 0,
                    weekly_reserve INTEGER NOT NULL DEFAULT 0,
                    luxury_threshold INTEGER NOT NULL DEFAULT 0,
                    luxury_rate REAL NOT NULL DEFAULT 0,
                    repair_minor INTEGER NOT NULL DEFAULT 0,
                    repair_major INTEGER NOT NULL DEFAULT 0,
                    repair_severe INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS grid_history (
                    guild_id INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    role TEXT,
                    PRIMARY KEY (guild_id, season, division, user_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_finance_entries (
                    guild_id INTEGER NOT NULL,
                    division INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    label TEXT NOT NULL,
                    weekly_amount INTEGER NOT NULL DEFAULT 0,
                    per_reserve INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, division, team_name, kind, label)
                )
                """
            )
            # Migrate the old single-value per-team finance into labelled entries, then drop it.
            cursor = await db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'team_finance'"
            )
            if await cursor.fetchone():
                await db.execute(
                    """
                    INSERT OR IGNORE INTO team_finance_entries
                        (guild_id, division, team_name, kind, label, weekly_amount, per_reserve)
                    SELECT guild_id, division, team_name, 'funding', 'Weekly funding', weekly_funding, 0
                    FROM team_finance WHERE weekly_funding > 0
                    """
                )
                await db.execute(
                    """
                    INSERT OR IGNORE INTO team_finance_entries
                        (guild_id, division, team_name, kind, label, weekly_amount, per_reserve)
                    SELECT guild_id, division, team_name, 'cost', 'Running cost', weekly_running, 0
                    FROM team_finance WHERE weekly_running > 0
                    """
                )
                await db.execute(
                    """
                    INSERT OR IGNORE INTO team_finance_entries
                        (guild_id, division, team_name, kind, label, weekly_amount, per_reserve)
                    SELECT guild_id, division, team_name, 'cost', 'Reserve drivers', weekly_reserve, 1
                    FROM team_finance WHERE weekly_reserve > 0
                    """
                )
                await db.execute("DROP TABLE team_finance")
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS economy_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER,
                    type TEXT NOT NULL,
                    description TEXT,
                    amount INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
            """
            )

            # A contract only exists once a real signing was logged — this clears the old
            # auto-filled rows that guessed a salary from driver worth.
            await db.execute(
                """
                DELETE FROM contracts
                WHERE NOT EXISTS (
                    SELECT 1 FROM economy_log e
                    WHERE e.guild_id = contracts.guild_id
                      AND e.user_id = contracts.user_id
                      AND e.type = 'contract'
                      AND e.description LIKE '%(D' || contracts.division || ')%'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS seasons (
                    guild_id INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, season)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS driver_season_stats (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    points REAL NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    podiums INTEGER NOT NULL DEFAULT 0,
                    poles INTEGER NOT NULL DEFAULT 0,
                    race_starts INTEGER NOT NULL DEFAULT 0,
                    penalty_points INTEGER NOT NULL DEFAULT 0,
                    qualifying_bans_active INTEGER NOT NULL DEFAULT 0,
                    qualifying_bans_suspended INTEGER NOT NULL DEFAULT 0,
                    race_bans_active INTEGER NOT NULL DEFAULT 0,
                    race_bans_suspended INTEGER NOT NULL DEFAULT 0,
                    d1_champion INTEGER NOT NULL DEFAULT 0,
                    d2_champion INTEGER NOT NULL DEFAULT 0,
                    d1_champion_team TEXT,
                    d2_champion_team TEXT,
                    PRIMARY KEY (guild_id, user_id, season)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_champions (
                    guild_id INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    division INTEGER NOT NULL,
                    season INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, team_name, division, season)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS team_records (
                    guild_id INTEGER NOT NULL,
                    team_name TEXT NOT NULL,
                    division INTEGER NOT NULL,
                    best_wcc_finish INTEGER,
                    best_wcc_season INTEGER,
                    PRIMARY KEY (guild_id, team_name, division)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS economy_settings (
                    guild_id INTEGER PRIMARY KEY,
                    bets_channel_id INTEGER
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    division INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    channel_id INTEGER,
                    message_id INTEGER,
                    rate_exact REAL NOT NULL DEFAULT 10.0,
                    rate_win REAL NOT NULL DEFAULT 5.0,
                    rate_podium REAL NOT NULL DEFAULT 2.0,
                    rate_top10 REAL NOT NULL DEFAULT 1.5,
                    rate_dnf REAL NOT NULL DEFAULT 4.0,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS event_entries (
                    event_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (event_id, user_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS event_odds (
                    event_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    market TEXT NOT NULL,
                    rate REAL NOT NULL,
                    PRIMARY KEY (event_id, user_id, market)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS event_results (
                    event_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    position INTEGER,
                    dnf INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (event_id, user_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS bets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    event_id INTEGER NOT NULL,
                    bettor_id INTEGER NOT NULL,
                    driver_id INTEGER NOT NULL,
                    market TEXT NOT NULL,
                    position INTEGER,
                    stake INTEGER NOT NULL,
                    rate REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    payout INTEGER NOT NULL DEFAULT 0,
                    channel_id INTEGER,
                    message_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )

            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_settings (
                    guild_id INTEGER PRIMARY KEY,
                    answer_channel_id INTEGER
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_info_channels (
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, channel_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_knowledge (
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    author TEXT,
                    created_at TEXT NOT NULL,
                    content TEXT NOT NULL,
                    PRIMARY KEY (guild_id, message_id)
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS poker_config (
                    guild_id INTEGER PRIMARY KEY,
                    buy_in INTEGER NOT NULL DEFAULT 10000
                )
                """
            )

            # ---- In-place migrations: upgrade older databases without losing any data ----
            await self._add_missing_columns(
                db, "drivers",
                {
                    "worth": "INTEGER NOT NULL DEFAULT 0",
                    "cash": "INTEGER NOT NULL DEFAULT 0",
                    "comment": "TEXT",
                    "best_wdc_finish": "INTEGER",
                    "best_wdc_season": "INTEGER",
                    "best_wdc_division": "INTEGER",
                },
            )
            await self._add_missing_columns(
                db, "division_lineups", {"role": "TEXT NOT NULL DEFAULT 'driver'"}
            )
            await self._add_missing_columns(
                db, "contracts",
                {
                    "signing_bonus": "INTEGER NOT NULL DEFAULT 0",
                    "win_bonus": "INTEGER NOT NULL DEFAULT 0",
                    "podium_bonus": "INTEGER NOT NULL DEFAULT 0",
                    "pole_bonus": "INTEGER NOT NULL DEFAULT 0",
                    "termination_fee": "INTEGER NOT NULL DEFAULT 0",
                    "duration": "INTEGER NOT NULL DEFAULT 1",
                    "clauses": "TEXT",
                },
            )
            await self._add_missing_columns(
                db, "team_records", {"best_wcc_season": "INTEGER"}
            )
            existing, added = await self._add_missing_columns(
                db, "driver_season_stats",
                {
                    "poles": "INTEGER NOT NULL DEFAULT 0",
                    "race_starts": "INTEGER NOT NULL DEFAULT 0",
                    "d1_champion_team": "TEXT",
                    "d2_champion_team": "TEXT",
                    "qualifying_bans_active": "INTEGER NOT NULL DEFAULT 0",
                    "qualifying_bans_suspended": "INTEGER NOT NULL DEFAULT 0",
                    "race_bans_active": "INTEGER NOT NULL DEFAULT 0",
                    "race_bans_suspended": "INTEGER NOT NULL DEFAULT 0",
                },
            )
            # Bans recorded before active/suspended existed are treated as active (runs only once).
            if "qualifying_bans_active" in added and "qualifying_bans" in existing:
                await db.execute(
                    "UPDATE driver_season_stats SET qualifying_bans_active = qualifying_bans, "
                    "race_bans_active = race_bans"
                )

            await db.commit()

    # ---------------- Teams (money economy — per team PER DIVISION) ----------------

    async def ensure_teams_initialized(self, guild_id: int):
        from cogs.divisions import TEAMS, F2_TEAMS
        async with aiosqlite.connect(self.path) as db:
            for team_name in TEAMS:
                for division in (1, 2):
                    await db.execute(
                        "INSERT OR IGNORE INTO teams (guild_id, name, division, balance) VALUES (?, ?, ?, 0)",
                        (guild_id, team_name, division),
                    )
            for team_name in F2_TEAMS:
                await db.execute(
                    "INSERT OR IGNORE INTO teams (guild_id, name, division, balance) VALUES (?, ?, 3, 0)",
                    (guild_id, team_name),
                )
            await db.commit()

    async def get_team(self, guild_id: int, name: str, division: int):
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM teams WHERE guild_id = ? AND LOWER(name) = LOWER(?) AND division = ?",
                (guild_id, name, division),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def list_teams(self, guild_id: int, division: int):
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM teams WHERE guild_id = ? AND division = ? ORDER BY name COLLATE NOCASE",
                (guild_id, division),
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_all_team_names(self, guild_id: int):
        """Distinct team names across all divisions, for self-service /chooseteam (unrelated to balances)."""
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT DISTINCT name FROM teams WHERE guild_id = ? ORDER BY name COLLATE NOCASE",
                (guild_id,),
            )
            rows = await cursor.fetchall()
            return [r[0] for r in rows]

    async def get_team_balances_all_divisions(self, guild_id: int, name: str):
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT division, balance FROM teams WHERE guild_id = ? AND LOWER(name) = LOWER(?) ORDER BY division",
                (guild_id, name),
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def change_team_balance(self, guild_id: int, name: str, division: int, delta: int):
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE teams SET balance = balance + ? WHERE guild_id = ? AND LOWER(name) = LOWER(?) AND division = ?",
                (delta, guild_id, name, division),
            )
            await db.commit()
        updated = await self.get_team(guild_id, name, division)
        return updated["balance"] if updated else None

    async def set_team_balance(self, guild_id: int, name: str, division: int, amount: int) -> bool:
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE teams SET balance = ? WHERE guild_id = ? AND LOWER(name) = LOWER(?) AND division = ?",
                (amount, guild_id, name, division),
            )
            await db.commit()
        return True

    async def get_team_leaderboard(self, guild_id: int, division: int, limit: int = 10):
        await self.ensure_teams_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT name, balance FROM teams WHERE guild_id = ? AND division = ? ORDER BY balance DESC LIMIT ?",
                (guild_id, division, limit),
            )
            return await cursor.fetchall()

    # ---------------- Team Principals (one per team name, independent of division) ----------------

    async def get_tp_team(self, guild_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT team_name FROM team_principals WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_team_tp(self, guild_id: int, team_name: str):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT user_id FROM team_principals WHERE guild_id = ? AND LOWER(team_name) = LOWER(?)",
                (guild_id, team_name),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def assign_tp(self, guild_id: int, team_name: str, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO team_principals (guild_id, team_name, user_id)
                VALUES (?, ?, ?)
                ON CONFLICT(guild_id, team_name) DO UPDATE SET user_id = excluded.user_id
                """,
                (guild_id, team_name, user_id),
            )
            await db.commit()

    async def remove_tp_by_user(self, guild_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM team_principals WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            await db.commit()

    # ---------------- Team membership (money economy) ----------------

    async def get_member_team(self, guild_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT team_name FROM team_members WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def assign_member_team(self, guild_id: int, user_id: int, team_name: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO team_members (guild_id, user_id, team_name)
                VALUES (?, ?, ?)
                ON CONFLICT(guild_id, user_id)
                DO UPDATE SET team_name = excluded.team_name
                """,
                (guild_id, user_id, team_name),
            )
            await db.commit()

    async def remove_member_team(self, guild_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM team_members WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            await db.commit()

    # ---------------- Driver profiles ----------------

    async def get_driver(self, guild_id: int, user_id: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM drivers WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def find_driver_by_name(self, guild_id: int, name: str):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM drivers WHERE guild_id = ? AND LOWER(driver_name) = LOWER(?)",
                (guild_id, name),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def delete_driver(self, guild_id: int, user_id: int):
        """Permanently removes a driver's profile, season stats, and lineup assignments."""
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM drivers WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
            await db.execute(
                "DELETE FROM driver_season_stats WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            await db.execute(
                "DELETE FROM division_lineups WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            await db.commit()

    async def upsert_driver(self, guild_id: int, user_id: int, **fields):
        existing = await self.get_driver(guild_id, user_id) or {}
        driver_name = fields.get("driver_name", existing.get("driver_name"))
        number = fields.get("number", existing.get("number"))
        worth = fields.get("worth", existing.get("worth", 0))
        cash = fields.get("cash", existing.get("cash", 0))
        comment = fields.get("comment", existing.get("comment"))
        best_wdc_finish = fields.get("best_wdc_finish", existing.get("best_wdc_finish"))
        best_wdc_season = fields.get("best_wdc_season", existing.get("best_wdc_season"))
        best_wdc_division = fields.get("best_wdc_division", existing.get("best_wdc_division"))

        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO drivers (guild_id, user_id, driver_name, number, worth, cash, comment,
                                     best_wdc_finish, best_wdc_season, best_wdc_division)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id)
                DO UPDATE SET
                    driver_name = excluded.driver_name,
                    number = excluded.number,
                    worth = excluded.worth,
                    cash = excluded.cash,
                    comment = excluded.comment,
                    best_wdc_finish = excluded.best_wdc_finish,
                    best_wdc_season = excluded.best_wdc_season,
                    best_wdc_division = excluded.best_wdc_division
                """,
                (guild_id, user_id, driver_name, number, worth, cash, comment,
                 best_wdc_finish, best_wdc_season, best_wdc_division),
            )
            await db.commit()

    async def change_driver_worth(self, guild_id: int, user_id: int, delta: int) -> int:
        existing = await self.get_driver(guild_id, user_id)
        current = existing["worth"] if existing else 0
        new_value = current + delta
        await self.upsert_driver(guild_id, user_id, worth=new_value)
        return new_value

    async def set_driver_worth(self, guild_id: int, user_id: int, amount: int) -> int:
        await self.upsert_driver(guild_id, user_id, worth=amount)
        return amount

    async def get_driver_worth(self, guild_id: int, user_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT worth FROM driver_worth WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_driver_worths(self, guild_id: int, user_id: int) -> list:
        """All division worths for a driver: [(division, worth), ...]."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT division, worth FROM driver_worth WHERE guild_id = ? AND user_id = ? "
                "ORDER BY division",
                (guild_id, user_id),
            )
            return [(r[0], r[1]) for r in await cursor.fetchall()]

    async def league_snapshot(self, guild_id: int, season: int) -> dict:
        """Compact live league data for the AI assistant: the grid with season
        stats, team balances, driver worths and contracts — the same data the
        commands show. Returns dict with 'grid', 'teams', 'worths', 'contracts'."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            grid = await db.execute(
                """
                SELECT dl.division, dl.user_id, dl.team_name, dl.role,
                       COALESCE(s.points, ss.points, 0) AS points,
                       COALESCE(s.wins, ss.wins, 0) AS wins,
                       COALESCE(s.podiums, ss.podiums, 0) AS podiums,
                       COALESCE(s.race_starts, ss.race_starts, 0) AS race_starts,
                       d.driver_name
                FROM division_lineups dl
                LEFT JOIN drivers d ON d.guild_id = dl.guild_id AND d.user_id = dl.user_id
                LEFT JOIN driver_division_stats s
                       ON s.guild_id = dl.guild_id AND s.user_id = dl.user_id
                      AND s.season = ? AND s.division = dl.division
                LEFT JOIN driver_season_stats ss
                       ON ss.guild_id = dl.guild_id AND ss.user_id = dl.user_id
                      AND ss.season = ?
                WHERE dl.guild_id = ?
                ORDER BY dl.division, points DESC, d.driver_name
                """,
                (season, season, guild_id),
            )
            teams = await db.execute(
                "SELECT division, name, balance FROM teams WHERE guild_id = ? "
                "ORDER BY division, balance DESC",
                (guild_id,),
            )
            worths = await db.execute(
                """
                SELECT w.division, w.worth, d.driver_name
                FROM driver_worth w
                LEFT JOIN drivers d ON d.guild_id = w.guild_id AND d.user_id = w.user_id
                WHERE w.guild_id = ?
                ORDER BY w.division, w.worth DESC
                """,
                (guild_id,),
            )
            contracts = await db.execute(
                """
                SELECT c.division, c.weekly_salary, c.duration, d.driver_name
                FROM contracts c
                LEFT JOIN drivers d ON d.guild_id = c.guild_id AND d.user_id = c.user_id
                WHERE c.guild_id = ?
                ORDER BY c.division, c.weekly_salary DESC
                """,
                (guild_id,),
            )
            return {
                "grid": [dict(r) for r in await grid.fetchall()],
                "teams": [dict(r) for r in await teams.fetchall()],
                "worths": [dict(r) for r in await worths.fetchall()],
                "contracts": [dict(r) for r in await contracts.fetchall()],
            }

    async def set_division_worth(self, guild_id: int, user_id: int, division: int, amount: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO driver_worth (guild_id, user_id, division, worth) VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id, division) DO UPDATE SET worth = excluded.worth
                """,
                (guild_id, user_id, division, amount),
            )
            await db.commit()
        return amount

    async def change_division_worth(self, guild_id: int, user_id: int, division: int, delta: int) -> int:
        current = await self.get_driver_worth(guild_id, user_id, division) or 0
        return await self.set_division_worth(guild_id, user_id, division, current + delta)

    async def get_salary_range_config(self, guild_id: int, division: int = 1) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT min_pct, max_pct FROM salary_range_config WHERE guild_id = ? AND division = ?",
                (guild_id, division),
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            await db.execute(
                "INSERT OR IGNORE INTO salary_range_config (guild_id, division, min_pct, max_pct) "
                "VALUES (?, ?, 0.3, 0.6)",
                (guild_id, division),
            )
            await db.commit()
        return {"min_pct": 0.3, "max_pct": 0.6}

    async def set_salary_range_config(self, guild_id: int, min_pct: float, max_pct: float, division: int = 1) -> dict:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO salary_range_config (guild_id, division, min_pct, max_pct) VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id, division) DO UPDATE SET
                    min_pct = excluded.min_pct, max_pct = excluded.max_pct
                """,
                (guild_id, division, min_pct, max_pct),
            )
            await db.commit()
        return {"min_pct": min_pct, "max_pct": max_pct}

    # Sliding salary scale: the % of worth a driver earns decreases smoothly as
    # their value grows (log-interpolated between the two anchors, no jumps).
    # max_pct applies to the cheapest drivers, min_pct to the most valuable ones.
    SALARY_SLIDE_LOW = 1_000_000    # worth at which max_pct applies
    SALARY_SLIDE_HIGH = 100_000_000  # worth at which min_pct applies
    SALARY_BAND = 0.15  # suggested salary shown as +/- this share

    async def salary_range(self, guild_id: int, worth: int, division: int = 1) -> tuple:
        """Suggested weekly salary from driver value on a sliding scale:
        worth * pct(worth), pct sliding from max_pct (cheap) to min_pct (top).
        Each division has its own scale. Returns (lo, hi) = suggested +/- 15%,
        rounded to $1K."""
        if not worth or worth <= 0:
            return (0, 0)
        cfg = await self.get_salary_range_config(guild_id, division)
        top_pct = min(cfg["min_pct"], cfg["max_pct"])
        cheap_pct = max(cfg["min_pct"], cfg["max_pct"])
        low, high = math.log10(self.SALARY_SLIDE_LOW), math.log10(self.SALARY_SLIDE_HIGH)
        t = (math.log10(worth) - low) / (high - low)
        t = min(1.0, max(0.0, t))
        pct = cheap_pct + (top_pct - cheap_pct) * t
        mid = worth * pct / 100
        lo = max(1000, int(round(mid * (1 - self.SALARY_BAND) / 1000.0)) * 1000)
        hi = max(lo, int(round(mid * (1 + self.SALARY_BAND) / 1000.0)) * 1000)
        return (lo, hi)

    async def get_contract(self, guild_id: int, user_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM contracts WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_weekly_salary(self, guild_id: int, user_id: int, division: int) -> int:
        contract = await self.get_contract(guild_id, user_id, division)
        return (contract["weekly_salary"] or 0) if contract else 0

    async def upsert_contract(
        self, guild_id: int, user_id: int, division: int, weekly_salary: int,
        signing_bonus: int = None, win_bonus: int = None, podium_bonus: int = None,
        pole_bonus: int = None, termination_fee: int = None, duration: int = None,
        clauses: str = None,
    ):
        """Writes the contract. Arguments left as None keep their current stored value
        (or their default for a brand new contract), so /transfer never wipes the terms."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM contracts WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            row = await cursor.fetchone()
            current = dict(row) if row else {}
            values = {
                "signing_bonus": current.get("signing_bonus") or 0,
                "win_bonus": current.get("win_bonus") or 0,
                "podium_bonus": current.get("podium_bonus") or 0,
                "pole_bonus": current.get("pole_bonus") or 0,
                "termination_fee": current.get("termination_fee") or 0,
                "duration": current.get("duration") or 1,
                "clauses": current.get("clauses"),
            }
            for key, val in (
                ("signing_bonus", signing_bonus), ("win_bonus", win_bonus),
                ("podium_bonus", podium_bonus), ("pole_bonus", pole_bonus),
                ("termination_fee", termination_fee), ("duration", duration),
                ("clauses", clauses),
            ):
                if val is not None:
                    values[key] = val
            await db.execute(
                """
                INSERT INTO contracts (
                    guild_id, user_id, division, weekly_salary, signing_bonus,
                    win_bonus, podium_bonus, pole_bonus, termination_fee, duration, clauses
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id, division) DO UPDATE SET
                    weekly_salary = excluded.weekly_salary, signed_at = datetime('now'),
                    signing_bonus = excluded.signing_bonus, win_bonus = excluded.win_bonus,
                    podium_bonus = excluded.podium_bonus, pole_bonus = excluded.pole_bonus,
                    termination_fee = excluded.termination_fee, duration = excluded.duration,
                    clauses = excluded.clauses
                """,
                (
                    guild_id, user_id, division, weekly_salary, values["signing_bonus"],
                    values["win_bonus"], values["podium_bonus"], values["pole_bonus"],
                    values["termination_fee"], values["duration"], values["clauses"],
                ),
            )
            await db.commit()

    async def settle_event_bonuses(self, guild_id: int, event_id: int) -> list:
        """Pays contract win/podium bonuses for a settled event: team balance -> driver cash.
        Returns [(team, driver_name, user_id, bonus_type, amount, new_team_balance, new_driver_cash)]."""
        ev = await self.get_event(guild_id, event_id)
        if not ev or not ev.get("division"):
            return []
        division = ev["division"]
        results = await self.get_event_results(event_id)
        payouts = []
        for user_id, r in results.items():
            if r.get("dnf"):
                continue
            pos = r.get("position")
            if pos == 1:
                bonus_type, column = "win", "win_bonus"
            elif pos in (2, 3):
                bonus_type, column = "podium", "podium_bonus"
            else:
                continue
            contract = await self.get_contract(guild_id, user_id, division)
            if not contract:
                continue
            amount = contract.get(column) or 0
            if amount <= 0:
                continue
            assignment = await self.get_division_assignment(guild_id, user_id, division)
            if not assignment:
                continue
            driver = await self.get_driver(guild_id, user_id) or {}
            name = driver.get("driver_name") or user_id
            team_balance = await self.change_team_balance(guild_id, assignment["team_name"], division, -amount)
            driver_cash = await self.change_driver_cash(guild_id, user_id, amount)
            await self.log_economy(
                guild_id, user_id, "contract",
                f"{bonus_type.capitalize()} bonus {amount} paid by {assignment['team_name']} "
                f"(D{division}, event {event_id})",
                amount,
            )
            payouts.append(
                (assignment["team_name"], name, user_id, bonus_type, amount, team_balance, driver_cash)
            )
        return payouts

    async def count_contracts(self, guild_id: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("SELECT COUNT(*) FROM contracts WHERE guild_id = ?", (guild_id,))
            return (await cursor.fetchone())[0]

    async def delete_contract(self, guild_id: int, user_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM contracts WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            await db.commit()

    async def list_division_contracts(self, guild_id: int, division: int) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT c.user_id, c.division, c.weekly_salary, c.duration, l.team_name, l.role, d.driver_name
                FROM contracts c
                JOIN division_lineups l ON l.guild_id = c.guild_id AND l.user_id = c.user_id AND l.division = c.division
                LEFT JOIN drivers d ON d.guild_id = c.guild_id AND d.user_id = c.user_id
                WHERE c.guild_id = ? AND c.division = ?
                ORDER BY c.weekly_salary DESC
                """,
                (guild_id, division),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def get_licence_fee_config(self, guild_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT salary_multiplier, penalty_fine FROM licence_fee_config WHERE guild_id = ?", (guild_id,)
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            await db.execute(
                "INSERT OR IGNORE INTO licence_fee_config (guild_id, salary_multiplier, penalty_fine) VALUES (?, 2, 250000)",
                (guild_id,),
            )
            await db.commit()
        return {"salary_multiplier": 2, "penalty_fine": 250000}

    async def set_licence_fee_config(self, guild_id: int, salary_multiplier: int = None, penalty_fine: int = None) -> dict:
        current = await self.get_licence_fee_config(guild_id)
        if salary_multiplier is not None:
            current["salary_multiplier"] = salary_multiplier
        if penalty_fine is not None:
            current["penalty_fine"] = penalty_fine
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO licence_fee_config (guild_id, salary_multiplier, penalty_fine) VALUES (?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    salary_multiplier = excluded.salary_multiplier, penalty_fine = excluded.penalty_fine
                """,
                (guild_id, current["salary_multiplier"], current["penalty_fine"]),
            )
            await db.commit()
        return current

    async def pay_weekly_salaries(self, guild_id: int, division: int) -> list:
        """Pay one week of salaries: team balance -> driver cash. Allows negative team balance.
        Returns [(team, driver_name, user_id, salary, new_team_balance, new_driver_cash)]."""
        contracts = await self.list_division_contracts(guild_id, division)
        results = []
        for c in contracts:
            salary = c["weekly_salary"] or 0
            team_balance = await self.change_team_balance(guild_id, c["team_name"], division, -salary)
            driver_cash = await self.change_driver_cash(guild_id, c["user_id"], salary)
            results.append(
                (c["team_name"], c["driver_name"] or c["user_id"], c["user_id"], salary, team_balance, driver_cash)
            )
        return results

    async def set_driver_best_wdc_finish(self, guild_id: int, user_id: int, position: int):
        await self.upsert_driver(guild_id, user_id, best_wdc_finish=position)

    async def record_driver_wdc_finish(
        self, guild_id: int, user_id: int, season: int, division: int, position: int
    ) -> tuple:
        """Records a season+division championship finish. The all-time best (lowest position)
        is what the profile shows, along with the season and division it happened in.
        Re-entering the current best's season+division overwrites it (so mistakes can be corrected).
        Returns (current_best_position, best_season, best_division, is_new_best)."""
        driver = await self.get_driver(guild_id, user_id) or {}
        current = driver.get("best_wdc_finish")
        same_race = driver.get("best_wdc_season") == season and driver.get("best_wdc_division") == division
        is_new_best = current is None or position < current or same_race
        if is_new_best:
            await self.upsert_driver(
                guild_id, user_id,
                best_wdc_finish=position, best_wdc_season=season, best_wdc_division=division,
            )
            return position, season, division, True
        return current, driver.get("best_wdc_season"), driver.get("best_wdc_division"), False

    # ---------------- Division lineups ----------------

    async def assign_division_team(
        self, guild_id: int, user_id: int, division: int, team_name: str, role: str = "driver"
    ):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO division_lineups (guild_id, user_id, division, team_name, role)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id, division)
                DO UPDATE SET team_name = excluded.team_name, role = excluded.role
                """,
                (guild_id, user_id, division, team_name, role),
            )
            await db.commit()

    async def clear_division_lineups(self, guild_id: int, division: int) -> int:
        """Remove every assignment in one division (contracts untouched)."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "DELETE FROM division_lineups WHERE guild_id = ? AND division = ?",
                (guild_id, division),
            )
            await db.commit()
            return cursor.rowcount

    async def delete_division_assignment(self, guild_id: int, user_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM division_lineups WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            await db.commit()

    async def clear_grid(self, guild_id: int, season: int = None) -> int:
        """Season reset: saves the current grid into grid_history (tagged with the
        season, so past grids are never lost), then removes every team assignment
        and every contract. Returns the number of assignments cleared."""
        async with aiosqlite.connect(self.path) as db:
            if season is not None:
                await db.execute(
                    """
                    INSERT OR REPLACE INTO grid_history
                        (guild_id, season, division, user_id, team_name, role)
                    SELECT guild_id, ?, division, user_id, team_name, role
                    FROM division_lineups WHERE guild_id = ?
                    """,
                    (season, guild_id),
                )
            await db.execute("DELETE FROM contracts WHERE guild_id = ?", (guild_id,))
            cursor = await db.execute("DELETE FROM division_lineups WHERE guild_id = ?", (guild_id,))
            await db.commit()
            return cursor.rowcount

    async def get_grid_history(self, guild_id: int, season: int) -> list:
        """A past season's grid: every driver that was signed that season."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT h.division, h.user_id, h.team_name, h.role, d.driver_name, d.number
                FROM grid_history h
                LEFT JOIN drivers d ON d.guild_id = h.guild_id AND d.user_id = h.user_id
                WHERE h.guild_id = ? AND h.season = ?
                ORDER BY h.division, h.team_name COLLATE NOCASE, h.role
                """,
                (guild_id, season),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def get_team_grid_history(self, guild_id: int, season: int, division: int, team_name: str) -> list:
        """A past season's roster for one team (same columns as get_team_roster)."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT h.user_id, h.role, d.driver_name, d.number
                FROM grid_history h
                LEFT JOIN drivers d ON d.guild_id = h.guild_id AND d.user_id = h.user_id
                WHERE h.guild_id = ? AND h.season = ? AND h.division = ?
                  AND LOWER(h.team_name) = LOWER(?)
                ORDER BY h.role, d.driver_name
                """,
                (guild_id, season, division, team_name),
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    # Season 1 grid, hardcoded so the bot restores it by itself on boot.
    # Names are matched against the drivers table (case-insensitive).
    SEASON1_GRID = {
        1: {
            "McLaren": ["George", "Calisto"],
            "Ferrari": ["Watant", "Robert"],
            "Red Bull": ["Tinginukas", "Luke"],
            "Mercedes": ["Dodo", "ChatGPT"],
            "Alpine": ["Vlaash", "Zsolt"],
            "Racing Bulls": ["Leo", "Harry"],
            "Haas": ["LD", "Ceeley"],
            "Aston Martin": ["Sealable", "Pep"],
            "Williams": ["Lucas", "Opresor"],
            "Kick Sauber": ["Papidellas", "Thomas"],
        },
        2: {
            "McLaren": ["Noah"],
            "Ferrari": ["Jackson", "Sam"],
            "Red Bull": ["Earthsole", "Aiden"],
            "Mercedes": ["Mr. Cat", "Syban"],
            "Alpine": ["Charel", "Smith"],
            "Racing Bulls": ["Charles"],
            "Haas": ["Lanev", "Max"],
            "Aston Martin": ["Greenie", "Faklack"],
            "Williams": ["Jan", "Wilvu"],
            "Kick Sauber": ["Dominik", "Senna"],
        },
    }

    async def seed_grid_history(self, guild_id: int, season: int = 1) -> tuple:
        """Write the hardcoded season grid into grid_history by matching driver
        names against the drivers table. Idempotent \u2014 safe to run every boot.
        Returns (matched_count, missing_name_descriptions)."""
        matched, missing = 0, []
        grids = {1: self.SEASON1_GRID}
        async with aiosqlite.connect(self.path) as db:
            for season_no, grid in grids.items():
                if season and season != season_no:
                    continue
                for division, teams in grid.items():
                    for team, names in teams.items():
                        for name in names:
                            cur = await db.execute(
                                "SELECT user_id FROM drivers WHERE guild_id = ? "
                                "AND LOWER(TRIM(driver_name)) = LOWER(?)",
                                (guild_id, name),
                            )
                            row = await cur.fetchone()
                            if not row:
                                # unique-prefix fallback (e.g. 'Papidellas' vs 'Papidellas#123')
                                cur = await db.execute(
                                    "SELECT user_id FROM drivers WHERE guild_id = ? "
                                    "AND (LOWER(TRIM(driver_name)) LIKE LOWER(?) || '%' "
                                    "OR LOWER(?) LIKE LOWER(TRIM(driver_name)) || '%')",
                                    (guild_id, name, name),
                                )
                                rows = await cur.fetchall()
                                if len(rows) == 1:
                                    row = rows[0]
                            if not row:
                                missing.append(f"{name} ({team} D{division})")
                                continue
                            await db.execute(
                                """
                                INSERT OR REPLACE INTO grid_history
                                    (guild_id, season, division, user_id, team_name, role)
                                VALUES (?, ?, ?, ?, ?, 'driver')
                                """,
                                (guild_id, season_no, division, row[0], team),
                            )
                            matched += 1
            await db.commit()
        return matched, missing

    async def save_grid_entry(
        self, guild_id: int, season: int, division: int, user_id: int,
        team_name: str, role: str = "driver",
    ):
        """Store one driver's team for a past season (grid history)."""
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO grid_history
                    (guild_id, season, division, user_id, team_name, role)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (guild_id, season, division, user_id, team_name, role),
            )
            await db.commit()

    async def get_driver_grid_history(self, guild_id: int, user_id: int, season: int = None) -> list:
        """A driver's saved season grids: [{season, division, team_name, role}]."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if season is None:
                cursor = await db.execute(
                    "SELECT season, division, team_name, role FROM grid_history "
                    "WHERE guild_id = ? AND user_id = ? ORDER BY season, division",
                    (guild_id, user_id),
                )
            else:
                cursor = await db.execute(
                    "SELECT season, division, team_name, role FROM grid_history "
                    "WHERE guild_id = ? AND user_id = ? AND season = ? ORDER BY division",
                    (guild_id, user_id, season),
                )
            return [dict(r) for r in await cursor.fetchall()]

    async def list_grid_seasons(self, guild_id: int) -> list:
        """Seasons that have a saved grid, with driver counts: [(season, drivers, teams)]."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """
                SELECT season, COUNT(*), COUNT(DISTINCT division || '|' || LOWER(team_name))
                FROM grid_history WHERE guild_id = ? GROUP BY season ORDER BY season
                """,
                (guild_id,),
            )
            return [(r[0], r[1], r[2]) for r in await cursor.fetchall()]

    async def restore_season_grid(self, guild_id: int, season: int) -> list:
        """Rebuild a season's grid from the 'Signed for ... (Dn)' economy log entries
        (latest entry per driver+division wins; a later termination entry marks the
        driver a free agent). Puts drivers back into their teams and divisions LIVE
        (division_lineups only — no contracts) and archives them into grid_history
        under the given season.
        Drivers with an existing live assignment are left untouched.
        Returns dicts: user_id, driver_name, division, team_name, role, restored(bool)."""
        import re
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT user_id, description FROM economy_log "
                "WHERE guild_id = ? AND type = 'contract' ORDER BY id",
                (guild_id,),
            )
            latest = {}  # (user_id, division) -> (signed: bool, description)
            for row in await cursor.fetchall():
                desc = row["description"] or ""
                m = re.match(r"Signed for (.+?) \(D(\d+)\)", desc)
                if m:
                    latest[(row["user_id"], int(m.group(2)))] = (True, desc)
                    continue
                m = re.match(r"Contract terminated with (.+?) \(D(\d+)\)", desc)
                if m:
                    latest[(row["user_id"], int(m.group(2)))] = (False, desc)

            results = []
            for (user_id, division), (signed, desc) in sorted(latest.items(), key=lambda kv: (kv[0][1], kv[0][0])):
                if not signed:
                    continue
                m = re.match(r"Signed for (.+?) \(D(\d+)\)", desc)
                team = m.group(1).strip()

                live_cur = await db.execute(
                    "SELECT role FROM division_lineups WHERE guild_id = ? AND user_id = ? AND division = ?",
                    (guild_id, user_id, division),
                )
                live = await live_cur.fetchone()
                restored = live is None
                role = (live["role"] if live else None) or "driver"
                if restored:
                    await db.execute(
                        """
                        INSERT INTO division_lineups (guild_id, user_id, division, team_name, role)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(guild_id, user_id, division) DO UPDATE SET
                            team_name = excluded.team_name, role = excluded.role
                        """,
                        (guild_id, user_id, division, team, role),
                    )
                await db.execute(
                    """
                    INSERT OR REPLACE INTO grid_history
                        (guild_id, season, division, user_id, team_name, role)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (guild_id, season, division, user_id, team, role),
                )
                name_cur = await db.execute(
                    "SELECT driver_name FROM drivers WHERE guild_id = ? AND user_id = ?",
                    (guild_id, user_id),
                )
                name_row = await name_cur.fetchone()
                results.append({
                    "user_id": user_id, "driver_name": name_row[0] if name_row else str(user_id),
                    "division": division, "team_name": team, "role": role,
                    "restored": restored,
                })
            await db.commit()
            return results

    async def get_division_team(self, guild_id: int, user_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT team_name FROM division_lineups WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_division_assignment(self, guild_id: int, user_id: int, division: int):
        """Returns {'team_name', 'role'} or None."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT team_name, role FROM division_lineups WHERE guild_id = ? AND user_id = ? AND division = ?",
                (guild_id, user_id, division),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_division_lineup(self, guild_id: int, division: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT dl.user_id, dl.team_name, dl.role, d.driver_name, d.number
                FROM division_lineups dl
                LEFT JOIN drivers d ON d.guild_id = dl.guild_id AND d.user_id = dl.user_id
                WHERE dl.guild_id = ? AND dl.division = ?
                """,
                (guild_id, division),
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_team_roster(self, guild_id: int, division: int, team_name: str):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT dl.user_id, dl.role, d.driver_name, d.number
                FROM division_lineups dl
                LEFT JOIN drivers d ON d.guild_id = dl.guild_id AND d.user_id = dl.user_id
                WHERE dl.guild_id = ? AND dl.division = ? AND LOWER(dl.team_name) = LOWER(?)
                """,
                (guild_id, division, team_name),
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    # ---------------- Seasons ----------------

    async def ensure_guild_initialized(self, guild_id: int) -> int:
        """Makes sure a guild has settings + season registry, defaulting to Season 2. Returns active season."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT active_season FROM guild_settings WHERE guild_id = ?", (guild_id,)
            )
            row = await cursor.fetchone()
            if row:
                return row[0]
            await db.execute(
                "INSERT INTO guild_settings (guild_id, active_season) VALUES (?, 2)", (guild_id,)
            )
            await db.execute("INSERT OR IGNORE INTO seasons (guild_id, season) VALUES (?, 1)", (guild_id,))
            await db.execute("INSERT OR IGNORE INTO seasons (guild_id, season) VALUES (?, 2)", (guild_id,))
            await db.commit()
            return 2

    async def get_active_season(self, guild_id: int) -> int:
        return await self.ensure_guild_initialized(guild_id)

    async def set_active_season(self, guild_id: int, season: int):
        await self.ensure_guild_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE guild_settings SET active_season = ? WHERE guild_id = ?", (season, guild_id)
            )
            await db.execute(
                "INSERT OR IGNORE INTO seasons (guild_id, season) VALUES (?, ?)", (guild_id, season)
            )
            await db.commit()

    async def get_season_bounds(self, guild_id: int):
        await self.ensure_guild_initialized(guild_id)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT MIN(season), MAX(season) FROM seasons WHERE guild_id = ?", (guild_id,)
            )
            row = await cursor.fetchone()
            return row[0], row[1]

    # ---------------- Driver season stats ----------------

    _STAT_DEFAULTS = {
        "points": 0,
        "wins": 0,
        "podiums": 0,
        "poles": 0,
        "race_starts": 0,
        "penalty_points": 0,
        "qualifying_bans_active": 0,
        "qualifying_bans_suspended": 0,
        "race_bans_active": 0,
        "race_bans_suspended": 0,
        "d1_champion": 0,
        "d2_champion": 0,
        "d1_champion_team": None,
        "d2_champion_team": None,
    }

    async def get_driver_season_stats(self, guild_id: int, user_id: int, season: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM driver_season_stats WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, season),
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            return dict(self._STAT_DEFAULTS)

    async def get_driver_division_stats(self, guild_id: int, user_id: int, season: int, division: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM driver_division_stats WHERE guild_id = ? AND user_id = ? AND season = ? AND division = ?",
                (guild_id, user_id, season, division),
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            return {"points": 0, "wins": 0, "podiums": 0, "poles": 0, "race_starts": 0}

    async def _upsert_driver_stats(self, guild_id: int, user_id: int, season: int, **fields):
        existing = await self.get_driver_season_stats(guild_id, user_id, season)
        merged = {**existing, **fields}
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO driver_season_stats
                    (guild_id, user_id, season, points, wins, podiums, poles, race_starts,
                     penalty_points, qualifying_bans_active, qualifying_bans_suspended,
                     race_bans_active, race_bans_suspended, d1_champion, d2_champion,
                     d1_champion_team, d2_champion_team)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id, season) DO UPDATE SET
                    points = excluded.points,
                    wins = excluded.wins,
                    podiums = excluded.podiums,
                    poles = excluded.poles,
                    race_starts = excluded.race_starts,
                    penalty_points = excluded.penalty_points,
                    qualifying_bans_active = excluded.qualifying_bans_active,
                    qualifying_bans_suspended = excluded.qualifying_bans_suspended,
                    race_bans_active = excluded.race_bans_active,
                    race_bans_suspended = excluded.race_bans_suspended,
                    d1_champion = excluded.d1_champion,
                    d2_champion = excluded.d2_champion,
                    d1_champion_team = excluded.d1_champion_team,
                    d2_champion_team = excluded.d2_champion_team
                """,
                (
                    guild_id, user_id, season,
                    merged["points"], merged["wins"], merged["podiums"], merged["poles"], merged["race_starts"],
                    merged["penalty_points"], merged["qualifying_bans_active"],
                    merged["qualifying_bans_suspended"], merged["race_bans_active"],
                    merged["race_bans_suspended"],
                    merged["d1_champion"], merged["d2_champion"],
                    merged["d1_champion_team"], merged["d2_champion_team"],
                ),
            )
            await db.commit()

    async def bump_driver_stat(self, guild_id: int, user_id: int, season: int, field: str, delta):
        """Generic +/- counter for a season stat field, floored at 0 (supports decimals for points)."""
        stats = await self.get_driver_season_stats(guild_id, user_id, season)
        new_val = max(0, round(stats[field] + delta, 2))
        await self._upsert_driver_stats(guild_id, user_id, season, **{field: new_val})
        return new_val

    async def bump_driver_ban(
        self, guild_id: int, user_id: int, season: int, ban_type: str, status: str, delta: int
    ) -> int:
        """ban_type: 'qualifying' | 'race'; status: 'active' | 'suspended'."""
        field = f"{ban_type}_bans_{status}"
        return await self.bump_driver_stat(guild_id, user_id, season, field, delta)

    async def set_driver_champion(
        self, guild_id: int, user_id: int, season: int, division: int, team_name: str = None
    ):
        flag_field = "d1_champion" if division == 1 else "d2_champion"
        team_field = "d1_champion_team" if division == 1 else "d2_champion_team"
        fields = {flag_field: 1}
        if team_name:
            fields[team_field] = team_name
        await self._upsert_driver_stats(guild_id, user_id, season, **fields)

    async def get_driver_career_totals(self, guild_id: int, user_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """
                SELECT COALESCE(SUM(points),0), COALESCE(SUM(wins),0), COALESCE(SUM(podiums),0),
                       COALESCE(SUM(poles),0), COALESCE(SUM(race_starts),0),
                       COALESCE(SUM(d1_champion),0), COALESCE(SUM(d2_champion),0)
                FROM driver_season_stats WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return {
                "points": row[0],
                "wins": row[1],
                "podiums": row[2],
                "poles": row[3],
                "race_starts": row[4],
                "championships": row[5] + row[6],
            }

    # ---------------- Team championships & records ----------------

    async def add_team_championship(self, guild_id: int, team_name: str, division: int, season: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO team_champions (guild_id, team_name, division, season) VALUES (?, ?, ?, ?)",
                (guild_id, team_name, division, season),
            )
            await db.commit()

    async def get_team_championship_count(self, guild_id: int, team_name: str, division: int = None) -> int:
        async with aiosqlite.connect(self.path) as db:
            if division is None:
                cursor = await db.execute(
                    "SELECT COUNT(*) FROM team_champions WHERE guild_id = ? AND LOWER(team_name) = LOWER(?)",
                    (guild_id, team_name),
                )
            else:
                cursor = await db.execute(
                    "SELECT COUNT(*) FROM team_champions WHERE guild_id = ? AND LOWER(team_name) = LOWER(?) AND division = ?",
                    (guild_id, team_name, division),
                )
            row = await cursor.fetchone()
            return row[0]

    async def get_team_wdc_count(self, guild_id: int, team_name: str, division: int) -> int:
        flag_field = "d1_champion" if division == 1 else "d2_champion"
        team_field = "d1_champion_team" if division == 1 else "d2_champion_team"
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                f"SELECT COUNT(*) FROM driver_season_stats "
                f"WHERE guild_id = ? AND {flag_field} = 1 AND LOWER({team_field}) = LOWER(?)",
                (guild_id, team_name),
            )
            row = await cursor.fetchone()
            return row[0]

    async def set_team_best_wcc_finish(self, guild_id: int, team_name: str, division: int, position: int):
        await self.record_team_wcc_finish(guild_id, team_name, division, None, position)

    async def record_team_wcc_finish(
        self, guild_id: int, team_name: str, division: int, season, position: int
    ) -> tuple:
        """Records a season+division constructors' finish. Keeps the best (lowest) position
        together with the season it happened in; re-entering the same season corrects it.
        Returns (best_position, best_season, is_new_best)."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT best_wcc_finish, best_wcc_season FROM team_records "
                "WHERE guild_id = ? AND LOWER(team_name) = LOWER(?) AND division = ?",
                (guild_id, team_name, division),
            )
            row = await cursor.fetchone()
            current = row["best_wcc_finish"] if row else None
            current_season = row["best_wcc_season"] if row else None
            same_season = current_season == season
            is_new_best = current is None or position < current or same_season
            if is_new_best:
                await db.execute(
                    """
                    INSERT INTO team_records (guild_id, team_name, division, best_wcc_finish, best_wcc_season)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(guild_id, team_name, division)
                    DO UPDATE SET best_wcc_finish = excluded.best_wcc_finish,
                                  best_wcc_season = excluded.best_wcc_season
                    """,
                    (guild_id, team_name, division, position, season),
                )
                await db.commit()
                return position, season, True
            return current, current_season, False

    async def get_team_best_wcc_finish(self, guild_id: int, team_name: str, division: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT best_wcc_finish FROM team_records WHERE guild_id = ? AND LOWER(team_name) = LOWER(?) AND division = ?",
                (guild_id, team_name, division),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_team_best_wcc_record(self, guild_id: int, team_name: str, division: int):
        """Returns (position, season) of the team's best WCC finish."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT best_wcc_finish, best_wcc_season FROM team_records "
                "WHERE guild_id = ? AND LOWER(team_name) = LOWER(?) AND division = ?",
                (guild_id, team_name, division),
            )
            row = await cursor.fetchone()
            return (row[0], row[1]) if row else (None, None)

    # ---------------- Economy settings ----------------

    async def get_economy_settings(self, guild_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT bets_channel_id FROM economy_settings WHERE guild_id = ?", (guild_id,)
            )
            row = await cursor.fetchone()
            return {"bets_channel_id": row[0] if row else None}

    async def set_bets_channel(self, guild_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO economy_settings (guild_id, bets_channel_id) VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET bets_channel_id = excluded.bets_channel_id
                """,
                (guild_id, channel_id),
            )
            await db.commit()

    # ---------------- Poker ----------------

    async def get_poker_buy_in(self, guild_id: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            async with db.execute(
                "SELECT buy_in FROM poker_config WHERE guild_id = ?", (guild_id,)
            ) as cur:
                row = await cur.fetchone()
            return int(row[0]) if row else 10_000

    async def set_poker_buy_in(self, guild_id: int, amount: int) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO poker_config (guild_id, buy_in) VALUES (?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET buy_in = excluded.buy_in",
                (guild_id, int(amount)),
            )
            await db.commit()

    async def change_driver_cash(self, guild_id: int, user_id: int, delta: int, allow_negative: bool = False):
        """A driver's bettable cash is the drivers.cash balance. Returns the new balance,
        or None when the change would go negative and allow_negative is False."""
        driver = await self.get_driver(guild_id, user_id)
        current = (driver or {}).get("cash") or 0
        new_value = current + delta
        if not allow_negative and new_value < 0:
            return None
        await self.upsert_driver(guild_id, user_id, cash=new_value)
        return new_value

    async def set_driver_cash(self, guild_id: int, user_id: int, amount: int) -> int:
        await self.upsert_driver(guild_id, user_id, cash=amount)
        return amount

    # ---------------- Betting events ----------------

    async def create_event(
        self, guild_id: int, name: str, division: int, channel_id: int,
        rates: dict, entry_ids: list
    ) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """
                INSERT INTO events (guild_id, name, division, channel_id,
                                    rate_exact, rate_win, rate_podium, rate_top10, rate_dnf)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id, name, division, channel_id,
                    rates["exact"], rates["win"], rates["podium"], rates["top10"], rates["dnf"],
                ),
            )
            event_id = cursor.lastrowid
            for uid in entry_ids:
                await db.execute(
                    "INSERT OR IGNORE INTO event_entries (event_id, user_id) VALUES (?, ?)",
                    (event_id, uid),
                )
            await db.commit()
            return event_id

    async def get_event(self, guild_id: int, event_id: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM events WHERE guild_id = ? AND id = ?", (guild_id, event_id)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def list_events(self, guild_id: int, statuses) -> list:
        placeholders = ", ".join("?" for _ in statuses)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                f"SELECT * FROM events WHERE guild_id = ? AND status IN ({placeholders}) "
                f"ORDER BY id DESC LIMIT 25",
                (guild_id, *statuses),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def set_event_message(self, event_id: int, channel_id: int, message_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE events SET channel_id = ?, message_id = ? WHERE id = ?",
                (channel_id, message_id, event_id),
            )
            await db.commit()

    async def set_event_status_if(self, event_id: int, from_statuses, to_status: str) -> bool:
        placeholders = ", ".join("?" for _ in from_statuses)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                f"UPDATE events SET status = ? WHERE id = ? AND status IN ({placeholders})",
                (to_status, event_id, *from_statuses),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def set_event_odds(self, event_id: int, user_id: int, market: str, rate: float):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO event_odds (event_id, user_id, market, rate) VALUES (?, ?, ?, ?)
                ON CONFLICT(event_id, user_id, market) DO UPDATE SET rate = excluded.rate
                """,
                (event_id, user_id, market, rate),
            )
            await db.commit()

    async def get_event_odds(self, event_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT user_id, market, rate FROM event_odds WHERE event_id = ?", (event_id,)
            )
            return {(r[0], r[1]): r[2] for r in await cursor.fetchall()}

    async def get_event_entries(self, event_id: int) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT ee.user_id, d.driver_name
                FROM event_entries ee
                LEFT JOIN drivers d ON d.guild_id = (SELECT guild_id FROM events WHERE id = ?)
                                    AND d.user_id = ee.user_id
                WHERE ee.event_id = ?
                ORDER BY d.driver_name COLLATE NOCASE
                """,
                (event_id, event_id),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def set_event_result(self, event_id: int, user_id: int, position, dnf: bool):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO event_results (event_id, user_id, position, dnf) VALUES (?, ?, ?, ?)
                ON CONFLICT(event_id, user_id)
                DO UPDATE SET position = excluded.position, dnf = excluded.dnf
                """,
                (event_id, user_id, position, 1 if dnf else 0),
            )
            await db.commit()

    async def get_event_results(self, event_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT user_id, position, dnf FROM event_results WHERE event_id = ?", (event_id,)
            )
            return {r[0]: {"position": r[1], "dnf": bool(r[2])} for r in await cursor.fetchall()}

    # ---------------- Bets ----------------

    async def create_bet(
        self, guild_id: int, event_id: int, bettor_id: int, driver_id: int,
        market: str, position, stake: int, rate: float
    ) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """
                INSERT INTO bets (guild_id, event_id, bettor_id, driver_id, market, position, stake, rate, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (guild_id, event_id, bettor_id, driver_id, market, position, stake, rate),
            )
            await db.commit()
            return cursor.lastrowid

    async def get_bet(self, guild_id: int, bet_id: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM bets WHERE guild_id = ? AND id = ?", (guild_id, bet_id)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_bet_by_message(self, message_id: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM bets WHERE message_id = ?", (message_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def set_bet_message(self, bet_id: int, channel_id: int, message_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE bets SET channel_id = ?, message_id = ? WHERE id = ?",
                (channel_id, message_id, bet_id),
            )
            await db.commit()

    async def set_bet_status(self, bet_id: int, status: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("UPDATE bets SET status = ? WHERE id = ?", (status, bet_id))
            await db.commit()

    async def set_bet_status_if(self, bet_id: int, from_status, to_status: str, payout: int = 0) -> bool:
        if isinstance(from_status, str):
            from_status = (from_status,)
        placeholders = ", ".join("?" for _ in from_status)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                f"UPDATE bets SET status = ?, payout = ? WHERE id = ? AND status IN ({placeholders})",
                (to_status, payout, bet_id, *from_status),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def list_event_bets(self, event_id: int, statuses) -> list:
        placeholders = ", ".join("?" for _ in statuses)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                f"SELECT * FROM bets WHERE event_id = ? AND status IN ({placeholders}) ORDER BY id",
                (event_id, *statuses),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def list_user_bets(self, guild_id: int, user_id: int, limit: int = 15) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM bets WHERE guild_id = ? AND bettor_id = ? ORDER BY id DESC LIMIT ?",
                (guild_id, user_id, limit),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def count_active_user_bets(self, event_id: int, user_id: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT COUNT(*) FROM bets WHERE event_id = ? AND bettor_id = ? "
                "AND status IN ('pending', 'accepted')",
                (event_id, user_id),
            )
            row = await cursor.fetchone()
            return row[0]

    # ---------------- AI Q&A ----------------

    async def get_ai_config(self):
        """Returns ([(guild_id, channel_id)...] info channels, [(guild_id, channel_id)...] answer channels)."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("SELECT guild_id, channel_id FROM ai_info_channels")
            info = await cursor.fetchall()
            cursor = await db.execute(
                "SELECT guild_id, answer_channel_id FROM ai_settings WHERE answer_channel_id IS NOT NULL"
            )
            answers = await cursor.fetchall()
            return info, answers

    async def set_answer_channel(self, guild_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO ai_settings (guild_id, answer_channel_id) VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET answer_channel_id = excluded.answer_channel_id
                """,
                (guild_id, channel_id),
            )
            await db.commit()

    async def add_info_channel(self, guild_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO ai_info_channels (guild_id, channel_id) VALUES (?, ?)",
                (guild_id, channel_id),
            )
            await db.commit()

    async def remove_info_channel(self, guild_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM ai_info_channels WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id)
            )
            await db.execute(
                "DELETE FROM ai_knowledge WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id)
            )
            await db.commit()

    async def upsert_knowledge(
        self, guild_id: int, channel_id: int, message_id: int, author: str, created_at: str, content: str
    ):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO ai_knowledge (guild_id, channel_id, message_id, author, created_at, content)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, message_id) DO UPDATE SET
                    channel_id = excluded.channel_id,
                    author = excluded.author,
                    content = excluded.content
                """,
                (guild_id, channel_id, message_id, author, created_at, content),
            )
            await db.commit()

    async def delete_knowledge(self, guild_id: int, message_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM ai_knowledge WHERE guild_id = ? AND message_id = ?", (guild_id, message_id)
            )
            await db.commit()

    async def clear_channel_knowledge(self, guild_id: int, channel_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "DELETE FROM ai_knowledge WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id)
            )
            await db.commit()

    async def get_knowledge(self, guild_id: int, limit: int = 1500):
        """Remembered messages from the info channels, NEWEST first."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT channel_id, author, created_at, content FROM ai_knowledge "
                "WHERE guild_id = ? ORDER BY created_at DESC, message_id DESC LIMIT ?",
                (guild_id, limit),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def count_knowledge_by_channel(self, guild_id: int) -> dict:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT channel_id, COUNT(*) FROM ai_knowledge WHERE guild_id = ? GROUP BY channel_id",
                (guild_id,),
            )
            return {row[0]: row[1] for row in await cursor.fetchall()}


    # ---------------- Super Licences ----------------

    DEFAULT_LICENCE_FEES = {1: (500_000, 100_000), 2: (100_000, 10_000), 3: (100_000, 10_000)}
    LICENCE_STATUSES = ("valid", "pending", "insufficient", "expired")

    async def list_all_drivers(self, guild_id: int) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM drivers WHERE guild_id = ?", (guild_id,))
            return [dict(r) for r in await cursor.fetchall()]

    async def get_licence_fees(self, guild_id: int, division: int) -> dict:
        base, per_point = self.DEFAULT_LICENCE_FEES.get(division, self.DEFAULT_LICENCE_FEES[3])
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT base_fee, per_point FROM licence_settings WHERE guild_id = ? AND division = ?",
                (guild_id, division),
            )
            row = await cursor.fetchone()
            if row:
                return {"base_fee": row["base_fee"], "per_point": row["per_point"]}
        await self.set_licence_fees(guild_id, division, base, per_point)
        return {"base_fee": base, "per_point": per_point}

    async def set_licence_fees(self, guild_id: int, division: int, base_fee: int, per_point: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO licence_settings (guild_id, division, base_fee, per_point) VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id, division) DO UPDATE SET base_fee = excluded.base_fee, per_point = excluded.per_point
                """,
                (guild_id, division, base_fee, per_point),
            )
            await db.commit()

    async def get_licence_enforce(self, guild_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("SELECT enforce FROM licence_config WHERE guild_id = ?", (guild_id,))
            row = await cursor.fetchone()
            return bool(row[0]) if row else False

    async def set_licence_enforce(self, guild_id: int, enabled: bool):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO licence_config (guild_id, enforce) VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET enforce = excluded.enforce
                """,
                (guild_id, int(enabled)),
            )
            await db.commit()

    async def log_economy(self, guild_id: int, user_id, log_type: str, description: str, amount: int = 0):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO economy_log (guild_id, user_id, type, description, amount) VALUES (?, ?, ?, ?, ?)",
                (guild_id, user_id, log_type, description, amount),
            )
            await db.commit()

    async def list_economy_log(self, guild_id: int, user_id=None, limit: int = 25) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if user_id is None:
                cursor = await db.execute(
                    "SELECT * FROM economy_log WHERE guild_id = ? ORDER BY id DESC LIMIT ?", (guild_id, limit)
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM economy_log WHERE guild_id = ? AND user_id = ? ORDER BY id DESC LIMIT ?",
                    (guild_id, user_id, limit),
                )
            return [dict(r) for r in await cursor.fetchall()]

    async def _licence_division_and_points(self, guild_id: int, user_id: int, points_season: int):
        """Division for the licence (top-tier ride) and that division's points from points_season."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT division, points FROM driver_division_stats WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, points_season),
            )
            rows = [dict(r) for r in await cursor.fetchall()]
            if rows:
                best = max(rows, key=lambda r: (r["points"], -r["division"]))
                return best["division"], best["points"]
            cursor = await db.execute(
                "SELECT MIN(division) FROM division_lineups WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return (row[0] or 1), 0

    async def calculate_licence_fee(self, guild_id: int, user_id: int, points_season: int) -> dict:
        division, points = await self._licence_division_and_points(guild_id, user_id, points_season)
        if division >= 3:
            return {
                "division": division, "points": points, "weekly_salary": 0, "penalty_points": 0,
                "salary_multiplier": 0, "penalty_fine": 0, "fee": 0, "na": True,
            }
        salary = await self.get_weekly_salary(guild_id, user_id, division)
        cfg = await self.get_licence_fee_config(guild_id)
        stats = await self.get_driver_season_stats(guild_id, user_id, points_season)
        penalty_points = stats.get("penalty_points", 0) if stats else 0
        fee = salary * cfg["salary_multiplier"] + penalty_points * cfg["penalty_fine"]
        return {
            "division": division,
            "points": points,
            "weekly_salary": salary,
            "penalty_points": penalty_points,
            "salary_multiplier": cfg["salary_multiplier"],
            "penalty_fine": cfg["penalty_fine"],
            "fee": fee,
        }

    async def open_licence_renewal(self, guild_id: int, season: int, points_season: int) -> list:
        """Create/refresh licence rows for `season` from points scored in `points_season`.
        Keeps existing valid/exempt rows. Returns the upserted rows."""
        drivers = await self.list_all_drivers(guild_id)
        results = []
        for d in drivers:
            info = await self.calculate_licence_fee(guild_id, d["user_id"], points_season)
            existing = await self.get_licence(guild_id, d["user_id"], season)
            if existing and (existing["status"] == "valid" or existing["exempt"]):
                results.append(existing)
                continue
            if info.get("na"):
                lic = await self.upsert_licence(
                    guild_id, d["user_id"], season,
                    division=info["division"], points=info["points"], fee=0, status="valid",
                )
                results.append(lic)
                continue
            status = "pending" if (d["cash"] or 0) >= info["fee"] else "insufficient"
            lic = await self.upsert_licence(
                guild_id, d["user_id"], season,
                division=info["division"], points=info["points"], fee=info["fee"], status=status,
            )
            results.append(lic)
        return results

    async def recalculate_licence_fees(self, guild_id: int, season: int, points_season: int) -> int:
        """Recompute fees from (possibly corrected) stats for licences not yet paid."""
        licences = await self.list_licences(guild_id, season)
        changed = 0
        for lic in licences:
            if lic["status"] == "valid" or lic["exempt"]:
                continue
            info = await self.calculate_licence_fee(guild_id, lic["user_id"], points_season)
            driver = await self.get_driver(guild_id, lic["user_id"])
            status = "pending" if (driver["cash"] or 0) >= info["fee"] else "insufficient"
            await self.upsert_licence(
                guild_id, lic["user_id"], season,
                division=info["division"], points=info["points"], fee=info["fee"], status=status,
            )
            changed += 1
        return changed

    async def upsert_licence(self, guild_id: int, user_id: int, season: int, **fields) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM superlicences WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, season),
            )
            row = await cursor.fetchone()
            current = dict(row) if row else {
                "division": None, "points": 0, "fee": 0, "status": "pending", "exempt": 0, "paid_at": None,
            }
            merged = {**current, **fields}
            merged.setdefault("updated_at", datetime_utcnow())
            await db.execute(
                """
                INSERT INTO superlicences (guild_id, user_id, season, division, points, fee, status, exempt, paid_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id, season) DO UPDATE SET
                    division = excluded.division, points = excluded.points, fee = excluded.fee,
                    status = excluded.status, exempt = excluded.exempt, paid_at = excluded.paid_at,
                    updated_at = excluded.updated_at
                """,
                (
                    guild_id, user_id, season, merged["division"], merged["points"], merged["fee"],
                    merged["status"], merged["exempt"], merged["paid_at"], merged["updated_at"],
                ),
            )
            await db.commit()
            cursor = await db.execute(
                "SELECT * FROM superlicences WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, season),
            )
            return dict(await cursor.fetchone())

    async def get_licence(self, guild_id: int, user_id: int, season: int):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM superlicences WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, season),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def list_licences(self, guild_id: int, season: int) -> list:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT s.*, d.driver_name FROM superlicences s
                LEFT JOIN drivers d ON d.guild_id = s.guild_id AND d.user_id = s.user_id
                WHERE s.guild_id = ? AND s.season = ?
                ORDER BY s.status, s.fee DESC
                """,
                (guild_id, season),
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def set_licence_status(self, guild_id: int, user_id: int, season: int, status: str):
        return await self.upsert_licence(guild_id, user_id, season, status=status)

    async def set_licence_exempt(self, guild_id: int, user_id: int, season: int, exempt: bool):
        return await self.upsert_licence(guild_id, user_id, season, exempt=int(exempt))

    async def expire_unpaid_licences(self, guild_id: int, season: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "UPDATE superlicences SET status = 'expired', updated_at = ? "
                "WHERE guild_id = ? AND season = ? AND status IN ('pending', 'insufficient') AND exempt = 0",
                (datetime_utcnow(), guild_id, season),
            )
            await db.commit()
            return cursor.rowcount

    async def pay_licence(self, guild_id: int, user_id: int, season: int) -> dict:
        """Atomically deduct the fee from the driver's personal cash and mark the licence valid.
        Never goes negative, never double-charges, and logs the payment."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("BEGIN")
            cursor = await db.execute(
                "SELECT * FROM superlicences WHERE guild_id = ? AND user_id = ? AND season = ?",
                (guild_id, user_id, season),
            )
            lic = await cursor.fetchone()
            if not lic:
                await db.rollback()
                return {"ok": False, "reason": "no_licence"}
            if lic["exempt"]:
                await db.rollback()
                return {"ok": False, "reason": "exempt"}
            if lic["status"] == "valid":
                await db.rollback()
                return {"ok": False, "reason": "already_paid"}
            if lic["status"] == "expired":
                await db.rollback()
                return {"ok": False, "reason": "expired"}
            cursor = await db.execute(
                "SELECT cash FROM drivers WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            driver = await cursor.fetchone()
            cash = driver["cash"] if driver else 0
            if cash < lic["fee"]:
                await db.execute(
                    "UPDATE superlicences SET status = 'insufficient', updated_at = ? "
                    "WHERE guild_id = ? AND user_id = ? AND season = ?",
                    (datetime_utcnow(), guild_id, user_id, season),
                )
                await db.commit()
                return {"ok": False, "reason": "insufficient", "fee": lic["fee"], "cash": cash}
            remaining = cash - lic["fee"]
            await db.execute(
                "UPDATE drivers SET cash = ? WHERE guild_id = ? AND user_id = ?", (remaining, guild_id, user_id)
            )
            paid_at = datetime_utcnow()
            await db.execute(
                "UPDATE superlicences SET status = 'valid', paid_at = ?, updated_at = ? "
                "WHERE guild_id = ? AND user_id = ? AND season = ?",
                (paid_at, paid_at, guild_id, user_id, season),
            )
            await db.execute(
                "INSERT INTO economy_log (guild_id, user_id, type, description, amount) VALUES (?, ?, ?, ?, ?)",
                (
                    guild_id, user_id, "licence_payment",
                    f"Super Licence paid for Season {season} (D{lic['division']}, {lic['points']} pts)", -lic["fee"],
                ),
            )
            await db.commit()
            return {"ok": True, "fee": lic["fee"], "remaining": remaining, "paid_at": paid_at}

    async def has_valid_licence(self, guild_id: int, user_id: int, season: int) -> bool:
        lic = await self.get_licence(guild_id, user_id, season)
        if not lic:
            return False
        return lic["status"] == "valid" or bool(lic["exempt"])

    # ---------------- Team economy costs ----------------

    DEFAULT_TEAM_COSTS = {
        1: {"weekly_running": 2_500_000, "weekly_reserve": 500_000, "luxury_threshold": 50_000_000,
            "luxury_rate": 0.10, "repair_minor": 500_000, "repair_major": 2_000_000, "repair_severe": 4_000_000},
        2: {"weekly_running": 150_000, "weekly_reserve": 50_000, "luxury_threshold": 10_000_000,
            "luxury_rate": 0.10, "repair_minor": 50_000, "repair_major": 200_000, "repair_severe": 400_000},
        3: {"weekly_running": 0, "weekly_reserve": 0, "luxury_threshold": 0,
            "luxury_rate": 0.0, "repair_minor": 25_000, "repair_major": 100_000, "repair_severe": 200_000},
    }

    async def get_team_costs(self, guild_id: int, division: int) -> dict:
        defaults = self.DEFAULT_TEAM_COSTS.get(division, self.DEFAULT_TEAM_COSTS[3])
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM team_cost_settings WHERE guild_id = ? AND division = ?", (guild_id, division)
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
        await self.set_team_costs(guild_id, division, **defaults)
        merged = {"guild_id": guild_id, "division": division}
        merged.update(defaults)
        return merged

    async def set_team_costs(self, guild_id: int, division: int, **fields) -> dict:
        current = await self.get_team_costs_raw(guild_id, division)
        current.update(fields)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO team_cost_settings (guild_id, division, weekly_running, weekly_reserve,
                    luxury_threshold, luxury_rate, repair_minor, repair_major, repair_severe)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, division) DO UPDATE SET
                    weekly_running = excluded.weekly_running, weekly_reserve = excluded.weekly_reserve,
                    luxury_threshold = excluded.luxury_threshold, luxury_rate = excluded.luxury_rate,
                    repair_minor = excluded.repair_minor, repair_major = excluded.repair_major,
                    repair_severe = excluded.repair_severe
                """,
                (
                    guild_id, division, current["weekly_running"], current["weekly_reserve"],
                    current["luxury_threshold"], current["luxury_rate"],
                    current["repair_minor"], current["repair_major"], current["repair_severe"],
                ),
            )
            await db.commit()
        return current

    async def get_team_costs_raw(self, guild_id: int, division: int) -> dict:
        defaults = self.DEFAULT_TEAM_COSTS.get(division, self.DEFAULT_TEAM_COSTS[3])
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM team_cost_settings WHERE guild_id = ? AND division = ?", (guild_id, division)
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
        merged = {"guild_id": guild_id, "division": division}
        merged.update(defaults)
        return merged

    async def count_reserves(self, guild_id: int, division: int, team_name: str) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT COUNT(*) FROM division_lineups WHERE guild_id = ? AND division = ? "
                "AND LOWER(team_name) = LOWER(?) AND role = 'reserve'",
                (guild_id, division, team_name),
            )
            row = await cursor.fetchone()
            return row[0] or 0

    async def set_team_finance_entry(
        self, guild_id: int, division: int, team_name: str,
        kind: str, label: str, weekly_amount: int, per_reserve: bool = False,
    ) -> None:
        """Add or overwrite one labelled weekly funding/cost entry for a team.
        kind is 'funding' or 'cost'. per_reserve=True multiplies the amount by the
        team's reserve driver count each week (used for the reserve cost)."""
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO team_finance_entries
                    (guild_id, division, team_name, kind, label, weekly_amount, per_reserve)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, division, team_name, kind, label) DO UPDATE SET
                    weekly_amount = excluded.weekly_amount,
                    per_reserve = excluded.per_reserve
                """,
                (guild_id, division, team_name, kind, label, weekly_amount, 1 if per_reserve else 0),
            )
            await db.commit()

    async def remove_team_finance_entry(
        self, guild_id: int, division: int, team_name: str, kind: str, label: str
    ) -> bool:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "DELETE FROM team_finance_entries WHERE guild_id = ? AND division = ? "
                "AND LOWER(team_name) = LOWER(?) AND kind = ? AND LOWER(label) = LOWER(?)",
                (guild_id, division, team_name, kind, label),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def list_team_finance_entries(
        self, guild_id: int, division: int, team_name: str = None
    ) -> list:
        """Labelled weekly finance entries. team_name None = every team in the division."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if team_name is None:
                cursor = await db.execute(
                    "SELECT * FROM team_finance_entries WHERE guild_id = ? AND division = ? "
                    "ORDER BY team_name COLLATE NOCASE, kind, label COLLATE NOCASE",
                    (guild_id, division),
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM team_finance_entries WHERE guild_id = ? AND division = ? "
                    "AND LOWER(team_name) = LOWER(?) ORDER BY kind, label COLLATE NOCASE",
                    (guild_id, division, team_name),
                )
            return [dict(r) for r in await cursor.fetchall()]

    async def pay_team_weekly_finance(self, guild_id: int, division: int) -> list:
        """Apply one week of per-team finance: + every funding entry, - every cost entry
        (per_reserve entries are multiplied by the team's reserve count).
        Unset teams pay/receive nothing. Teams may go negative (debt).
        Returns [(team, funding, costs, reserves, new_balance)]."""
        teams = await self.list_teams(guild_id, division)
        entries = {}
        for e in await self.list_team_finance_entries(guild_id, division):
            entries.setdefault(e["team_name"].lower(), []).append(e)
        results = []
        for t in teams:
            rows = entries.get(t["name"].lower(), [])
            reserves = await self.count_reserves(guild_id, division, t["name"])
            funding = sum(e["weekly_amount"] for e in rows if e["kind"] == "funding")
            costs = sum(
                e["weekly_amount"] * (reserves if e["per_reserve"] else 1)
                for e in rows if e["kind"] == "cost"
            )
            new_balance = await self.change_team_balance(guild_id, t["name"], division, funding - costs)
            results.append((t["name"], funding, costs, reserves, new_balance))
        return results


def datetime_utcnow():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
