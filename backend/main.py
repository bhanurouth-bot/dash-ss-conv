import datetime
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import MySQLdb
from MySQLdb.cursors import DictCursor
from dbutils.pooled_db import PooledDB

# from backend.db import get_db

mysql_pool = PooledDB(
    creator=MySQLdb,
    maxconnections=8,
    mincached=2,
    maxcached=4,
    blocking=True,
    host="192.168.1.113",
    user="dashboard",
    passwd="12345",
    db="flask_app",
    charset="utf8mb4",
    cursorclass=MySQLdb.cursors.DictCursor,
    # autocommit=True
)

def get_db():
    """
    Returns a pooled MySQL connection.
    Caller does NOT close it manually.
    """
    return mysql_pool.connection()

def db_execute(db, query, params=None):
    cur = db.cursor(MySQLdb.cursors.DictCursor)
    cur.execute(query, params or ())
    return cur


def db_fetchone(db, query, params=None):
    cur = db_execute(db, query, params)
    row = cur.fetchone()
    cur.close()
    return row

def db_fetchall(db, query, params=None):
    cur = db_execute(db, query, params)
    rows = cur.fetchall()
    cur.close()
    return rows

def db_exec(db, query, params=None):
    cur = db_execute(db, query, params)
    cur.close()


# -------------------- APP --------------------

