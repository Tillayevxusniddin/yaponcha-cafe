import { useEffect, useState } from 'react'

const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Tashkent', year: 'numeric', month: '2-digit', day: '2-digit',
  weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function useCafeData() {
  const [data, setData] = useState(null)

  useEffect(() => {
    const request = new AbortController()
    fetch('/api/cafe/', { signal: request.signal })
      .then((response) => {
        if (!response.ok) throw new Error('Cafe request failed')
        return response.json()
      })
      .then(setData)
      .catch(() => {})
    return () => request.abort()
  }, [])

  return data
}

export function useHours(hours, t) {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 15000)
    return () => clearInterval(timer)
  }, [])

  if (!hours) return null
  const parts = Object.fromEntries(clock.formatToParts(now).map(({ type, value }) => [type, value]))
  const date = [parts.year, parts.month, parts.day].join('-')
  const time = parts.hour + ':' + parts.minute
  const weekday = weekdays.indexOf(parts.weekday)
  const weekly = hours.filter((item) => item.weekday !== null)
  const exception = hours.find((item) => item.date === date)
  const today = exception ?? weekly.find((item) => item.weekday === weekday)
  const interval = (item) => !item || item.is_closed ? t.dayClosed : item.opens_at + '–' + item.closes_at
  const daily = weekly.length === 7 && !weekly[0].is_closed && weekly.every((item) => interval(item) === interval(weekly[0]))
  return {
    open: Boolean(today && !today.is_closed && today.opens_at <= time && time < today.closes_at),
    label: daily && !exception ? t.everyDay + ' ' + interval(today) : t.todayHours + ' ' + interval(today),
    weekly: weekdays.map((day, index) => interval(weekly.find((item) => item.weekday === index))),
    exception: Boolean(exception),
  }
}
