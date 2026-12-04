// An error from the API → where the form shows it. Errors about one input go under that input
// (the API names them in `fields`); everything else (wrong password, wait 42 s, no network) goes in the
// alert at the top of the form. The message is always the API's own Arabic text.
import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'

import { isApiError } from '@/lib/api'
import { UNKNOWN_MESSAGE } from '@/lib/api/errors'

export function showApiError<T extends FieldValues>(error: unknown, setError: UseFormSetError<T>, fields: Array<Path<T>>): void {
  if (!isApiError(error)) {
    setError('root', { message: UNKNOWN_MESSAGE })
    return
  }
  const own = (error.fields ?? []).filter((f): f is Path<T> => (fields as string[]).includes(f))
  if (own.length > 0) {
    for (const field of own) setError(field, { message: error.message })
    return
  }
  setError('root', { message: error.message })
}