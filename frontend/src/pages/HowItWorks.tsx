import { Link } from 'react-router'
import { btn, Mark, useTitle } from '../ui'
import { Facts, Guide, type Part } from '../ui/Guide'
import './app.css'
import '../landing/landing.css'

const PARTS: Part[] = [
  { id: 'hiring', title: 'You interview people', body: <>
    <p>One person sets this up in about ten minutes. After that, inviting someone takes a name and an e-mail address.</p>
    <ol>
      <li><strong>Create an account</strong> and choose “Hiring team”.</li>
      <li><strong>Add your AI key.</strong> The interviewer runs on your own account with a provider such as <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google</a> or <a href="https://platform.openai.com/api-keys" target="_blank" rel="noreferrer">OpenAI</a>. We try the key at once and list only the models that work with it. You pay the provider directly.</li>
      <li><strong>Create a job.</strong> Give it a title and paste the description. Press the button to have questions and scoring criteria written for you, then change what you like. You can add a coding exercise.</li>
      <li><strong>Invite a candidate.</strong> Let them choose when to start, or set a fixed time. Copy the link and send it.</li>
      <li><strong>Read the result.</strong> A few minutes after the interview you see the recording, every word, a drafted score with quotes, which questions were answered, and pictures of anything the camera noted.</li>
      <li><strong>Decide.</strong> Set your own scores and choose to advance, hold or decline. The software never decides. If you want, it drafts a feedback letter that you can edit before sending.</li>
    </ol>
  </> },
  { id: 'students', title: 'You are practising', body: <>
    <ol>
      <li><strong>Create an account</strong> and choose “Student”. You can add a hiring team to the same account later.</li>
      <li><strong>Add your AI key,</strong> for example a free one from <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a>. Free keys have a daily limit.</li>
      <li><strong>Upload your resume.</strong> The interviewer asks about it, as in a real interview.</li>
      <li><strong>Name the job</strong> you are practising for, or paste an advert, and choose how long to talk.</li>
      <li><strong>Talk.</strong> The camera checks run as they would at a company, so you learn which habits get noticed. Here they have no consequences.</li>
      <li><strong>Read your feedback:</strong> what you said, how each answer could be stronger, and a button to try the same questions again. Only you can see it.</li>
    </ol>
  </> },
  { id: 'candidates', title: 'You were invited', body: <>
    <p>You do not need an account. Open the link from the hiring team on a computer with a camera and a microphone.</p>
    <h3>Before you start</h3>
    <ul>
      <li>Have your resume ready as a file. PDF, Word, a photo and most other formats work.</li>
      <li>Sit alone in a quiet room with light on your face. Headphones help.</li>
      <li>Put away your phone, books and tablets, and disconnect a second screen.</li>
      <li>If you need more time or another adjustment, tell the hiring team before you start.</li>
    </ul>
    <h3>During the interview</h3>
    <ul>
      <li>Just speak. The interviewer waits until you have finished, and asks again if it did not understand you.</li>
      <li>You can ask it to repeat or explain a question.</li>
      <li>If the connection drops, open the same link again. You carry on where you stopped.</li>
    </ul>
  </> },
  { id: 'camera', title: 'What the camera checks', body: <>
    <p>You are told at once when something is noted, so that you can fix it. A still picture is kept for a person to look at. Nobody measures emotions or personality.</p>
    <Facts head={['What you may be told', 'What to do']} rows={[
      ['You are looking away or down', 'Look at the screen while you answer. Short looks away to think are fine.'],
      ['A phone, book or second screen is in view', 'Move it out of the picture.'],
      ['Another person is in view, or another voice was heard', 'Continue alone.'],
      ['We cannot see you, or only part of your face', 'Sit in front of the camera with your whole face visible.'],
      ['The picture is too dark', 'Turn on a light in front of you, not behind you.'],
      ['You left the page or pasted text', 'Stay on the interview page and answer in your own words.'],
    ]} />
    <p>The software can be wrong. That is why a person looks at the pictures before anything is decided.</p>
  </> },
  { id: 'data', title: 'What happens to the data', body: <>
    <ul>
      <li>Your voice goes to the AI provider named on the first page of the interview. The camera picture is analysed on our server and the video is not stored.</li>
      <li>Pictures are deleted after 30 days and interviews after 90, unless the company set other periods. The exact periods are shown before you agree.</li>
      <li>A hiring team can erase one candidate at once. A student can delete any round.</li>
      <li>AI keys are stored encrypted and are never shown again, not even to their owner.</li>
    </ul>
  </> },
  { id: 'problems', title: 'When something does not work', body: <Facts head={['What you see', 'What helps']} rows={[
    ['The browser does not find a camera or microphone', 'Allow both next to the address bar, close other video calls and reload the page.'],
    ['The interviewer does not hear you', 'Choose the right microphone in the camera check and watch the level move while you speak.'],
    ['The link has expired, or it is too early', 'With a fixed time, the page opens 15 minutes before. Ask the hiring team for a new time if you missed it.'],
    ['Your resume cannot be read', 'Remove the password from the file, or save it again as a PDF. The limit is 10 MB.'],
    ['“An AI key is needed”', 'The owner of the account adds one under Settings. If it worked before, the key may have used up its limit at the provider.'],
    ['You forgot your password', <Link to="/forgot-password">Set a new one</Link>],
  ]} /> },
  { id: 'connect', title: 'Connecting other software', body: <>
    <p>Hiring teams can have interview links created and results collected by their own applicant tracking system. Greenhouse, Lever and Ashby are connected under Settings. For anything else there is a guide for developers inside your account: <Link to="/app/developers">open it after signing in</Link>.</p>
  </> },
]

export default function HowItWorks() {
  useTitle('How it works')
  return (
    <div className="land">
      <header className="land-head wrap">
        <Link to="/" className="brand"><Mark />AI Voice Interview</Link>
        <nav aria-label="Main"><Link to="/login">Sign in</Link><Link className={btn('ink')} to="/signup">Create an account</Link></nav>
      </header>
      <main id="main" className="wrap guide-page">
        <header><h1>How it works</h1><p className="lead">For hiring teams, for students who practise, and for everyone who was sent an interview link.</p></header>
        <Guide label="On this page" parts={PARTS} />
      </main>
    </div>
  )
}
