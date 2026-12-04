// A visitor's one conversation must reach their account once they sign up or log in, wherever they go next.
// The cookie that names the visitor is httpOnly (the page can't see it), so the page keeps its own small mark:
// "this browser asked Daleel something as a visitor". With the mark and a session, the claim runs ONCE (one shared
// request, even if the header and the chat page both ask), and the mark is dropped whatever the answer.
import type { ChatApi } from '@/lib/api'

const MARK = 'daleel.guestChat'
let pending: Promise<string | null> | null = null

/** The visitor got a reply: remember to claim it after signing in. */
export function markGuestChat(): void {
  try {
    sessionStorage.setItem(MARK, '1')
  } catch {
    // private mode: the "اعمل حساب" button still claims through /chat?claim=1
  }
}

export function hasGuestChat(): boolean {
  try {
    return sessionStorage.getItem(MARK) === '1'
  } catch {
    return false
  }
}

/** Input: the signed-in chat API. Output: the conversation that moved to the account (null = nothing to move). */
export function claimGuestChat(api: Pick<ChatApi, 'claim'>): Promise<string | null> {
  pending ??= api
    .claim()
    .then((r) => r.conversation_id)
    .catch(() => null) // nothing to show for it: the visitor can still start a new conversation
    .finally(() => {
      pending = null // answered: a later visitor conversation asks again
      try {
        sessionStorage.removeItem(MARK)
      } catch {
        // nothing to drop
      }
    })
  return pending
}
