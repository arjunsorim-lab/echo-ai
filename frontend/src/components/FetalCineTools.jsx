import { useRef, useState } from 'react'

export default function FetalCineTools({ asset }) {
  const video = useRef(null)
  const [beats, setBeats] = useState([])
  const [message, setMessage] = useState('')
  const intervals = beats.slice(1).map((time, index) => time - beats[index])
  const rate = intervals.length ? 60 * intervals.length / (beats.at(-1) - beats[0]) : null

  function markBeat() {
    const element = video.current
    if (element.readyState < 2 || !element.paused || element.seeking) {
      setMessage('Pause on a visible cardiac phase before marking the beat.')
      return
    }
    const time = element.currentTime
    if (beats.length && time <= beats.at(-1)) {
      setMessage('Move forward to the same phase of the next beat.')
      return
    }
    setMessage('')
    setBeats((current) => [...current, time])
  }

  return <>
    <video ref={video} src={asset.url} controls className="aspect-video w-full" />
    <details className="mt-2 text-sm text-white">
      <summary>Manual cine timing</summary>
      <p>Use a recording with verified acquisition timing. Pause and mark the same phase on consecutive beats.</p>
      <div className="my-2 flex flex-wrap gap-2">
        <button type="button" className="secondary-button" onClick={markBeat}>Mark beat</button>
        <button type="button" className="secondary-button" onClick={() => { setBeats([]); setMessage('') }}>Clear marks</button>
      </div>
      <p role="status">{message || (rate === null ? `${beats.length} beat(s) marked` : `${rate.toFixed(1)} bpm from ${intervals.length} interval(s) · unverified`)}</p>
      {intervals.length > 0 && <p>Intervals: {intervals.map((value) => `${(1000 * value).toFixed(0)} ms`).join(', ')}</p>}
    </details>
  </>
}
