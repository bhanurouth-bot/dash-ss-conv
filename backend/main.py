import sqlite3
from pathlib import Path
from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# -------------------- DB PATH --------------------

DB_PATH = Path(__file__).parent / "31-10.db"

# -------------------- DB CONNECTION --------------------

def get_db():
    """
    Safe SQLite connection for FastAPI.
    Uses rollback journal + busy timeout.
    """
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30,
        check_same_thread=False
    )
    conn.row_factory = sqlite3.Row

    # Wait instead of failing when locked
    conn.execute("PRAGMA busy_timeout = 30000;")

    return conn

# -------------------- APP --------------------

app = FastAPI(title="Conveyor Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -------------------- UTILS --------------------

def parse_ts(ts):
    return datetime.fromisoformat(ts)

def table_columns(db, table):
    return [c["name"] for c in db.execute(f"PRAGMA table_info({table})")]

# -------------------- MODELS --------------------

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

def get_expected_path_with_type(db, orderid):
    """
    Returns list of dicts: [{"station": 1, "type": "G"}, ...]
    """
    cols = table_columns(db, "dashboard")

    # 1. Identify Station Column
    station_col = None
    for c in ["stationid", "station_id", "station", "next_station", "to_station"]:
        if c in cols:
            station_col = c
            break
    
    # 2. Identify Type Column (if exists)
    type_col = "type" if "type" in cols else None

    if not station_col:
        return []

    # 3. Build Query
    sel = f"{station_col} AS station"
    if type_col:
        sel += f", {type_col} AS type"
    
    rows = db.execute(
        f"""
        SELECT {sel}
        FROM dashboard
        WHERE orderid = ?
        ORDER BY CAST({station_col} AS INTEGER)
        """,
        (orderid,)
    ).fetchall()

    # 4. Normalize Result
    result = []
    for r in rows:
        # Default to 'M' if type is missing, or infer based on ID if you prefer
        st_type = r["type"] if type_col else ("G" if int(r["station"]) <= 16 else "M")
        result.append({"station": int(r["station"]), "type": st_type})
        
    return result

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

    # Always return results as a LIST
    results = []

    # 1?? Exact orderid match
    rows = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE orderid = ?
        """,
        (value,)
    ).fetchall()

    for r in rows:
        results.append(dict(r))

    # 2?? Traycode match (tray reuse ? MANY orders)
    rows = db.execute(
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE traycode = ?
        ORDER BY id DESC
        """,
        (value,)
    ).fetchall()

    for r in rows:
        d = dict(r)
        if d["orderid"] not in {x["orderid"] for x in results}:
            results.append(d)

    return {
        "results": results
    }





# ---------------- PHASE-2 API ----------------

