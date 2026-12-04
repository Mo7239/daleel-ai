/** Join class names, skipping false/null/undefined: cx('h-12', loading && 'opacity-60'). */
export function cx(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(' ')
}