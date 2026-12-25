import { useCallback, useEffect, useState } from 'react'
import { Button, Loading, Note } from '../ui'
import type { Credentials } from './connection'
import { IdCheck } from './IdCheck'
import { cameraProblem, openCamera } from './media'

/** Opens the camera for the ID check and closes it again. */
export function IdStep({ cred, onDone }: { cred: Credentials; onDone: () => void }) {
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [problem, setProblem] = useState('')
  const [round, setRound] = useState(0)
  useEffect(() => {
    let mine: MediaStream | null = null, gone = false
    openCamera().then((s) => { if (gone) s.getTracks().forEach((t) => t.stop()); else { mine = s; setStream(s); setProblem('') } }, (e) => !gone && setProblem(cameraProblem(e)))
    return () => { gone = true; mine?.getTracks().forEach((t) => t.stop()) }
  }, [round])
  const again = useCallback(() => setRound((n) => n + 1), [])
  if (problem) return <><h1>We need your camera</h1><Note tone="bad">{problem}</Note><div className="actions"><Button kind="ink" onClick={again}>Try again</Button></div></>
  return stream ? <IdCheck stream={stream} cred={cred} onDone={onDone} /> : <Loading label="Opening your camera" />
}
