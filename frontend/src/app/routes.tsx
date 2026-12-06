// Every page of the customer site. Exported as data so tests mount the SAME routes in a memory router.
import { Navigate, type RouteObject } from 'react-router'

import { AuthLayout } from '@/features/auth/AuthLayout'
import { ForgotPage } from '@/features/auth/ForgotPage'
import { GuestOnly } from '@/features/auth/GuestOnly'
import { LoginPage } from '@/features/auth/LoginPage'
import { RegisterPage } from '@/features/auth/RegisterPage'
import { ResetPage } from '@/features/auth/ResetPage'
import { VerifyPage } from '@/features/auth/VerifyPage'
import { ChatPage } from '@/features/chat/ChatPage'
import { HomePage } from '@/features/home/HomePage'
import { AccountPage } from '@/features/me/AccountPage'
import { FavoritesPage } from '@/features/me/FavoritesPage'
import { MeLayout } from '@/features/me/MeLayout'
import { MyRequestsPage } from '@/features/me/MyRequestsPage'
import { MyViewingsPage } from '@/features/me/MyViewingsPage'
import { UnsubscribePage } from '@/features/offers/UnsubscribePage'
import { ProjectPage } from '@/features/projects/ProjectPage'
import { ProjectsPage } from '@/features/projects/ProjectsPage'
import { SupportPage } from '@/features/support/SupportPage'
import { TourPage } from '@/features/units/TourPage'
import { UnitPage } from '@/features/units/UnitPage'
import { UnitsPage } from '@/features/units/UnitsPage'

import { AppShell } from './AppShell'

export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { path: '/', element: <HomePage /> }, // the rows: the customer's own, or the shared ones for a visitor
      { path: '/units', element: <UnitsPage key="sale" /> },
      { path: '/rent', element: <UnitsPage key="rent" market="rent" /> }, // إيجار (batch R1): flats for rent only
      { path: '/lands', element: <UnitsPage key="land" market="land" /> }, // أراضي (batch L1): plots only
      { path: '/projects', element: <ProjectsPage /> }, // المشاريع (batch M1): the projects, the ones with a 3D model first
      { path: '/projects/:code', element: <ProjectPage /> }, // a project's 3D model with every unit on it (anyone)
      { path: '/units/:code', element: <UnitPage /> },
      { path: '/units/:code/tour', element: <TourPage /> }, // جوه الوحدة (batch T3): anyone with the link
      { path: '/chat', element: <ChatPage /> },
      { path: '/chat/:id', element: <ChatPage /> },
      { path: '/support', element: <SupportPage /> }, // الدعم الفني (a signed-in customer)
      {
        path: '/me',
        element: <MeLayout />, // حجوزاتي · المفضلة · طلباتي (a signed-in customer)
        children: [
          { index: true, element: <Navigate to="/me/viewings" replace /> },
          { path: 'viewings', element: <MyViewingsPage /> },
          { path: 'favorites', element: <FavoritesPage /> },
          { path: 'requests', element: <MyRequestsPage /> },
          { path: 'account', element: <AccountPage /> },
        ],
      },
    ],
  },
  {
    element: (
      <GuestOnly>
        <AuthLayout />
      </GuestOnly>
    ),
    children: [
      { path: '/login', element: <LoginPage /> },
      { path: '/register', element: <RegisterPage /> },
      { path: '/verify', element: <VerifyPage /> },
      { path: '/forgot-password', element: <ForgotPage /> },
      { path: '/reset-password', element: <ResetPage /> },
    ],
  },
  { element: <AuthLayout />, children: [{ path: '/unsubscribe/:token', element: <UnsubscribePage /> }] }, // signed in or not
  { path: '*', element: <Navigate to="/" replace /> },
]
