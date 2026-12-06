// Runs before every test file.
import '@testing-library/jest-dom/vitest' // expect(el).toBeInTheDocument(), toHaveTextContent() ...

// @ts-expect-error -- Node's own module: the app's types only know the browser's (the tests run on Node)
import { Blob as NodeBlob, File as NodeFile } from 'node:buffer'

import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll } from 'vitest'

import { server } from './server'

// jsdom draws nothing: a canvas has no context (the 3D tour's viewer then says the browser can't show a 360°), and
// asking says so quietly instead of printing jsdom's "not implemented" on every tour test.
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

// An upload's file the way Node's fetch can send it: jsdom's own File inside Node's FormData gets a wrong length on
// newer Node (24+: "content length mismatch") and the request never reaches the fake API. Node's File is a real
// File for the page's code (name, size, type), so every upload test sends what a browser would.
globalThis.File = NodeFile as unknown as typeof File
globalThis.Blob = NodeBlob as unknown as typeof Blob

beforeAll(() => server.listen({ onUnhandledFrame: 'error' })) // a request nobody expected = a bug
afterEach(() => {
  cleanup() // unmount what the test rendered
  sessionStorage.clear() // e.g. the "asked as a visitor" mark
  server.resetHandlers()
})
afterAll(() => server.close())
