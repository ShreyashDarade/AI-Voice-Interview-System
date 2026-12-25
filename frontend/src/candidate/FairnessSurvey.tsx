import { useState } from 'react'
import { api } from '../lib/api'
import { Button, Note, onSubmit, Select, useAction } from '../ui'

const SEX: [string, string][] = [['', 'Prefer not to say'], ['female', 'Female'], ['male', 'Male'], ['other', 'Another']]
const ETHNICITY: [string, string][] = [['', 'Prefer not to say'], ['asian', 'Asian'], ['black', 'Black'], ['hispanic', 'Hispanic or Latino'], ['indigenous', 'Indigenous'], ['pacific', 'Pacific Islander'], ['white', 'White'], ['multiple', 'Two or more'], ['other', 'Another']]
const AGE: [string, string][] = [['', 'Prefer not to say'], ['under40', 'Under 40'], ['40plus', '40 or older']]

export function FairnessSurvey({ token }: { token: string }) {
  const { run, busy, error } = useAction()
  const [done, setDone] = useState(false)
  if (done) return <Note tone="good">Thank you. You can close this page.</Note>
  return (
    <form className="stack feedback" onSubmit={onSubmit((d) => void run(async () => { await api.post(`/api/candidate/${token}/fairness/`, d); setDone(true) }))}>
      <div className="stack-s"><h2>Help check that these interviews are fair</h2><p className="muted">Voluntary. The hiring team only ever sees totals for groups of five or more people, never your answers. They have no effect on your application.</p></div>
      <Select label="Sex" name="sex" options={SEX} /><Select label="Race or ethnicity" name="ethnicity" options={ETHNICITY} /><Select label="Age" name="age_band" options={AGE} />
      {error && <Note tone="bad">{error.message}</Note>}
      <div className="actions"><Button type="submit" busy={busy}>Send answers</Button><Button kind="plain" onClick={() => setDone(true)}>Skip</Button></div>
    </form>
  )
}
