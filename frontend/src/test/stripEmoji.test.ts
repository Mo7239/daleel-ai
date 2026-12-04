// The emoji here are written as escapes (\u{...}) so this file itself stays emoji-free (npm run check scans src/).
import { describe, expect, it } from 'vitest'

import { stripEmoji } from '../../scripts/strip-emoji.mjs'

const WAVE = '\u{1F44B}'
const CHECK = '\u{2705}'
const CROSS = '\u{274C}'
const WARNING = '\u{26A0}'
const STAR = '\u{2B50}'
const FAMILY = '\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}' // three people joined by zero-width joiners
const THUMB_TONE = '\u{1F44D}\u{1F3FD}' // thumbs up + skin tone
const FLAG_EG = '\u{1F1EA}\u{1F1EC}'
const KEYCAP_1 = '1\u{FE0F}\u{20E3}'
const PLAY_EMOJI = '\u{25B6}\u{FE0F}'

describe('strip-emoji', () => {
  it.each([
    [`أهلًا يا {customer.first_name} ${WAVE}</p>`, 'أهلًا يا {customer.first_name}</p>'],
    [`print('${CHECK} اتعمل حساب الأدمن')`, "print('اتعمل حساب الأدمن')"],
    [`print(f"${CROSS} {exc.message_ar}")`, 'print(f"{exc.message_ar}")'],
    [`    ${WARNING} watch out`, '    watch out'], // indentation stays
    [`done ${CHECK} ok`, 'done ok'],
    [`تم${CHECK}`, 'تم'],
    [`${FAMILY} family and ${THUMB_TONE} thumbs`, 'family and thumbs'], // joined emoji and skin tones go whole
    [`flag ${FLAG_EG} and keycap ${KEYCAP_1} here`, 'flag and keycap here'],
    [`${PLAY_EMOJI} play`, 'play'],
  ])('%s', (input, output) => {
    expect(stripEmoji(input).text).toBe(output)
  })

  it('leaves Arabic, punctuation, arrows and © alone', () => {
    const text = 'دليل — مستشارك العقاري… 6,300,000 جنيه · ص→ي ↔ © 2026 «تمام»؟'
    expect(stripEmoji(text)).toEqual({ text, removed: 0 })
  })

  it('counts what it removed', () => {
    expect(stripEmoji(`${CHECK} a\n${CROSS} b ${STAR}\nc`).removed).toBe(3)
  })
})