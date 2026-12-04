// The team dashboard's entry (staff.html, vite.staff.config.ts). A separate site from the customers' one.
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import '@/styles/theme.css'

import { StaffApp } from './StaffApp'

const root = document.getElementById('root')
if (!root) throw new Error('#root is missing from staff.html')

createRoot(root).render(
  <StrictMode>
    <StaffApp />
  </StrictMode>,
)
