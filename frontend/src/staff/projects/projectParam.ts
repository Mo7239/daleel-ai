// The project chosen on a dashboard page lives in the address (?project=RH): going back or sharing the link keeps it.
import { useSearchParams } from 'react-router'

/** The project in the address (`?project=`), and a setter that keeps the other parameters. */
export function useProjectParam(): [string | null, (code: string | null) => void] {
  const [params, setParams] = useSearchParams()
  const code = params.get('project')
  const set = (next: string | null) => {
    const p = new URLSearchParams(params)
    if (next) p.set('project', next)
    else p.delete('project')
    p.delete('page')
    setParams(p, { replace: true })
  }
  return [code, set]
}

/** The address' project as a query string to put after a link ("?project=RH" or ""). */
export function withProject(code: string | null): string {
  return code ? `?project=${encodeURIComponent(code)}` : ''
}
