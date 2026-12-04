import { PASSWORD_MIN } from './fields'

/** How strong a chosen password looks, 0–4. Only a guide: the RULE is still newPasswordField (8+, letter + digit). */
export function passwordScore(password: string): number {
  if (password.length < PASSWORD_MIN || !/\p{L}/u.test(password) || !/\p{Nd}/u.test(password)) {
    return password.length === 0 ? 0 : 1
  }
  let score = 2
  if (password.length >= 12) score++
  if (/[^\p{L}\p{Nd}]/u.test(password) || (/\p{Lu}/u.test(password) && /\p{Ll}/u.test(password))) score++
  return score
}