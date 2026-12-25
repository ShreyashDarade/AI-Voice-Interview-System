import { Video, VideoOff } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router'
import { Button, Mark, Note, useTitle } from '../ui'
import './candidate.css'
import { cameraProblem, Stills } from './media'

/** Opened on the candidate's phone from a QR code. Sends a picture every 1.5 s; nothing is recorded on the phone. */
export default function SideCamera() {
  useTitle('Second camera')
  const session = encodeURIComponent(useParams().session ?? '')
  const token = useRef(location.hash.slice(1))
  const video = useRef<HTMLVideoElement>(null)
  const [state, setState] = useState<'idle' | 'on' | 'reconnecting' | 'busy' | 'elsewhere' | 'over' | 'invalid'>('idle')
  const [problem, setProblem] = useState('')
  const stop = useRef<() => void>(() => undefined)
  const starting = useRef(false)
  useEffect(() => () => stop.current(), [])

  const start = async () => {
    // two quick taps must not open two connections, which would then replace each other
    if (starting.current) return
    starting.current = true
    setProblem('')
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 } }, audio: false })
    } catch (e) { starting.current = false; return setProblem(cameraProblem(e)) }
    video.current!.srcObject = stream
    const lock = await navigator.wakeLock?.request('screen').catch(() => null)
    const stills = new Stills(stream, 720, 0.65)
    let ws: WebSocket, done = false, n = 0
    const connect = () => {
      if (done) return
      const url = new URL(`/ws/side-camera/${session}/`, location.href)
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      ws = new WebSocket(url, ['proctor.v2', token.current])
      ws.onopen = () => setState('on')
      ws.onclose = (e) => {
        if (done) return
        // the codes of proctoring/side_camera.py: ended, replaced, bad or unknown link, and no room just now
        if (e.code === 1000 || e.code === 4010) { setState('over'); stop.current() }
        else if (e.code === 4009) { setState('elsewhere'); stop.current() }
        else if (e.code === 4001 || e.code === 4004) { setState('invalid'); stop.current() }
        else if (e.code === 4429) { setState('busy'); setTimeout(connect, 10_000) }
        else { setState('reconnecting'); setTimeout(connect, 2000) }
      }
    }
    connect()
    const id = setInterval(() => void (async () => {
      if (ws.readyState !== WebSocket.OPEN || ws.bufferedAmount > 200_000) return
      const blob = await stills.grab(280_000)
      if (!blob) return
      const head = new DataView(new ArrayBuffer(13))
      head.setUint8(0, 2)
      head.setUint32(1, ++n)
      head.setFloat64(5, Date.now() / 1000)
      ws.send(new Blob([head, blob]))
    })(), 1500)
    stop.current = () => { done = true; clearInterval(id); stills.stop(); stream.getTracks().forEach((t) => t.stop()); void lock?.release(); ws.close(1000) }
    starting.current = false
  }

  return (
    <div className="cand">
      <header className="cand-head"><Mark /><span>Second camera</span></header>
      <main id="main" className="cand-main side-cam">
        <h1>{state === 'over' ? 'The interview is over' : state === 'elsewhere' ? 'The camera is open in another tab' : state === 'invalid' ? 'This link is not valid any more' : 'Film your desk from the side'}</h1>
        <p className="lead">{state === 'over' ? 'You can put your phone away.' : state === 'elsewhere' ? 'Carry on there and close this tab, or use the camera here instead.' : state === 'invalid' ? 'Scan the code on your computer again.' : 'Stand the phone an arm’s length away so that it sees you, your hands and your screen. Plug it in if you can, and keep this page open.'}</p>
        <video ref={video} autoPlay muted playsInline hidden={state !== 'on' && state !== 'reconnecting' && state !== 'busy'} aria-label="What the phone sees" />
        {problem && <Note tone="bad">{problem}</Note>}
        {state === 'idle' && <Button kind="ink" size="l" onClick={() => void start()}><Video size={20} aria-hidden />Start the camera</Button>}
        {state === 'elsewhere' && <Button size="l" onClick={() => void start()}><Video size={20} aria-hidden />Use the camera here</Button>}
        {state === 'busy' && <Note tone="warn">The server is busy. This page keeps trying by itself.</Note>}
        {state === 'on' && <Note tone="good">Connected. Carry on at your computer.</Note>}
        {state === 'reconnecting' && <Note tone="warn"><VideoOff size={16} aria-hidden style={{ display: 'inline' }} /> Reconnecting</Note>}
      </main>
    </div>
  )
}
