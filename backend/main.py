from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import sqlite3
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).parent / "31-10.db"

app = FastAPI(title="Conveyor Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------- DB ----------------

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def parse_ts(ts):
    return datetime.fromisoformat(ts)

def table_columns(db, table):
    return [c["name"] for c in db.execute(f"PRAGMA table_info({table})")]

# ---------------- MODELS ----------------

class DevLogin(BaseModel):
    mode: str  # admin / viewer

class StationAction(BaseModel):
    orderid: str
    stationid: str
    role: str
    reason: str

class OrderAction(BaseModel):
    orderid: str
    role: str
    reason: str
    status: str | None = None

# ---------------- HELPERS ----------------

def require_admin(role: str):
    if role != "admin":
        raise HTTPException(403, "Admin only")

def log_action(db, orderid, action, role, reason, stationid=None):
    db.execute(
        """
        INSERT INTO user_activity
        (orderid, action, stationid, role, reason, timestamp)
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (orderid, action, stationid, role, reason)
    )

# ---------------- PHASE-2 HELPERS ----------------

def get_expected_path(db, orderid):
    """
    Dynamically discover station column in dashboard table.
    """
    cols = table_columns(db, "dashboard")

    station_col = None
    for c in ["stationid", "station_id", "station", "next_station", "to_station"]:
        if c in cols:
            station_col = c
            break

    if not station_col:
        return None  # expected path not defined

    rows = db.execute(
        f"""
        SELECT {station_col} AS station
        FROM dashboard
        WHERE orderid = ?
        ORDER BY CAST({station_col} AS INTEGER)
        """,
        (orderid,)
    ).fetchall()

    return [int(r["station"]) for r in rows]

# ---------------- API ----------------

@app.post("/login")
def login(data: DevLogin):
    if data.mode not in ["admin", "viewer"]:
        raise HTTPException(400)
    return {"role": data.mode}

@app.get("/order/{orderid}")
def get_order(orderid: str):
    db = get_db()

    order = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE orderid = ?
        """,
        (orderid,)
    ).fetchone()

    if not order:
        raise HTTPException(404)

    stations = db.execute(
        """
        SELECT stationid, reachedstatus, holdstatus, type, timestamp
        FROM orderdetails
        WHERE orderid = ?
        ORDER BY CAST(stationid AS INTEGER)
        """,
        (orderid,)
    ).fetchall()

    return {
        "order": dict(order),
        "stations": [dict(s) for s in stations],
    }

@app.get("/search/{value}")
def search(value: str):
    db = get_db()

    # 1?? Exact orderid match
    order = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE orderid = ?
        """,
        (value,)
    ).fetchone()

    if order:
        return {
            "mode": "orderid",
            "results": [dict(order)]
        }

    # 2?? Traycode match ? return ALL
    rows = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE traycode = ?
        ORDER BY id DESC
        """,
        (value,)
    ).fetchall()

    if not rows:
        raise HTTPException(404, "No order or tray found")

    return {
        "mode": "traycode",
        "results": [dict(r) for r in rows]
    }



# ---------------- PHASE-2 API ----------------

@app.get("/phase2/path/{orderid}")
def phase2_path(orderid: str):
    db = get_db()

    expected = get_expected_path(db, orderid)

    actual_rows = db.execute(
        """
        SELECT stationid, reachedstatus, timestamp
        FROM orderdetails
        WHERE orderid = ?
        """,
        (orderid,)
    ).fetchall()

    actual_map = {
        int(r["stationid"]): {
            "reached": r["reachedstatus"],
            "timestamp": r["timestamp"]
        }
        for r in actual_rows
    }

    reached = [
        int(r["stationid"])
        for r in actual_rows
        if r["reachedstatus"] == 1
    ]

    current_station = max(reached) if reached else None

    timeline = []

    if expected:
        for s in expected:
            if s in actual_map and actual_map[s]["reached"] == 1:
                state = "MATCHED"
            elif current_station and s < current_station:
                state = "UNCERTAIN"
            else:
                state = "PENDING"

            timeline.append({
                "stationid": s,
                "state": state,
                "timestamp": actual_map.get(s, {}).get("timestamp")
            })

    return {
        "orderid": orderid,
        "expected_available": expected is not None,
        "current_station": current_station,
        "timeline": timeline
    }

