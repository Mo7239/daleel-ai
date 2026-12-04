// The words the chat page starts with: the four starters of a new conversation, and the question begun for a unit.

export const STARTERS = [
  'عايز شقة 3 أوض في حدود 5 مليون',
  'إيه الوحدات اللي استلامها قريب؟',
  'إيه خطط السداد المتاحة؟',
  'إزاي أحجز معاينة؟',
]

/** Input: a unit code ("A-019"). Output: the box's first words when the chat is opened from that unit's page. */
export const unitDraft = (code: string) => `عندي سؤال عن الوحدة ${code}: `
