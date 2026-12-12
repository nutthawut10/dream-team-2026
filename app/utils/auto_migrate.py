"""
Idempotent Auto-Migration Runner for Dream Team 2026 (MySQL / MariaDB).

Tracks applied migrations in `tb_schema_migrations` so every startup or deploy
safely applies only missing schema changes and performance indexes with zero downtime.

Usage:
    python app/utils/auto_migrate.py
"""
import logging
from typing import Callable, List, Tuple

from server import get_db_connection, close_db_connection

logger = logging.getLogger("dreamteam.auto_migrate")


def _table_exists(cur, table_name: str) -> bool:
    cur.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s LIMIT 1",
        (table_name,),
    )
    return cur.fetchone() is not None


def _column_exists(cur, table_name: str, col_name: str) -> bool:
    cur.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s LIMIT 1",
        (table_name, col_name),
    )
    return cur.fetchone() is not None


def _index_exists(cur, table_name: str, index_name: str) -> bool:
    cur.execute(
        "SELECT 1 FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = %s AND index_name = %s LIMIT 1",
        (table_name, index_name),
    )
    return cur.fetchone() is not None


def _add_column_if_missing(cur, table_name: str, col_name: str, col_def: str) -> None:
    if _table_exists(cur, table_name) and not _column_exists(cur, table_name, col_name):
        cur.execute(f"ALTER TABLE `{table_name}` ADD COLUMN `{col_name}` {col_def}")
        logger.info("Added column %s.%s", table_name, col_name)


def _add_index_if_missing(cur, table_name: str, index_name: str, cols_sql: str) -> None:
    if _table_exists(cur, table_name) and not _index_exists(cur, table_name, index_name):
        cur.execute(f"ALTER TABLE `{table_name}` ADD INDEX `{index_name}` ({cols_sql})")
        logger.info("Added index %s on %s(%s)", index_name, table_name, cols_sql)


# --- Versioned Migrations ---

def _m001_member_oauth_and_line(cur) -> None:
    _add_column_if_missing(cur, "tb_member", "oauth_provider", "VARCHAR(32) DEFAULT NULL")
    _add_column_if_missing(cur, "tb_member", "oauth_uid", "VARCHAR(191) DEFAULT NULL")
    _add_column_if_missing(cur, "tb_member", "line_user_id", "VARCHAR(128) DEFAULT NULL")
    _add_column_if_missing(cur, "tb_member", "line_display_name", "VARCHAR(191) DEFAULT NULL")
    _add_index_if_missing(cur, "tb_member", "idx_member_oauth_uid", "`oauth_provider`, `oauth_uid`")
    _add_index_if_missing(cur, "tb_member", "idx_member_line_uid", "`line_user_id`")