# ---------------- HISTORY ----------------
@app.get("/latest")
def latest_trays():
    db = get_db()
    rows = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        ORDER BY id DESC
        LIMIT 20
        """
    ).fetchall()

    return [dict(r) for r in rows]


@app.get("/tray/{traycode}/history")
def tray_history(traycode: str):
    db = get_db()
    rows = db.execute(
        """
        SELECT orderid, status
        FROM Ordertable
        WHERE traycode = ?
        ORDER BY id DESC
        """,
        (traycode,)
    ).fetchall()

    return [dict(r) for r in rows]

@app.get("/logs/correlated/{orderid}")
def correlated_logs(orderid: str):
    db = get_db()

    # Get traycode
    order = db.execute(
        "SELECT traycode FROM Ordertable WHERE orderid = ?",
        (orderid,)
    ).fetchone()

    if not order:
        raise HTTPException(404)

    traycode = order["traycode"]

    # Get station reach times
    stations = db.execute(
        """
        SELECT stationid, timestamp
        FROM orderdetails
        WHERE orderid = ? AND timestamp IS NOT NULL
        """,
        (orderid,)
    ).fetchall()

    # Get logs for tray
    logs = db.execute(
        """
        SELECT station_id, response_message, status_code, timestamp
        FROM station_17_logs
        WHERE traycode = ?
        """,
        (traycode,)
    ).fetchall()

    result = []

    for s in stations:
        s_time = parse_ts(s["timestamp"])
        matched_logs = []

        for l in logs:
            l_time = parse_ts(l["timestamp"])
            delta = abs((l_time - s_time).total_seconds())

            if delta <= 30:  # 30 sec window
                matched_logs.append({
                    "station_id": l["station_id"],
                    "message": l["response_message"],
                    "status_code": l["status_code"],
                    "timestamp": l["timestamp"],
                    "delta_sec": delta
                })

        if matched_logs:
            result.append({
                "stationid": s["stationid"],
                "station_timestamp": s["timestamp"],
                "logs": matched_logs
            })

    return result

@app.get("/latest_with_state")
def latest_with_state():
    db = get_db()

    orders = db.execute(
        """
        SELECT o.orderid, o.traycode, o.status
        FROM Ordertable o
        ORDER BY o.id DESC
        LIMIT 50
        """
    ).fetchall()

    result = []

    for o in orders:
        # expected stations from dashboard
        expected = db.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM dashboard
            WHERE orderid = ?
            """,
            (o["orderid"],)
        ).fetchone()["cnt"]

        # reached stations
        reached = db.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM orderdetails
            WHERE orderid = ? AND reachedstatus = 1
            """,
            (o["orderid"],)
        ).fetchone()["cnt"]

        if expected == 0:
            state = "UNKNOWN"
        elif reached >= expected:
            state = "COMPLETED"
        else:
            state = "IN_PROCESS"

        result.append({
            "orderid": o["orderid"],
            "traycode": o["traycode"],
            "status": o["status"],
            "flow_state": state
        })

    return result

@app.post("/order/{orderid}/toggle_open_close")
def toggle_open_close(orderid: str):
    db = get_db()

    db.execute(
        """
        UPDATE Ordertable
        SET status = CASE
            WHEN UPPER(status) = 'OPEN' THEN 'CLOSE'
            ELSE 'OPEN'
        END
        WHERE orderid = ?
        """,
        (orderid,)
    )
    db.commit()

    return {"ok": True}

@app.post("/order/{orderid}/station/{stationid}/toggle_reached")
def toggle_station_reached(orderid: str, stationid: str):
    db = get_db()

    db.execute(
        """
        UPDATE orderdetails
        SET reachedstatus = CASE
            WHEN reachedstatus = 1 THEN 0
            ELSE 1
        END
        WHERE orderid = ? AND stationid = ?
        """,
        (orderid, stationid)
    )
    db.commit()

    return {"ok": True}

@app.post("/order/{orderid}/station/{stationid}/toggle_hold")
def toggle_station_hold(orderid: str, stationid: str):
    db = get_db()

    db.execute(
        """
        UPDATE orderdetails
        SET holdstatus = CASE
            WHEN holdstatus = 1 THEN 0
            ELSE 1
        END
        WHERE orderid = ? AND stationid = ?
        """,
        (orderid, stationid)
    )
    db.commit()

    return {"ok": True}

# ---------------- OPTIMIZED DASHBOARD ENDPOINT ----------------
@app.get("/industrial/monitor")
def industrial_monitor():
    """
    Single-query efficient fetch for the main dashboard.
    Returns: Orders + Flow State + Critical Alerts (from logs)
    """
    db = get_db()
    
    # 1. Get latest 50 orders
    # FIX: Removed 'o.timestamp' as it does not exist in Ordertable
    orders = db.execute(
        """
        SELECT o.orderid, o.traycode, o.status
        FROM Ordertable o
        ORDER BY o.id DESC
        LIMIT 50
        """
    ).fetchall()
    
    # 2. Get recent error logs (last 10 mins) to flag trays
    recent_errors = db.execute(
        """
        SELECT traycode, count(*) as err_count
        FROM station_17_logs
        WHERE response_message LIKE '%Failure%'
        AND timestamp > datetime('now', '-10 minutes')
        GROUP BY traycode
        """
    ).fetchall()
    error_map = {r["traycode"]: r["err_count"] for r in recent_errors}

    result = []
    
    for o in orders:
        # Calculate Flow State
        expected_cnt = db.execute("SELECT COUNT(*) as c FROM dashboard WHERE orderid=?", (o["orderid"],)).fetchone()["c"]
        reached_cnt = db.execute("SELECT COUNT(*) as c FROM orderdetails WHERE orderid=? AND reachedstatus=1", (o["orderid"],)).fetchone()["c"]

        flow = "UNKNOWN"
        if expected_cnt > 0:
            if reached_cnt >= expected_cnt:
                flow = "COMPLETED"
            else:
                flow = "IN_PROCESS"
        
        # Calculate Progress %
        progress = 0
        if expected_cnt > 0:
            progress = int((reached_cnt / expected_cnt) * 100)
            if progress > 100: progress = 100

        result.append({
            "orderid": o["orderid"],
            "traycode": o["traycode"],
            "status": o["status"],
            "flow_state": flow,
            "progress": progress,
            "has_error": error_map.get(o["traycode"], 0) > 0
        })

    return result