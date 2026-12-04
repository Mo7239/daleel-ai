// "A reminder changed": the menu's badge, the first page and the calendar reload when they hear it.
export const REMINDERS_CHANGED = 'daleel:reminders'
export const announce = () => window.dispatchEvent(new Event(REMINDERS_CHANGED))
