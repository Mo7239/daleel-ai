import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { OtpInput } from './OtpInput'

/** The page's side: holds the value, like the verify page will. */
function Harness({ onComplete }: { onComplete?: (code: string) => void }) {
  const [code, setCode] = useState('')
  return (
    <>
      <OtpInput value={code} onChange={setCode} onComplete={onComplete} autoFocus />
      <output data-testid="value">{code}</output>
    </>
  )
}

const box = (n: number) => screen.getByLabelText(`الرقم ${n} من 6`)
const value = () => screen.getByTestId('value').textContent

describe('<OtpInput />', () => {
  it('typing moves forward and completes once', async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    render(<Harness onComplete={onComplete} />)
    expect(box(1)).toHaveFocus()
    await user.keyboard('48151')
    expect(box(6)).toHaveFocus()
    expect(onComplete).not.toHaveBeenCalled()
    await user.keyboard('6')
    expect(value()).toBe('481516')
    expect(onComplete).toHaveBeenCalledExactlyOnceWith('481516')
  })

  it('pasting the code fills every box — Arabic digits too', async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    render(<Harness onComplete={onComplete} />)
    await user.click(box(1))
    await user.paste('٤٨١٥١٦')
    expect(value()).toBe('481516')
    expect(onComplete).toHaveBeenCalledWith('481516')
  })

  it('Backspace clears and walks back', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.keyboard('481')
    await user.keyboard('{Backspace}') // box 4 is empty → clears box 3 and moves there
    expect(value()).toBe('48')
    expect(box(3)).toHaveFocus()
    await user.keyboard('{Backspace}{Backspace}')
    expect(value()).toBe('')
  })

  it('letters are ignored', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.keyboard('a4b8')
    expect(value()).toBe('48')
  })

  it('reads left-to-right like the code in the email', () => {
    render(<Harness />)
    expect(screen.getByRole('group', { name: 'كود التأكيد' })).toHaveAttribute('dir', 'ltr')
    expect(box(1)).toHaveAttribute('autocomplete', 'one-time-code') // phones offer the code here
  })
})