app = FastAPI(title="Conveyor Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health():
    return {"status": "ok"}

# -------------------- UTILS --------------------


def parse_ts(ts):
    if isinstance(ts, datetime.datetime):
        return ts
    return datetime.datetime.fromisoformat(ts)

def table_columns(db, table):
    rows = db_fetchall(
        db,
        """
        SELECT COLUMN_NAME AS name
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        """,
        (table,)
    )
    return [r["name"] for r in rows]



# -------------------- MODELS --------------------

class DevLogin(BaseModel):
    mode: str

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

def require_admin(role):
    if role != "admin":
        raise HTTPException(403, "Admin only")

def log_action(db, orderid, action, role, reason, stationid=None):
    db_exec(
        db,
        """
        INSERT INTO user_activity
        (orderid, action, stationid, role, reason, timestamp)
        VALUES (%s, %s, %s, %s, %s, NOW())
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
    
    rows = db_fetchall(db,
        f"""
        SELECT {sel}
        FROM dashboard
        WHERE orderid = %s
        ORDER BY CAST({station_col} AS INTEGER)
        """,
        (orderid,)
    )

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

    order = db_fetchone(
        db,
        "SELECT orderid, traycode, status FROM Ordertable WHERE orderid = %s",
        (orderid,)
    )
    if not order:
        raise HTTPException(404)

    stations = db_fetchall(
        db,
        """
        SELECT stationid, reachedstatus, holdstatus, type, timestamp
        FROM orderdetails
        WHERE orderid = %s
        ORDER BY CAST(stationid AS UNSIGNED)
        """,
        (orderid,)
    )

    return {"order": order, "stations": stations}

@app.get("/search/{value}")
def search(value: str):
    db = get_db()
    results = []

    rows = db_fetchall(
        db,
        "SELECT orderid, traycode, status FROM Ordertable WHERE orderid = %s",
        (value,)
    )
    results.extend(rows)

    rows = db_fetchall(
        db,
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        WHERE traycode = %s
        ORDER BY id DESC
        """,
        (value,)
    )

    seen = {r["orderid"] for r in results}
    for r in rows:
        if r["orderid"] not in seen:
            results.append(r)

    return {"results": results}





# ---------------- PHASE-2 API ----------------

@app.get("/phase2/path/{orderid}")
def phase2_path(orderid: str):
    db = get_db()

    rows = db_fetchall(
        db,
        """
        SELECT
            od.stationid AS station_id,
            od.reachedstatus AS reached,
            od.holdstatus AS hold,
            od.timestamp AS reached_ts,
            MAX(sl.timestamp) AS last_seen_ts
        FROM orderdetails od
        LEFT JOIN station_17_logs sl
            ON sl.station_id = od.stationid
           AND sl.traycode = (
                SELECT traycode
                FROM Ordertable
                WHERE orderid = od.orderid
           )
        WHERE od.orderid = %s
        GROUP BY
            od.stationid,
            od.reachedstatus,
            od.holdstatus,
            od.timestamp
        ORDER BY od.timestamp
        """,
        (orderid,)
    )

    return {
        "orderid": orderid,
        "stations": [
            {
                "stationId": r["station_id"],
                "reached": bool(r["reached"]),
                "hold": bool(r["hold"]),
                "reachedTs": r["reached_ts"].isoformat() if r["reached_ts"] else None,
                "lastSeenTs": r["last_seen_ts"].isoformat() if r["last_seen_ts"] else None,
            }
            for r in rows
        ]
    }


# ---------------- HISTORY ----------------
@app.get("/latest")
def latest_trays():
    db = get_db()
    rows = db_fetchall(db,
        """
        SELECT orderid, traycode, status
        FROM Ordertable
        ORDER BY id DESC
        LIMIT 20
        """
    ) 

    return [dict(r) for r in rows]


@app.get("/tray/{traycode}/history")
def tray_history(traycode: str):
    db = get_db()
    rows = db_fetchall(db,
        """
        SELECT orderid, status
        FROM Ordertable
        WHERE traycode = %s
        ORDER BY id DESC
        """,
        (traycode,)
    ) 

    return [dict(r) for r in rows]

@app.get("/logs/correlated/{orderid}")
def correlated_logs(orderid: str):
    db = get_db()

    # Get traycode
    order = db_fetchone(
    db,
    "SELECT traycode FROM Ordertable WHERE orderid = %s",
    (orderid,)
)

    traycode = order["traycode"]


    # Get station reach times
    stations = db_fetchall(db,
        """
        SELECT stationid, timestamp
        FROM orderdetails
        WHERE orderid = %s AND timestamp IS NOT NULL
        """,
        (orderid,)
    ) 

    # Get logs for tray
    logs = db_fetchall(db,
        """
        SELECT station_id, response_message, status_code, timestamp
        FROM station_17_logs
        WHERE traycode = %s
        """,
        (traycode,)
    ) 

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

    orders = db_fetchall(db,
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
    )

    result = []

    for o in orders:
        # expected stations from dashboard
        expected = db_fetchall(db,
            """
            SELECT COUNT(*) AS cnt
            FROM dashboard
            WHERE orderid = %s
            """,
            (o["orderid"],)
        )["cnt"]

        # reached stations
        reached = db_fetchall(db,
            """
            SELECT COUNT(*) AS cnt
            FROM orderdetails
            WHERE orderid = %s AND reachedstatus = 1
            """,
            (o["orderid"],)
        )["cnt"]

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

    row = db_fetchone(
        db,
        """
        SELECT id, status
        FROM Ordertable
        WHERE orderid = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (orderid,)
    )
    if not row:
        raise HTTPException(404)

    db_exec(
        db,
        """
        UPDATE Ordertable
        SET status = CASE
            WHEN UPPER(status) = 'OPEN' THEN 'CLOSE'
            ELSE 'OPEN'
        END
        WHERE id = %s
        """,
        (row["id"],)
    )

    return {"ok": True}


@app.post("/order/{orderid}/station/{stationid}/toggle_reached")
def toggle_station_reached(orderid: str, stationid: str):
    db = get_db()

    row = db_fetchone(
        db,
        """
        SELECT id, reachedstatus
        FROM orderdetails
        WHERE orderid = %s AND stationid = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (orderid, stationid)
    )
    if not row:
        raise HTTPException(404)

    db_exec(
        db,
        """
        UPDATE orderdetails
        SET reachedstatus = NOT reachedstatus
        WHERE id = %s
        """,
        (row["id"],)
    )

    return {"ok": True}


@app.post("/order/{orderid}/station/{stationid}/toggle_hold")
def toggle_station_hold(orderid: str, stationid: str):
    db = get_db()

    row = db_fetchone(
        db,
        """
        SELECT id, holdstatus
        FROM orderdetails
        WHERE orderid = %s AND stationid = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (orderid, stationid)
    )
    if not row:
        raise HTTPException(404)

    db_exec(
        db,
        """
        UPDATE orderdetails
        SET holdstatus = NOT holdstatus
        WHERE id = %s
        """,
        (row["id"],)
    )

    return {"ok": True}


# ---------------- OPTIMIZED DASHBOARD ENDPOINT ----------------
@app.get("/industrial/monitor")
def industrial_monitor():
    db = get_db()

    orders = db_fetchall(
        db,
        """
        SELECT o.orderid, o.traycode, o.status, o.id
        FROM Ordertable o
        JOIN (
            SELECT orderid, MAX(id) max_id
            FROM Ordertable
            GROUP BY orderid
        ) x ON o.id = x.max_id
        ORDER BY o.id DESC
        LIMIT 50
        """
    )

    errors = db_fetchall(
        db,
        """
        SELECT traycode, COUNT(*) cnt
        FROM station_17_logs
        WHERE response_message LIKE '%%Failure%%'
          AND timestamp > NOW() - INTERVAL 10 MINUTE
        GROUP BY traycode
        """
    )

    err_map = {r["traycode"]: r["cnt"] for r in errors}

    result = []
    for o in orders:
        expected = db_fetchone(
            db,
            "SELECT COUNT(*) cnt FROM dashboard WHERE orderid = %s",
            (o["orderid"],)
        )["cnt"]

        reached = db_fetchone(
            db,
            "SELECT COUNT(*) cnt FROM orderdetails WHERE orderid = %s AND reachedstatus = 1",
            (o["orderid"],)
        )["cnt"]

        state = "COMPLETED" if expected and reached >= expected else "IN_PROCESS"
        progress = int((reached / expected) * 100) if expected else 0

        result.append({
            "orderid": o["orderid"],
            "traycode": o["traycode"],
            "status": o["status"],
            "flow_state": state,
            "progress": min(progress, 100),
            "has_error": err_map.get(o["traycode"], 0) > 0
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
    new_orders = db_fetchall(
        db,
        """
        SELECT id, traycode, orderid
        FROM Ordertable
        WHERE id > %s
        ORDER BY id ASC
        """,
        (last_order_id,)
    ) 

    for r in new_orders:
        events.append({
            "type": "TRAY_ASSIGNED",
            "message": f"TRAY {r['traycode']} assigned to ORDER {r['orderid']}",
            "order_id": r["id"]
        })

    # 2️⃣ Filtered failure notifications (STRICT RULES)
    new_failures = db_fetchall(
        db,
        """
        SELECT id, traycode, response_message, timestamp
        FROM station_17_logs
        WHERE id > %s
          AND response_message LIKE '%%Failure%%'
        ORDER BY id ASC
        """,
        (last_log_id,)
    )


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


