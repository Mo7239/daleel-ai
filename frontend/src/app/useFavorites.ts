// The hearts: which units the customer saved, and the one way to change it. The provider is FavoritesProvider.tsx.
import { createContext, use } from 'react'

/** Output of useFavorites(). */
export type Favorites = {
  enabled: boolean // false outside the customer site (a card alone in a test): no heart is drawn
  ready: boolean // the signed-in customer's codes are loaded (before that, `has` says false for every unit)
  has: (code: string) => boolean
  toggle: (code: string) => void // a visitor is sent to sign in first ("علشان تحفظ الوحدة في المفضلة")
}

export const FavoritesContext = createContext<Favorites>({ enabled: false, ready: false, has: () => false, toggle: () => {} })

export function useFavorites(): Favorites {
  return use(FavoritesContext)
}
