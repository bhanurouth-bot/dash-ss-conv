import { useEffect, useState, useRef } from "react"
import "./index.css"

const API = "http://127.0.0.1:8000"

/* ---------------- ROOT APP ---------------- */
export default function App() {
  const params = new URLSearchParams(window.location.search)
  const detail = params.get("detail")
  return detail ? <DetailView orderId={detail} /> : <DashboardView />
}

/* ---------------- DASHBOARD ---------------- */
function DashboardView() {
  const [data, setData] = useState([])
  const [filter, setFilter] = useState("")
  const [mode, setMode] = useState("tray")
  const [lastTick, setLastTick] = useState(Date.now())

  /* -------- NOTIFICATIONS -------- */
  const [notifications, setNotifications] = useState([])
  const [notifFilter, setNotifFilter] = useState("")
  const lastOrderId = useRef(0)
  const lastLogId = useRef(0)

  /* -------- DASHBOARD DATA -------- */
  const fetchData = async () => {
    try {
      const res = await fetch(`${API}/industrial/monitor`)
      if (res.ok) {
        setData(await res.json())
        setLastTick(Date.now())
      }
    } catch (e) {
      console.error("OFFLINE", e)
    }
  }

  /* -------- NOTIFICATION POLLER -------- */
  const pollNotifications = async () => {
    try {
      const res = await fetch(
        `${API}/events/poll?last_order_id=${lastOrderId.current}&last_log_id=${lastLogId.current}`
      )
      if (!res.ok) return

      const json = await res.json()

      if (json.events.length > 0) {
        setNotifications(prev => [
          ...json.events.map(e => ({
            ...e,
            time: new Date().toLocaleTimeString()
          })),
          ...prev
        ])
      }

      lastOrderId.current = json.latest_order_id
      lastLogId.current = json.latest_log_id
    } catch (e) {
      console.error("NOTIFY FAIL", e)
    }
  }

  useEffect(() => {
    fetchData()
    pollNotifications()

    const dashInt = setInterval(fetchData, 3000)
    const notifInt = setInterval(pollNotifications, 4000)

    return () => {
      clearInterval(dashInt)
      clearInterval(notifInt)
    }
  }, [])

  /* -------- ACTIONS -------- */
  const toggleStatus = async (e, orderid) => {
    e.stopPropagation()
    await fetch(`${API}/order/${orderid}/toggle_open_close`, { method: "POST" })
    fetchData()
  }

  /* -------- FILTERED DASHBOARD -------- */
  const filtered = data.filter(item => {
    if (!filter) return true
    const val = mode === "tray" ? item.traycode : item.orderid
    return val?.toLowerCase().includes(filter.toLowerCase())
  })

  /* -------- FILTERED NOTIFICATIONS -------- */
  const filteredNotifications = notifications.filter(n =>
    notifFilter ? n.message.includes(notifFilter) : true
  )

  return (
    <>
      {/* HEADER */}
      <header className="hud-header">
        <div>
          <h1>CONVEYOR<span className="text-cyan">OS</span></h1>
          <div className="subtitle">LIVE TRAY MONITOR</div>
        </div>
        <div className="mono text-cyan">TICK {lastTick}</div>
      </header>

      {/* SEARCH BAR */}
      <div className="control-bar">
        <button className={`cyber-btn ${mode==="tray"?"active":""}`} onClick={()=>setMode("tray")}>TRAY</button>
        <button className={`cyber-btn ${mode==="order"?"active":""}`} onClick={()=>setMode("order")}>ORDER</button>
        <input
          className="cyber-input"
          placeholder={`SEARCH ${mode}`}
          value={filter}
          onChange={e => setFilter(e.target.value)}
        />
      </div>

      {/* DASHBOARD + NOTIFICATIONS */}
      <div style={{ display: "grid", gridTemplateColumns: "3fr 1fr", gap: 20 }}>

        {/* DASHBOARD GRID */}
        <div className="hex-grid">
          {filtered.map(item => (
            <div
              key={item.orderid}
              className={`cyber-card status-${item.has_error ? "ISSUE" : item.flow_state}`}
              onClick={() => window.location.href = `/?detail=${item.orderid}`}
            >
              <div className="card-top">
                <div>
                  <div className="tray-id">{item.traycode}</div>
                  <div className="order-id">ORD {item.orderid}</div>
                </div>
                <div>
                  <div className={`status-indicator ${item.status==="OPEN"?"active":""}`}>
                    {item.status}
                  </div>
                  <button className="cmd-btn" onClick={e => toggleStatus(e, item.orderid)}>
                    SWITCH
                  </button>
                </div>
              </div>

              <div className="cyber-progress">
                <div
                  className="cyber-fill"
                  style={{ width: `${item.progress}%` }}
                />
              </div>

              <div className="card-stats">
                <div>STATE<br/>{item.flow_state}</div>
                <div>PROGRESS<br/><span className="stat-val">{item.progress}%</span></div>
              </div>

              {item.has_error && (
                <div className="mono text-red blink">CRITICAL FAILURE</div>
              )}
            </div>
          ))}
        </div>

        {/* NOTIFICATION PANEL */}
        <div className="glass-panel" style={{ maxHeight: "80vh", overflowY: "auto" }}>
          <div className="mono text-cyan" style={{ marginBottom: 10 }}>
            NOTIFICATIONS
          </div>

          <input
            className="cyber-input"
            placeholder="FILTER BY ORDER / TRAY"
            value={notifFilter}
            onChange={e => setNotifFilter(e.target.value)}
            style={{ width: "100%", marginBottom: 10 }}
          />

          {filteredNotifications.length === 0 && (
            <div className="mono" style={{ color: "#444" }}>
              NO EVENTS
            </div>
          )}

          {filteredNotifications.map((n, i) => (
            <div
              key={i}
              className="mono"
              style={{
                marginBottom: 10,
                color: n.type === "TRAY_SKIPPED" ? "var(--red)" : "var(--cyan)"
              }}
            >
              [{n.time}] {n.message}
            </div>
          ))}
        </div>
      </div>
    </>
  )
}

