// Runs before every test file.
import '@testing-library/jest-dom/vitest' // expect(el).toBeInTheDocument(), toHaveTextContent() ...

import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll } from 'vitest'

import { server } from './server'

beforeAll(() => server.listen({ onUnhandledFrame: 'error' })) // a request nobody expected = a bug
afterEach(() => {
  cleanup() // unmount what the test rendered
  sessionStorage.clear() // e.g. the "asked as a visitor" mark
  server.resetHandlers()
})
afterAll(() => server.close())
