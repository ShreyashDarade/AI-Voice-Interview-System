import { IdCard, RotateCcw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { Button, Note, useAction } from '../ui'
import type { Credentials } from './connection'
import { Stills } from './media'

const PROBLEMS: Record<string, string> = {
  no_face_on_document: 'We cannot find the photo on the document.', text_unreadable: 'The text is not readable. Hold it closer and avoid reflections.',
  no_live_face: 'We could not see your face in the first picture.', bad_face_image: 'The picture of your face could not be used.', multiple_live_faces: 'More than one face was in the first picture.',
  bad_document_image: 'The picture of the document could not be used.', name_not_found: 'The invited name was not found on it.', name_inconclusive: 'Only part of the invited name was found on it.',
  face_mismatch: 'The photo on it does not look like you.', face_inconclusive: 'The photo on it could not be matched with your face for certain.',
  name_script_not_supported: 'Names in this script are checked by a person.', no_expected_name: 'The invitation has no name to compare with.',
  face_model_unavailable: 'Faces cannot be compared right now.', ocr_unavailable: 'Text cannot be read right now.',
}

/** First a picture of the face, then of the document held up to the same camera. Neither is stored. */
export function IdCheck({ stream, cred, onDone }: { stream: MediaStream; cred: Credentials; onDone: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const [face, setFace] = useState<Blob | null>(null)
  const [answer, setAnswer] = useState<{ ok: boolean; readable: boolean; problems: string[] } | null>(null)
  const { run, busy, error } = useAction()
  useEffect(() => { if (video.current) video.current.srcObject = stream }, [stream])
  const take = async () => {
    const s = new Stills(stream, 1920, 0.92)
    await new Promise((ok) => setTimeout(ok, 350))
    const b = await s.grab(3_900_000)
    s.stop()
    return b
  }
  const next = () => void run(async () => {
    const picture = await take()
    if (!picture) return
    if (!face) return setFace(picture)
    const f = new FormData()
    f.append('document', picture, 'document.jpg')
    f.append('face', face, 'face.jpg')
    setAnswer(await api.post(`/api/proctor/sessions/${cred.session_id}/id-check/`, f, { Authorization: `Bearer ${cred.candidate_token}` }))
  })
  return (
    <>
      <h1>{face ? 'Now hold up your ID' : 'Show who you are'}</h1>
      <p className="lead">{face ? 'Hold a passport, driving licence or ID card with your photo and name in front of the camera until it fills the frame.' : 'First look at the camera. In the next step you hold up an identity document. Both pictures are compared on our server and then thrown away.'}</p>
      <div className="mirror" data-plain={Boolean(face)}><video ref={video} autoPlay muted playsInline aria-label="Your camera" /><div className={face ? 'card-guide' : 'face-guide'} aria-hidden /></div>
      {answer && <Note tone={answer.ok ? 'good' : 'warn'}>{answer.ok ? 'Thank you, that worked.' : 'That did not work yet. You can try again, or continue and let the hiring team check it.'}{answer.problems.length > 0 && <ul className="bullets">{answer.problems.map((p) => <li key={p}>{PROBLEMS[p] ?? p.replaceAll('_', ' ')}</li>)}</ul>}</Note>}
      {error && <Note tone="bad">{error.message}</Note>}
      <div className="actions">
        {answer?.ok ? <Button kind="ink" size="l" onClick={onDone}>Continue</Button> : <Button kind="ink" size="l" busy={busy} onClick={next}><IdCard size={20} aria-hidden />{face ? (answer ? 'Take it again' : 'Take a picture of the ID') : 'Take a picture of me'}</Button>}
        {answer && !answer.ok && <Button size="l" kind="plain" onClick={onDone}>Continue anyway</Button>}
        {face && !answer?.ok && <Button size="l" kind="plain" disabled={busy} onClick={() => { setFace(null); setAnswer(null) }}><RotateCcw size={18} aria-hidden />Face again</Button>}
      </div>
    </>
  )
}
