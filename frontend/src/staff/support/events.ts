// "A support chat changed" (a reply, closed): the menu's badge and the inbox reload when they hear it.
export const SUPPORT_CHANGED = 'daleel:support'
export const announce = () => window.dispatchEvent(new Event(SUPPORT_CHANGED))
