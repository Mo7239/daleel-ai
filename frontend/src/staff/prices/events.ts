// "A price request changed": the menu's badge recounts when it hears it.
export const PRICES_CHANGED = 'daleel:prices'
export const announcePrices = () => window.dispatchEvent(new Event(PRICES_CHANGED))
