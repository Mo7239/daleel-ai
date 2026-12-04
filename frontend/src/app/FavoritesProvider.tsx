// Loads the customer's favorite codes ONCE per session and keeps every heart on the site in step: the units page,
// the chat's cards, the unit page and المفضلة itself. A tap changes the heart at once; the API's answer (the full
// list of codes) then replaces it, and a failure puts it back.
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { meApi } from '@/lib/api'

import { FavoritesContext, type Favorites } from './useFavorites'
import { useSession } from './useSession'

export function FavoritesProvider({ children }: { children: ReactNode }) {
  const { status, auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const navigate = useNavigate()
  const location = useLocation()
  const [codes, setCodes] = useState<ReadonlySet<string>>(new Set())
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  const signedIn = status === 'signed-in'

  // a new session (or signing out) starts from an empty set
  const sessionKey = signedIn ? 'in' : status
  if (loadedFor !== null && loadedFor !== sessionKey) {
    setLoadedFor(null)
    setCodes(new Set())
  }

  useEffect(() => {
    if (!signedIn || loadedFor !== null) return
    const ctrl = new AbortController()
    api
      .favoriteCodes(ctrl.signal)
      .then((list) => {
        setCodes(new Set(list))
        setLoadedFor('in')
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setLoadedFor('in') // no hearts filled; a tap still works
      })
    return () => ctrl.abort()
  }, [api, signedIn, loadedFor])

  const toggle = useCallback(
    (code: string) => {
      if (!signedIn) {
        void navigate('/login', { state: { from: location.pathname + location.search, reason: 'favorite' } })
        return
      }
      const adding = !codes.has(code)
      const flip = (set: ReadonlySet<string>) => {
        const next = new Set(set)
        if (adding) next.add(code)
        else next.delete(code)
        return next
      }
      setCodes(flip)
      ;(adding ? api.addFavorite(code) : api.removeFavorite(code))
        .then((list) => setCodes(new Set(list)))
        .catch(() => setCodes((set) => (adding ? new Set([...set].filter((c) => c !== code)) : new Set([...set, code]))))
    },
    [api, codes, location.pathname, location.search, navigate, signedIn],
  )

  const ready = loadedFor === 'in'
  const value = useMemo<Favorites>(
    () => ({ enabled: status !== 'loading', ready, has: (c) => codes.has(c), toggle }),
    [codes, ready, status, toggle],
  )
  return <FavoritesContext value={value}>{children}</FavoritesContext>
}
