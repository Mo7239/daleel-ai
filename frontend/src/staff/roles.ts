// How the team dashboard names roles and account states.
import type { MemberStatus, StaffRole } from '@/lib/api'

export const ROLE_AR: Record<StaffRole, string> = { admin: 'أدمن', staff: 'فريق المبيعات' }

export const STATUS_AR: Record<MemberStatus, string> = {
  active: 'شغال',
  must_change: 'لسه مغيّرش الباسورد المؤقت',
  locked: 'مقفول 15 دقيقة (محاولات غلط)',
  disabled: 'موقوف',
}
