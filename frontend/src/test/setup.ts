// Runs before every test file.
import '@testing-library/jest-dom/vitest' // expect(el).toBeInTheDocument(), toHaveTextContent() ...

import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll } from 'vitest'

import { server } from './server'

// jsdom draws nothing: a canvas has no context (the 3D tour's viewer then says the browser can't show a 360°), and
// asking says so quietly instead of printing jsdom's "not implemented" on every tour test.
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

beforeAll(() => server.listen({ onUnhandledFrame: 'error' })) // a request nobody expected = a bug
afterEach(() => {
  cleanup() // unmount what the test rendered
  sessionStorage.clear() // e.g. the "asked as a visitor" mark
  server.resetHandlers()
})
afterAll(() => server.close())
