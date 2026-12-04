// "An offer changed": the menu's badge recounts when it hears it.
export const OFFERS_CHANGED = 'daleel:offers'
export const announceOffers = () => window.dispatchEvent(new Event(OFFERS_CHANGED))
