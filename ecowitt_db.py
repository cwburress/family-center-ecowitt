from contextlib import contextmanager
import os
import sqlite3
import time

try:
    import fcntl
except ImportError:
    fcntl = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "ecowitt.db")
LOCK_PATH = os.path.join(BASE_DIR, ".ecowitt_db_writer.lock")


def _parse_float(val):
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    token = str(val).strip().split()[0].rstrip("%")
    try:
        return float(token)
    except ValueError:
        return None


@contextmanager
def get_connection(db_path=DEFAULT_DB_PATH):
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        yield conn
    finally:
        conn.close()


def init_db(db_path=DEFAULT_DB_PATH):
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS samples (
                ts INTEGER PRIMARY KEY,
                outdoor_temp REAL,
                feels_like REAL,
                dew_point REAL,
                outdoor_humidity REAL,
                indoor_temp REAL,
                indoor_humidity REAL,
                pressure_rel REAL,
                wind_speed REAL,
                wind_gust REAL,
                wind_dir_deg INTEGER,
                solar_rad REAL,
                uv_index REAL,
                rain_rate REAL,
                rain_daily REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS weather_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                value REAL,
                unit TEXT,
                details TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_weather_events_ts ON weather_events(ts DESC)"
        )
        conn.commit()


class EcowittRecorder:
    """Buffers 5-second readings and persists 1-minute rollups + notable events."""

    def __init__(self, db_path=DEFAULT_DB_PATH):
        self.db_path = db_path
        self.current_minute = None
        self.buffer = []
        self._last_raining = None
        self._lock_fp = None
        self._has_writer_lock = None
        init_db(self.db_path)

    def _acquire_writer_lock(self):
        if self._has_writer_lock is not None:
            return self._has_writer_lock
        if fcntl is None:
            self._has_writer_lock = True
            return True
        try:
            self._lock_fp = open(LOCK_PATH, "w")
            fcntl.flock(self._lock_fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._has_writer_lock = True
        except OSError:
            self._has_writer_lock = False
        return self._has_writer_lock

    def ingest(self, reading, now_ts=None):
        """Buffer a live reading; flush to SQLite whenever the minute rolls over."""
        if not reading or not reading.get("online"):
            return False
        if not self._acquire_writer_lock():
            return False

        ts = int(now_ts if now_ts is not None else time.time())
        minute_ts = (ts // 60) * 60

        if self.current_minute is None:
            self.current_minute = minute_ts

        flushed = False
        if minute_ts > self.current_minute and self.buffer:
            self._flush_minute(self.current_minute, self.buffer)
            self.buffer = []
            self.current_minute = minute_ts
            flushed = True

        self.buffer.append(reading)
        return flushed

    def flush_now(self):
        """Force-flush the current buffer (useful for tests or shutdown)."""
        if self.buffer and self.current_minute is not None:
            self._flush_minute(self.current_minute, self.buffer)
            self.buffer = []
            return True
        return False

    def _avg(self, key):
        vals = [_parse_float(r.get(key)) for r in self.buffer]
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    def _max(self, key):
        vals = [_parse_float(r.get(key)) for r in self.buffer]
        vals = [v for v in vals if v is not None]
        return round(max(vals), 2) if vals else None

    def _last(self, key):
        for r in reversed(self.buffer):
            v = _parse_float(r.get(key))
            if v is not None:
                return v
        return None

    def _flush_minute(self, minute_ts, readings):
        if not readings:
            return
        row = {
            "ts": minute_ts,
            "outdoor_temp": self._avg("outdoor_temp"),
            "feels_like": self._avg("feels_like"),
            "dew_point": self._avg("dew_point"),
            "outdoor_humidity": self._avg("outdoor_humidity"),
            "indoor_temp": self._avg("indoor_temp"),
            "indoor_humidity": self._avg("indoor_humidity"),
            "pressure_rel": self._avg("pressure_rel"),
            "wind_speed": self._avg("wind_speed"),
            "wind_gust": self._max("wind_gust"),
            "wind_dir_deg": int(round(self._last("wind_dir_deg"))) if self._last("wind_dir_deg") is not None else None,
            "solar_rad": self._avg("solar_rad"),
            "uv_index": self._max("uv_index"),
            "rain_rate": self._max("rain_rate"),
            "rain_daily": self._last("rain_daily"),
        }

        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO samples (
                    ts, outdoor_temp, feels_like, dew_point, outdoor_humidity,
                    indoor_temp, indoor_humidity, pressure_rel,
                    wind_speed, wind_gust, wind_dir_deg,
                    solar_rad, uv_index, rain_rate, rain_daily
                ) VALUES (
                    :ts, :outdoor_temp, :feels_like, :dew_point, :outdoor_humidity,
                    :indoor_temp, :indoor_humidity, :pressure_rel,
                    :wind_speed, :wind_gust, :wind_dir_deg,
                    :solar_rad, :uv_index, :rain_rate, :rain_daily
                )
                """,
                row,
            )
            self._detect_events(conn, row, readings)
            conn.commit()

    def _detect_events(self, conn, row, readings):
        ts = row["ts"]
        gust = row.get("wind_gust")
        if gust is not None and gust >= 25.0:
            recent = conn.execute(
                "SELECT 1 FROM weather_events WHERE event_type='wind_gust' AND ts >= ? LIMIT 1",
                (ts - 1800,),
            ).fetchone()
            if not recent:
                conn.execute(
                    "INSERT INTO weather_events (ts, event_type, title, value, unit, details) VALUES (?, ?, ?, ?, ?, ?)",
                    (ts, "wind_gust", f"High Wind Gust ({gust:.1f} mph)", gust, "mph", "30-min peak gust alert"),
                )

        is_raining = any(bool(r.get("is_raining")) for r in readings)
        if self._last_raining is False and is_raining:
            conn.execute(
                "INSERT INTO weather_events (ts, event_type, title, value, unit, details) VALUES (?, ?, ?, ?, ?, ?)",
                (ts, "rain_started", "Rain Detected", row.get("rain_rate") or 0.0, "in/hr", "Piezo rain sensor triggered"),
            )
        self._last_raining = is_raining


def query_history(range_key="24h", db_path=DEFAULT_DB_PATH, now_ts=None):
    """Query downsampled time-series samples, summary stats, and events for 24h / 7d / 30d."""
    now = int(now_ts if now_ts is not None else time.time())
    configs = {
        "24h": (24 * 3600, 60),
        "7d": (7 * 24 * 3600, 900),
        "30d": (30 * 24 * 3600, 3600),
    }
    window_sec, bucket_sec = configs.get(range_key, configs["24h"])
    since = now - window_sec

    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                (ts / ?) * ? AS bucket_ts,
                ROUND(AVG(outdoor_temp), 2) AS outdoor_temp,
                ROUND(AVG(feels_like), 2) AS feels_like,
                ROUND(AVG(dew_point), 2) AS dew_point,
                ROUND(AVG(outdoor_humidity), 1) AS outdoor_humidity,
                ROUND(AVG(indoor_temp), 2) AS indoor_temp,
                ROUND(AVG(indoor_humidity), 1) AS indoor_humidity,
                ROUND(AVG(pressure_rel), 3) AS pressure_rel,
                ROUND(AVG(wind_speed), 2) AS wind_speed,
                ROUND(MAX(wind_gust), 2) AS wind_gust,
                ROUND(AVG(solar_rad), 1) AS solar_rad,
                ROUND(MAX(uv_index), 1) AS uv_index,
                ROUND(MAX(rain_rate), 2) AS rain_rate,
                ROUND(MAX(rain_daily), 2) AS rain_daily
            FROM samples
            WHERE ts >= ?
            GROUP BY bucket_ts
            ORDER BY bucket_ts ASC
            """,
            (bucket_sec, bucket_sec, since),
        ).fetchall()

        summary_row = conn.execute(
            """
            SELECT
                COUNT(*) AS sample_count,
                ROUND(MIN(outdoor_temp), 1) AS min_outdoor_temp,
                ROUND(MAX(outdoor_temp), 1) AS max_outdoor_temp,
                ROUND(MAX(wind_gust), 1) AS max_wind_gust,
                ROUND(AVG(wind_speed), 1) AS avg_wind_speed,
                ROUND(MIN(pressure_rel), 2) AS min_pressure,
                ROUND(MAX(pressure_rel), 2) AS max_pressure,
                ROUND(MAX(rain_daily), 2) AS max_rain_daily
            FROM samples
            WHERE ts >= ?
            """,
            (since,),
        ).fetchone()

        events_rows = conn.execute(
            """
            SELECT id, ts, event_type, title, value, unit, details
            FROM weather_events
            WHERE ts >= ?
            ORDER BY ts DESC
            LIMIT 50
            """,
            (since,),
        ).fetchall()

        latest_p = conn.execute(
            "SELECT ts, pressure_rel FROM samples WHERE pressure_rel IS NOT NULL ORDER BY ts DESC LIMIT 1"
        ).fetchone()
        past_p = None
        if latest_p:
            past_p = conn.execute(
                "SELECT pressure_rel FROM samples WHERE pressure_rel IS NOT NULL AND ts <= ? ORDER BY ts DESC LIMIT 1",
                (latest_p["ts"] - 3 * 3600,),
            ).fetchone()

    summary = dict(summary_row) if summary_row else {}
    if latest_p and past_p and latest_p["pressure_rel"] is not None and past_p["pressure_rel"] is not None:
        delta = round(float(latest_p["pressure_rel"]) - float(past_p["pressure_rel"]), 3)
        summary["pressure_delta_3h"] = delta
        summary["pressure_trend"] = "Rising" if delta >= 0.03 else ("Falling" if delta <= -0.03 else "Steady")
    else:
        summary["pressure_delta_3h"] = None
        summary["pressure_trend"] = None

    return {
        "range": range_key if range_key in configs else "24h",
        "bucket_seconds": bucket_sec,
        "since": since,
        "samples": [dict(r) for r in rows],
        "summary": summary,
        "events": [dict(e) for e in events_rows],
    }


def query_events(limit=50, db_path=DEFAULT_DB_PATH):
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT id, ts, event_type, title, value, unit, details FROM weather_events ORDER BY ts DESC LIMIT ?",
            (max(1, min(200, int(limit))),),
        ).fetchall()
    return [dict(r) for r in rows]