@app.get("/phase2/path/{orderid}")
def phase2_path(orderid: str):
    db = get_db()

    # 1. Get Expected Path (Planned)
    expected = get_expected_path_with_type(db, orderid)
    expected_ids = [e["station"] for e in expected]

    # 2. Get Actual Path (Visited)
    actual_rows = db.execute(
        """
        SELECT stationid, reachedstatus, timestamp, type
        FROM orderdetails
        WHERE orderid = ?
        ORDER BY CAST(stationid AS INTEGER)
        """,
        (orderid,)
    ).fetchall()

    actual_map = {}
    for r in actual_rows:
        try:
            sid = int(r["stationid"])
            actual_map[sid] = {
                "reached": r["reachedstatus"],
                "timestamp": r["timestamp"],
                "type": r["type"] # Actual type from orderdetails is most accurate
            }
        except:
            continue

    # 3. Get Logs & Traycode (for correlation)
    tray_row = db.execute("SELECT traycode FROM Ordertable WHERE orderid = ?", (orderid,)).fetchone()
    traycode = tray_row["traycode"] if tray_row else None
    
    logs_map = {} # station_id -> [logs]
    if traycode:
        # Fetch all logs for this tray
        all_logs = db.execute(
            "SELECT * FROM station_17_logs WHERE traycode = ? ORDER BY timestamp", 
            (traycode,)
        ).fetchall()
        
        # Correlate logs to stations (Time window: +/- 60 seconds)
        for sid, info in actual_map.items():
            if not info["timestamp"]: continue
            st_time = parse_ts(info["timestamp"])
            
            for log in all_logs:
                try:
                    log_time = parse_ts(log["timestamp"])
                    delta = abs((log_time - st_time).total_seconds())
                    if delta <= 60: # 60s window
                        if sid not in logs_map: logs_map[sid] = []
                        logs_map[sid].append({
                            "message": log["response_message"],
                            "status": log["status_code"],
                            "timestamp": log["timestamp"]
                        })
                except:
                    continue

    # 4. Build Timeline
    # We combine Expected and Actual to show the FULL picture
    
    timeline = []
    
    # Use a set of all involved station IDs to iterate safely
    all_stations = sorted(list(set(expected_ids) | set(actual_map.keys())))
    
    current_station = -1
    for s in all_stations:
        if s in actual_map and actual_map[s]["reached"] == 1:
            current_station = s

    for s in all_stations:
        # Determine State
        state = "PENDING"
        ts = None
        st_type = "M" # Default
        
        # Check Actual
        if s in actual_map:
            act = actual_map[s]
            st_type = act["type"] or st_type
            ts = act["timestamp"]
            if act["reached"] == 1:
                state = "MATCHED"
            elif s in expected_ids and current_station > s:
                state = "SKIPPED"# Was expected but we are past it?
                
        # Fallback to Expected type if not visited yet
        elif s in expected_ids:
            # Find the type in expected list
            match = next((x for x in expected if x["station"] == s), None)
            if match: st_type = match["type"]
        
        timeline.append({
            "stationid": s,
            "type": st_type, # G or M
            "state": state,
            "timestamp": ts,
            "logs": logs_map.get(s, [])
        })

    return {
        "orderid": orderid,
        "traycode": traycode,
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
        JOIN (
          SELECT orderid, MAX(id) AS max_id
          FROM Ordertable
          GROUP BY orderid
        ) x ON o.id = x.max_id
        ORDER BY o.id DESC
        LIMIT 50;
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
    try:
        # 1️⃣ Find latest row for this order
        row = db.execute(
            """
            SELECT id, status
            FROM Ordertable
            WHERE orderid = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (orderid,)
        ).fetchone()

        if not row:
            return {"ok": False, "error": "Order not found"}

        # 2️⃣ Toggle ONLY that row
        db.execute(
            """
            UPDATE Ordertable
            SET status = CASE
                WHEN UPPER(status) = 'OPEN' THEN 'CLOSE'
                ELSE 'OPEN'
            END
            WHERE id = ?
            """,
            (row["id"],)
        )

        db.commit()
    finally:
        db.close()

    return {"ok": True}



@app.post("/order/{orderid}/station/{stationid}/toggle_reached")
def toggle_station_reached(orderid: str, stationid: str):
    db = get_db()
    try:
        row = db.execute(
            """
            SELECT id, reachedstatus
            FROM orderdetails
            WHERE orderid = ? AND stationid = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (orderid, stationid)
        ).fetchone()

        if not row:
            return {"ok": False, "error": "Station not found"}

        db.execute(
            """
            UPDATE orderdetails
            SET reachedstatus = CASE
                WHEN reachedstatus = 1 THEN 0
                ELSE 1
            END
            WHERE id = ?
            """,
            (row["id"],)
        )

        db.commit()
    finally:
        db.close()

    return {"ok": True}



# ---------------- OPTIMIZED DASHBOARD ENDPOINT ----------------
@app.get("/industrial/monitor")
def industrial_monitor():
    """
    Optimized dashboard endpoint.
    - Always shows latest tray activity on top
    - One row per order (tray reuse safe)
    - Low DB load
    """
    db = get_db()

    # 1️⃣ Fetch latest row per order, ordered by recency (LOW LOAD)
    orders = db.execute(
        """
        SELECT o.orderid, o.traycode, o.status, o.id
        FROM Ordertable o
        JOIN (
            SELECT orderid, MAX(id) AS max_id
            FROM Ordertable
            GROUP BY orderid
        ) latest ON o.id = latest.max_id
        ORDER BY o.id DESC
        LIMIT 50
        """
    ).fetchall()

    # 2️⃣ Recent failures (tray-level, last 10 minutes only)
    recent_errors = db.execute(
        """
        SELECT traycode, COUNT(*) AS err_count
        FROM station_17_logs
        WHERE response_message LIKE '%Failure%'
          AND timestamp > datetime('now', '-10 minutes')
        GROUP BY traycode
        """
    ).fetchall()

    error_map = {r["traycode"]: r["err_count"] for r in recent_errors}

    result = []

    for o in orders:
        orderid = o["orderid"]

        # 3️⃣ Expected stations (planned)
        expected_cnt = db.execute(
            "SELECT COUNT(*) FROM dashboard WHERE orderid = ?",
            (orderid,)
        ).fetchone()[0]

        # 4️⃣ Reached stations (actual)
        reached_cnt = db.execute(
            """
            SELECT COUNT(*)
            FROM orderdetails
            WHERE orderid = ? AND reachedstatus = 1
            """,
            (orderid,)
        ).fetchone()[0]

        # 5️⃣ Flow state (ISSUE-3 FIX INCLUDED)
        if expected_cnt > 0:
            flow_state = "COMPLETED" if reached_cnt >= expected_cnt else "IN_PROCESS"
        else:
            flow_state = "IN_PROCESS" if reached_cnt > 0 else "UNKNOWN"

        # 6️⃣ Progress calculation (safe + visible)
        if expected_cnt > 0:
            progress = int((reached_cnt / expected_cnt) * 100)
            if progress > 100:
                progress = 100
        else:
            progress = 10 if reached_cnt > 0 else 0

        result.append({
            "orderid": orderid,
            "traycode": o["traycode"],
            "status": o["status"],
            "flow_state": flow_state,
            "progress": progress,
            "has_error": error_map.get(o["traycode"], 0) > 0
        })

    return result

@app.get("/events/poll")
def poll_events(
    last_order_id: int = 0,
    last_log_id: int = 0
):
    db = get_db()
    events = []

    # 1️⃣ New tray assignments
    new_orders = db.execute(
        """
        SELECT id, traycode, orderid
        FROM Ordertable
        WHERE id > ?
        ORDER BY id ASC
        """,
        (last_order_id,)
    ).fetchall()

    for r in new_orders:
        events.append({
            "type": "TRAY_ASSIGNED",
            "message": f"TRAY {r['traycode']} assigned to ORDER {r['orderid']}",
            "order_id": r["id"]
        })

    # 2️⃣ Filtered failure notifications (STRICT RULES)
    new_failures = db.execute(
        """
        SELECT id, traycode, response_message
        FROM station_17_logs
        WHERE id > ?
          AND response_message LIKE '%Failure%'
        ORDER BY id ASC
        """,
        (last_log_id,)
    ).fetchall()

    for r in new_failures:
        msg = r["response_message"] or ""

        # ❌ RULE 1: Skip TRAY NOT FOUND noise
        if "TRAY NOT FOUND" in msg.upper():
            continue

        # ✅ RULE 2: Only allow dynamic Rack Group failures
        # Expected format: "Tray is not moved from 22C Rack Group"
        rack_group = None
        if "TRAY IS NOT MOVED FROM" in msg.upper() and "RACK GROUP" in msg.upper():
            try:
                rack_group = msg.split("from", 1)[1].strip()
            except:
                rack_group = None

        # If rack group is missing, DO NOT notify
        if not rack_group:
            continue

        events.append({
            "type": "TRAY_SKIPPED",
            "message": f"TRAY {r['traycode']} skipped at {rack_group}",
            "log_id": r["id"]
        })

    return {
        "events": events,
        "latest_order_id": new_orders[-1]["id"] if new_orders else last_order_id,
        "latest_log_id": new_failures[-1]["id"] if new_failures else last_log_id
    }


