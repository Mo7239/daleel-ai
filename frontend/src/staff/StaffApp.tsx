import { createBrowserRouter, RouterProvider } from 'react-router'

import { staffRoutes } from './routes'
import { StaffSessionProvider } from './StaffSessionProvider'

const router = createBrowserRouter(staffRoutes)

/** The whole team dashboard: who is signed in around every page. */
export function StaffApp() {
  return (
    <StaffSessionProvider>
      <RouterProvider router={router} />
    </StaffSessionProvider>
  )
}
