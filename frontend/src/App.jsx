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
  const [selectedLogs, setSelectedLogs] = useState([]) // To show logs for clicked station

  const load = async () => {
    try {
      // Now phase2_path returns EVERYTHING we need (logs included)
      const res = await fetch(`${API}/phase2/path/${orderId}`)
      if(res.ok) {
        const json = await res.json()
        setData(json)
        // Default: show all logs
        const allLogs = json.timeline.flatMap(t => t.logs.map(l => ({...l, station: t.stationid})))
        setSelectedLogs(allLogs)
      }
    } catch(e) { console.error(e) }
  }

  useEffect(() => { load() }, [orderId])

  const toggleStation = async (stationId) => {
    if(confirm(`OVERRIDE: Toggle Station ${stationId}?`)) {
        await fetch(`${API}/order/${orderId}/station/${stationId}/toggle_reached`, { method: "POST" })
        load()
    }
  }

  const handleNodeClick = (node) => {
    // 1. Toggle override logic
    // toggleStation(node.stationid) <--- Optional: enable this if you want click-to-toggle
    
    // 2. Filter logs for this station
    if (node.logs && node.logs.length > 0) {
        setSelectedLogs(node.logs.map(l => ({...l, station: node.stationid})))
    } else {
        // If no logs, maybe show empty or reset? Let's show empty warning
        setSelectedLogs([]) 
    }
  }

  if (!data) return <div className="mono" style={{padding:50}}>ESTABLISHING UPLINK...</div>

  return (
    <div style={{height: '100%', display: 'flex', flexDirection: 'column'}}>
      {/* HEADER */}
      <div style={{paddingBottom: 20, borderBottom: '1px solid #333', marginBottom: 20}}>
        <button className="cyber-btn" onClick={() => window.location.href='/'}>
          &lt; RETURN TO GRID
        </button>
      </div>

      <div style={{display: 'flex', gap: 40, marginBottom: 40}}>
        <div>
          <div className="mono" style={{color:'#666'}}>TARGET TRAY</div>
          <div style={{fontSize: '3rem', fontWeight: 'bold', color: 'var(--cyan)', lineHeight:1}}>
            {data.traycode || "N/A"}
          </div>
        </div>
        <div>
           {/* Add Legend for G/M */}
           <div className="mono" style={{fontSize:'0.7rem', color:'#666', marginBottom:5}}>LEGEND</div>
           <div style={{display:'flex', gap:10, fontSize:'0.8rem'}}>
             <span style={{color:'var(--amber)'}}>¦ GROUND</span>
             <span style={{color:'var(--cyan)'}}>? MEZZANINE</span>
           </div>
        </div>
      </div>

      {/* TIMELINE */}
      <h3 className="mono" style={{color: '#888'}}>PATH TELEMETRY</h3>
      <div className="timeline-container">
        {data.timeline && data.timeline.map((node, i) => (
          <div 
            key={i} 
            className={`t-node type-${node.type} ${node.state === 'MATCHED' ? 'active' : ''}`}
            onClick={() => handleNodeClick(node)}
            title={`Station ${node.stationid} (${node.type})`}
          >
            <div className="node-type-label">{node.type}</div>
            <div className="t-marker"></div>
            {i < data.timeline.length - 1 && <div className="t-line"></div>}
            
            <div className="mono" style={{fontSize: '0.8rem', color: node.state==='MATCHED'?'#fff':'#444'}}>
              ST-{node.stationid}
            </div>
            
            {/* Show little dot if logs exist */}
            {node.logs && node.logs.length > 0 && (
                <div style={{width:6, height:6, background:'var(--red)', borderRadius:'50%', margin:'5px auto'}}></div>
            )}
          </div>
        ))}
      </div>
      
      {/* LOGS PANEL */}
      <div style={{marginTop: 40, border: '1px solid #333', padding: 20, background: 'rgba(0,0,0,0.5)', flex: 1, overflowY:'auto'}}>
        <div className="mono" style={{color: '#666', borderBottom: '1px solid #333', paddingBottom: 10, marginBottom: 10}}>
          SYSTEM LOGS
        </div>
        <div className="mono" style={{fontSize: '0.85rem'}}>
          {selectedLogs.length === 0 ? (
             <div style={{color:'#444'}}>&gt; NO LOGS FOUND FOR SELECTION</div>
          ) : (
             selectedLogs.map((log, idx) => (
               <div key={idx} style={{marginBottom: 8, color: log.message.includes("Failure") ? 'var(--red)' : '#888'}}>
                 <span style={{color:'#555'}}>[{new Date(log.timestamp).toLocaleTimeString()}]</span>
                 {' '}
                 <span style={{color: 'var(--cyan)'}}>ST-{log.station || "??"}</span>
                 {' '}
                 &gt; {log.message}
               </div>
             ))
          )}
        </div>
      </div>
    </div>
  )
}