def _m002_v14_engagement_tables(cur) -> None:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tb_water_logs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            mem_user VARCHAR(100) NOT NULL,
            log_date DATE NOT NULL,
            glasses INT NOT NULL DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_water_user_date (mem_user, log_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tb_buddy_nudges (
            id INT AUTO_INCREMENT PRIMARY KEY,
            from_user VARCHAR(100) NOT NULL,
            to_user VARCHAR(100) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_nudge_pair_time (from_user, to_user, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tb_weekly_duels (
            id INT AUTO_INCREMENT PRIMARY KEY,
            challenger VARCHAR(100) NOT NULL,
            opponent VARCHAR(100) NOT NULL,
            metric VARCHAR(32) NOT NULL DEFAULT 'distance',
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_duel_status_dates (status, start_date, end_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tb_strava_tokens (
            id INT AUTO_INCREMENT PRIMARY KEY,
            mem_user VARCHAR(100) NOT NULL UNIQUE,
            athlete_id VARCHAR(64) DEFAULT NULL,
            access_token TEXT,
            refresh_token TEXT,
            expires_at BIGINT DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def _m003_announce_history(cur) -> None:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tb_announce_history (
            id INT AUTO_INCREMENT PRIMARY KEY,
            ann_year INT NOT NULL,
            ann_topic VARCHAR(255) NOT NULL,
            ann_detail LONGTEXT NOT NULL,
            is_active TINYINT(1) NOT NULL DEFAULT 0,
            created_by VARCHAR(100) DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_ann_year (ann_year),
            INDEX idx_ann_active (is_active)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def _m004_performance_indexes(cur) -> None:
    if _column_exists(cur, "tb_workout", "wo_date") and _column_exists(cur, "tb_workout", "wo_fname"):
        _add_index_if_missing(cur, "tb_workout", "idx_wo_date_fname", "`wo_date`, `wo_fname`")
    if _column_exists(cur, "tb_daily_steps", "mem_user") and _column_exists(cur, "tb_daily_steps", "step_date"):
        _add_index_if_missing(cur, "tb_daily_steps", "idx_steps_user_date", "`mem_user`, `step_date`")


def _m005_line_notify_channel(cur) -> None:
    _add_column_if_missing(cur, "tb_line_bot_config", "notify_channel", "VARCHAR(20) NOT NULL DEFAULT 'both'")
    _add_column_if_missing(cur, "tb_line_bot_config", "notify_routes_json", "TEXT DEFAULT NULL")


def _m006_line_notify_routes_json(cur) -> None:
    _add_column_if_missing(cur, "tb_line_bot_config", "notify_routes_json", "TEXT DEFAULT NULL")


def _m007_health_data_synced_vitals(cur) -> None:
    _add_column_if_missing(cur, "tb_health_data", "heart_rate_avg", "INT DEFAULT NULL")
    _add_column_if_missing(cur, "tb_health_data", "resting_hr", "INT DEFAULT NULL")
    _add_column_if_missing(cur, "tb_health_data", "spo2_pct", "DECIMAL(4,1) DEFAULT NULL")
    _add_column_if_missing(cur, "tb_health_data", "sleep_min", "INT DEFAULT NULL")
    _add_column_if_missing(cur, "tb_health_data", "water_ml", "INT DEFAULT NULL")
    _add_column_if_missing(cur, "tb_health_data", "source_app", "VARCHAR(120) DEFAULT NULL")


MIGRATIONS: List[Tuple[str, str, Callable]] = [
    ("20261207_001", "Add OAuth & LINE columns + indexes on tb_member", _m001_member_oauth_and_line),
    ("20261207_002", "Ensure v1.4 engagement tables (water, nudges, duels, strava)", _m002_v14_engagement_tables),
    ("20261207_003", "Ensure tb_announce_history table", _m003_announce_history),
    ("20261207_004", "Ensure performance composite indexes on workout & steps", _m004_performance_indexes),
    ("20261209_005", "Add notify_channel column to tb_line_bot_config (line_group/inapp/both)", _m005_line_notify_channel),
    ("20261209_006", "Add notify_routes_json per-function notification routing column", _m006_line_notify_routes_json),
    ("20261212_007", "Add synced vitals columns (HR, RHR, SpO2, Sleep, Water, Source) to tb_health_data", _m007_health_data_synced_vitals),
]


def run_auto_migrations() -> dict:
    """Apply all pending migrations idempotently and return a summary dict."""
    con = get_db_connection()
    if not con:
        return {"ok": False, "error": "Database connection unavailable", "applied": []}

    applied: List[str] = []
    skipped: List[str] = []
    try:
        with con.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_schema_migrations (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    version VARCHAR(64) NOT NULL UNIQUE,
                    name VARCHAR(255) NOT NULL,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            con.commit()

            cur.execute("SELECT version FROM tb_schema_migrations")
            done = {r["version"] for r in (cur.fetchall() or [])}

            for version, name, fn in MIGRATIONS:
                if version in done:
                    skipped.append(version)
                    continue
                fn(cur)
                cur.execute(
                    "INSERT IGNORE INTO tb_schema_migrations (version, name) VALUES (%s, %s)",
                    (version, name),
                )
                con.commit()
                applied.append(version)
                logger.info("Auto-migration applied: %s (%s)", version, name)

        return {"ok": True, "applied": applied, "skipped": skipped, "total": len(MIGRATIONS)}
    except Exception as exc:
        try:
            con.rollback()
        except Exception:
            pass
        logger.error("Auto-migration error: %s", exc)
        return {"ok": False, "error": str(exc), "applied": applied}
    finally:
        close_db_connection(con)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = run_auto_migrations()
    print("AUTO_MIGRATE_RESULT:", result)
    if not result.get("ok"):
        raise SystemExit(1)
