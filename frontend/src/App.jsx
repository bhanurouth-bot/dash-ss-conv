import { useEffect, useState } from "react"
import "./index.css"

const API = "http://127.0.0.1:8000"

export default function App() {
  const params = new URLSearchParams(window.location.search)
  const detail = params.get("detail")
  return detail ? <DetailView orderId={detail} /> : <DashboardView />
}

// ---------------- DASHBOARD ----------------
function DashboardView() {
  const [data, setData] = useState([])
  const [filter, setFilter] = useState("")
  const [mode, setMode] = useState("tray") 
  const [lastTick, setLastTick] = useState(Date.now())

  const fetchData = async () => {
    try {
      const res = await fetch(`${API}/industrial/monitor`)
      if (res.ok) {
        setData(await res.json())
        setLastTick(Date.now())
      }
    } catch (e) { console.error("OFFLINE", e) }
  }

  useEffect(() => {
    fetchData()
    const interval = setInterval(fetchData, 3000)
    return () => clearInterval(interval)
  }, [])

  // --- ACTIONS ---
  const toggleStatus = async (e, orderid) => {
    e.stopPropagation() // Prevent opening detail view
    try {
      await fetch(`${API}/order/${orderid}/toggle_open_close`, { method: "POST" })
      fetchData() // Instant refresh
    } catch (err) { console.error("CMD FAILED", err) }
  }

  const filtered = data.filter(item => {
    if (!filter) return true
    const val = mode === "tray" ? item.traycode : item.orderid
    return val?.toLowerCase().includes(filter.toLowerCase())
  })

  const activeCount = data.filter(d => d.flow_state === 'IN_PROCESS').length
  const errCount = data.filter(d => d.has_error).length

  return (
    <>
      <header className="hud-header">
        <div className="title-block">
          <h1>CONVEYOR<span className="text-cyan">OS</span></h1>
          <div className="subtitle">FACILITY AUTOMATION LINK v3.1</div>
        </div>
        <div style={{textAlign: 'right'}}>
          <div className="mono" style={{color: errCount > 0 ? 'var(--red)' : '#444'}}>
            {errCount > 0 ? `? CRITICAL ERRORS: ${errCount}` : "SYSTEM NOMINAL"}
          </div>
          <div className="mono text-cyan" style={{fontSize: '0.8rem'}}>
            TICK: {lastTick}
          </div>
        </div>
      </header>

      <div className="control-bar">
        <button className={`cyber-btn ${mode==='tray'?'active':''}`} onClick={()=>setMode('tray')}>TRAY ID</button>
        <button className={`cyber-btn ${mode==='order'?'active':''}`} onClick={()=>setMode('order')}>ORDER REF</button>
        <input 
          className="cyber-input" 
          placeholder={`SEARCH ${mode}...`}
          value={filter}
          onChange={e => setFilter(e.target.value)} 
        />
      </div>

      <div className="hex-grid">
        {filtered.map(item => (
          <div 
            key={item.orderid}
            className={`cyber-card status-${item.has_error ? 'ISSUE' : item.flow_state}`}
            onClick={() => window.location.href=`/?detail=${item.orderid}`}
          >
            <div className="card-top">
              <div>
                <div className="tray-id">{item.traycode}</div>
                <div className="order-id">ORD :: {item.orderid}</div>
              </div>
              
              <div style={{textAlign:'right'}}>
                <div className={`status-indicator ${item.status==='OPEN'?'active':''}`}>
                  {item.status}
                </div>
                {/* STATUS TOGGLE BUTTON */}
                <button 
                  className="cmd-btn" 
                  style={{marginTop: 5, marginLeft: 0}}
                  onClick={(e) => toggleStatus(e, item.orderid)}
                >
                  SWITCH
                </button>
              </div>
            </div>

            <div className="cyber-progress">
              <div 
                className="cyber-fill" 
                style={{
                  width: `${item.progress}%`,
                  backgroundColor: item.has_error ? 'var(--red)' : (item.flow_state === 'COMPLETED' ? 'var(--green)' : 'var(--cyan)')
                }}
              ></div>
            </div>

            <div className="card-stats">
              <div>
                STATE<br/>
                <span style={{color: '#fff'}}>{item.flow_state}</span>
              </div>
              <div style={{textAlign:'right'}}>
                PROGRESS<br/>
                <span className="stat-val">{item.progress}%</span>
              </div>
            </div>
            
            {item.has_error && (
              <div className="mono text-red blink" style={{marginTop: 15, fontSize: '0.8rem'}}>
                [!] MALFUNCTION DETECTED
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  )
}

// ---------------- DETAIL VIEW ----------------
function DetailView({ orderId }) {
  const [data, setData] = useState(null)

  const load = async () => {
    const pRes = await fetch(`${API}/phase2/path/${orderId}`)
    const oRes = await fetch(`${API}/order/${orderId}`)
    if(pRes.ok && oRes.ok) {
      setData({ path: await pRes.json(), order: await oRes.json() })
    }
  }

  useEffect(() => { load() }, [orderId])

  // --- ACTIONS ---
  const toggleStation = async (stationId) => {
    // Optimistic Update (makes UI feel faster)
    if(confirm(`OVERRIDE: Toggle Station ${stationId} status?`)) {
        await fetch(`${API}/order/${orderId}/station/${stationId}/toggle_reached`, { method: "POST" })
        load() // Refresh data
    }
  }

  if (!data) return <div className="mono" style={{padding:50}}>ESTABLISHING UPLINK...</div>

  const { path, order } = data
  const trayCode = order.order.traycode

  return (
    <div style={{height: '100%', display: 'flex', flexDirection: 'column'}}>
      <div style={{paddingBottom: 20, borderBottom: '1px solid #333', marginBottom: 20}}>
        <button className="cyber-btn" onClick={() => window.location.href='/'}>
          &lt; RETURN TO GRID
        </button>
      </div>

      <div style={{display: 'flex', gap: 40, marginBottom: 40}}>
        <div>
          <div className="mono" style={{color:'#666'}}>TARGET TRAY</div>
          <div style={{fontSize: '3rem', fontWeight: 'bold', color: 'var(--cyan)', lineHeight:1}}>{trayCode}</div>
        </div>
        <div>
          <div className="mono" style={{color:'#666'}}>ORDER REFERENCE</div>
          <div style={{fontSize: '1.5rem', marginTop: 10}}>{orderId}</div>
        </div>
        <div>
          <div className="mono" style={{color:'#666'}}>STATUS</div>
          <div style={{fontSize: '1.5rem', marginTop: 10, color: 'var(--green)'}}>{order.order.status}</div>
        </div>
      </div>

      <h3 className="mono" style={{color: '#888'}}>PATH TELEMETRY [CLICK NODE TO OVERRIDE]</h3>
      
      <div className="timeline-container">
        {path.timeline && path.timeline.map((node, i) => (
          <div 
            key={i} 
            className={`t-node ${node.state === 'MATCHED' ? 'active' : ''}`}
            onClick={() => toggleStation(node.stationid)}
            title="Click to toggle reached status"
          >
            <div className="t-marker"></div>
            {i < path.timeline.length - 1 && <div className="t-line"></div>}
            <div className="mono" style={{fontSize: '0.8rem', color: node.state==='MATCHED'?'#fff':'#444'}}>
              ST-{node.stationid}
            </div>
            {node.timestamp && (
              <div className="mono" style={{fontSize: '0.6rem', color: 'var(--cyan)', marginTop: 5}}>
                {new Date(node.timestamp).toLocaleTimeString([], {hour12:false})}
              </div>
            )}
          </div>
        ))}
      </div>
      
      <div style={{marginTop: 40, border: '1px solid #333', padding: 20, background: 'rgba(0,0,0,0.5)', flex: 1}}>
        <div className="mono" style={{color: '#666', borderBottom: '1px solid #333', paddingBottom: 10, marginBottom: 10}}>
          SYSTEM LOGS
        </div>
        <div className="mono" style={{fontSize: '0.8rem', color: '#888'}}>
          &gt; Operator Override enabled.<br/>
          &gt; Monitoring {trayCode}...<br/>
          {path.timeline.filter(t => t.state==='MATCHED').map(t => (
            <div key={t.stationid}>
              &gt; <span className="text-cyan">STATION {t.stationid}</span> CONFIRMED @ {t.timestamp}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}