/* ---------------- DETAIL VIEW (UNCHANGED) ---------------- */
function DetailView({ orderId }) {
  const [data, setData] = useState(null)
  const [selectedStation, setSelectedStation] = useState(null)
  const [loading, setLoading] = useState(false)

  const load = async () => {
    const res = await fetch(`${API}/phase2/path/${orderId}`)
    if (res.ok) {
      setData(await res.json())
      setSelectedStation(null)
    }
  }

  useEffect(() => {
    load()
  }, [orderId])

  const apiCall = async (url) => {
    console.log("API CALL:", url)
    setLoading(true)
    try {
      const res = await fetch(url, { method: "POST" })
      console.log("API RESPONSE:", res.status)
      await load()
    } catch (e) {
      console.error("API ERROR", e)
    }
    setLoading(false)
  }

  if (!data) {
    return <div className="mono">LOADING TRAY DETAILS...</div>
  }

  return (
    <div style={{ display: "flex", gap: 40, pointerEvents: "auto" }}>
      {/* LEFT: TIMELINE */}
      <div style={{ flex: 3 }}>
        <button
          className="cyber-btn"
          type="button"
          style={{ pointerEvents: "auto" }}
          onClick={(e) => {
            e.stopPropagation()
            window.location.href = "/"
          }}
        >
          RETURN TO DASHBOARD
        </button>

        <h3 className="mono" style={{ marginTop: 20 }}>
          TRAY {data.traycode} · ORDER {data.orderid}
        </h3>

        <div className="timeline-container">
          {data.timeline.map((node, idx) => (
            <div
              key={idx}
              className={`t-node type-${node.type} ${
                node.state === "MATCHED" ? "active" : ""
              }`}
              onClick={() => setSelectedStation(node)}
              style={{
                cursor: "pointer",
                border:
                  selectedStation?.stationid === node.stationid
                    ? "1px solid var(--cyan)"
                    : "none"
              }}
            >
              <div className="node-type-label">{node.type}</div>
              <div className="t-marker"></div>
              {idx < data.timeline.length - 1 && <div className="t-line"></div>}
              <div className="mono">ST-{node.stationid}</div>
            </div>
          ))}
        </div>
      </div>

      {/* RIGHT: CONTROL PANEL */}
      <div
        className="glass-panel"
        style={{ flex: 1, pointerEvents: "auto", zIndex: 10 }}
      >
        <div className="mono text-cyan">CONTROL PANEL</div>

        <button
          className="cyber-btn"
          type="button"
          style={{ marginTop: 15, pointerEvents: "auto" }}
          disabled={loading}
          onClick={(e) => {
            e.stopPropagation()
            apiCall(`${API}/order/${orderId}/toggle_open_close`)
          }}
        >
          TOGGLE OPEN / CLOSE
        </button>

        <button
          className="cyber-btn"
          type="button"
          style={{ marginTop: 10, pointerEvents: "auto" }}
          disabled={loading}
          onClick={(e) => {
            e.stopPropagation()
            if (!data.timeline.length) return
            const lastStation =
              data.timeline[data.timeline.length - 1].stationid
            apiCall(
              `${API}/order/${orderId}/station/${lastStation}/toggle_reached`
            )
          }}
        >
          TOGGLE IN_PROCESS / COMPLETED
        </button>

        <hr style={{ margin: "20px 0", borderColor: "#333" }} />

        {selectedStation ? (
          <>
            <div className="mono">
              SELECTED STATION: {selectedStation.stationid}
            </div>

            <button
              className="cyber-btn"
              type="button"
              style={{ marginTop: 10, pointerEvents: "auto" }}
              disabled={loading}
              onClick={(e) => {
                e.stopPropagation()
                apiCall(
                  `${API}/order/${orderId}/station/${selectedStation.stationid}/toggle_reached`
                )
              }}
            >
              TOGGLE REACHED
            </button>

            <button
              className="cyber-btn"
              type="button"
              style={{ marginTop: 10, pointerEvents: "auto" }}
              disabled={loading}
              onClick={(e) => {
                e.stopPropagation()
                apiCall(
                  `${API}/order/${orderId}/station/${selectedStation.stationid}/toggle_hold`
                )
              }}
            >
              TOGGLE HOLD
            </button>
          </>
        ) : (
          <div className="mono" style={{ color: "#666", marginTop: 20 }}>
            SELECT A STATION TO CONTROL
          </div>
        )}
      </div>
    </div>
  )
}


