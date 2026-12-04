import { createBrowserRouter, RouterProvider } from 'react-router'

import { routes } from './routes'
import { SessionProvider } from './SessionProvider'

const router = createBrowserRouter(routes)

/** The whole customer site: who is signed in (SessionProvider) around every page (the router). */
export function App() {
  return (
    <SessionProvider>
      <RouterProvider router={router} />
    </SessionProvider>
  )
}