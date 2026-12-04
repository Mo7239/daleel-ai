import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { Button } from './Button'
import { Field } from './Field'

describe('<Field />', () => {
  it('is found by its label, and the error is tied to the box', () => {
    render(<Field label="الإيميل" error="الإيميل مش مظبوط." ltr />)
    const box = screen.getByLabelText('الإيميل')
    expect(box.closest('[dir]')).toHaveAttribute('dir', 'ltr')
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(box).toHaveAccessibleDescription('الإيميل مش مظبوط.')
    expect(screen.getByRole('alert')).toHaveTextContent('الإيميل مش مظبوط.')
  })

  it('shows a hint when there is no error', () => {
    render(<Field label="الإيميل" hint="قصدك sara@gmail.com؟" />)
    expect(screen.getByLabelText('الإيميل')).toHaveAccessibleDescription('قصدك sara@gmail.com؟')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('the eye button shows and hides the password', async () => {
    const user = userEvent.setup()
    render(<Field label="الباسورد" type="password" defaultValue="Daleel2026" />)
    const box = screen.getByLabelText('الباسورد')
    expect(box).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: 'اظهر الباسورد' }))
    expect(box).toHaveAttribute('type', 'text')
    await user.click(screen.getByRole('button', { name: 'اخفي الباسورد' }))
    expect(box).toHaveAttribute('type', 'password')
  })

  it('passes normal input props through (react-hook-form spreads register() here)', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Field label="الاسم" name="full_name" onChange={onChange} />)
    await user.type(screen.getByLabelText('الاسم'), 'سارة')
    expect(onChange).toHaveBeenCalledTimes(4)
    expect(screen.getByLabelText('الاسم')).toHaveAttribute('name', 'full_name')
  })
})

describe('<Button />', () => {
  it('while loading: a spinner, no clicks, and never a form submit by accident', async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    const { rerender } = render(<Button onClick={onClick}>ادخل</Button>)
    const button = screen.getByRole('button', { name: 'ادخل' })
    expect(button).toHaveAttribute('type', 'button')
    await user.click(button)
    expect(onClick).toHaveBeenCalledTimes(1)

    rerender(
      <Button onClick={onClick} loading>
        ادخل
      </Button>,
    )
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('status', { name: 'ثواني…' })).toBeInTheDocument()
    await user.click(button)
    expect(onClick).toHaveBeenCalledTimes(1)
  })
})