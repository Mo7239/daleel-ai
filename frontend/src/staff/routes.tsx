// The team dashboard's pages. Signed out: only the sign-in page. A temporary password: only "choose your password".
// Admin-only pages check the role too (the API refuses anyone else anyway).
import type { RouteObject } from 'react-router'

import { CustomerPage } from './customers/CustomerPage'
import { CustomersPage } from './customers/CustomersPage'
import { DocPage } from './docs/DocPage'
import { DocsPage } from './docs/DocsPage'
import { FirstPasswordPage } from './FirstPasswordPage'
import { HomePage } from './HomePage'
import { InsightsPage } from './insights/InsightsPage'
import { LeadsPage } from './leads/LeadsPage'
import { ModelPage } from './leads/ModelPage'
import { LoginPage } from './LoginPage'
import { PasswordPage } from './PasswordPage'
import { LayoutsPage } from './projects/LayoutsPage'
import { ProjectsPage } from './projects/ProjectsPage'
import { RemindersPage } from './reminders/RemindersPage'
import { RequestsPage } from './requests/RequestsPage'
import { Shell } from './Shell'
import { SupportPage } from './support/SupportPage'
import { NewUnitPage } from './units/NewUnitPage'
import { UnitPage } from './units/UnitPage'
import { UnitsPage } from './units/UnitsPage'
import { PricesPage } from './prices/PricesPage'
import { NewOfferPage } from './offers/NewOfferPage'
import { OffersPage } from './offers/OffersPage'
import { PerformancePage } from './PerformancePage'
import { TeamPage } from './TeamPage'
import { ViewingsPage } from './viewings/ViewingsPage'

export const staffRoutes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  { path: '/first-password', element: <FirstPasswordPage /> },
  {
    element: <Shell />,
    children: [
      { path: '/', element: <HomePage /> },
      { path: '/requests', element: <RequestsPage /> },
      { path: '/requests/:code', element: <RequestsPage /> },
      { path: '/support', element: <SupportPage /> },
      { path: '/support/:id', element: <SupportPage /> },
      { path: '/viewings', element: <ViewingsPage /> },
      { path: '/customers', element: <CustomersPage /> },
      { path: '/customers/:id', element: <CustomerPage /> },
      { path: '/reminders', element: <RemindersPage /> },
      { path: '/units', element: <UnitsPage /> },
      { path: '/units/new', element: <NewUnitPage /> },
      { path: '/units/:code', element: <UnitPage /> },
      { path: '/prices', element: <PricesPage /> },
      { path: '/offers', element: <OffersPage /> },
      { path: '/offers/new', element: <NewOfferPage /> },
      { path: '/team', element: <TeamPage /> },
      { path: '/insights', element: <InsightsPage /> },
      { path: '/leads', element: <LeadsPage /> }, // الأقرب للشراء (batch L3): the whole team
      { path: '/lead-model', element: <ModelPage /> }, // موديل التقييم: admins
      { path: '/performance', element: <PerformancePage /> },
      { path: '/projects', element: <ProjectsPage /> },
      { path: '/projects/:code/layouts', element: <LayoutsPage /> }, // نماذج الوحدات (batch T3): the whole team
      { path: '/docs', element: <DocsPage /> },
      { path: '/docs/:code', element: <DocPage /> },
      { path: '/password', element: <PasswordPage /> },
      { path: '*', element: <HomePage /> },
    ],
  },
]
