// The site's line icons (24×24, stroke = the text colour). Drawn here instead of an icon font: no extra download,
// and no emoji anywhere (a project rule).
import type { SVGProps } from 'react'

const PATHS = {
  bed: 'M3 18v-6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v6M3 14h18M7 10V7h4v3',
  bath: 'M4 12h16v3a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4zM6 12V6a2 2 0 0 1 4 0',
  area: 'M4 4h16v16H4zM4 9h5M15 20v-5',
  floor: 'M3 21h18M6 21V8l6-4 6 4v13M10 21v-5h4v5',
  photo: 'M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM9 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4M21 16l-5-5-9 8',
  filter: 'M4 6h16M7 12h10M10 18h4',
  close: 'M6 6l12 12M18 6 6 18',
  check: 'M5 12l5 5 9-10',
  chevronDown: 'm6 9 6 6 6-6',
  chevronStart: 'm9 18 6-6-6-6', // points to the reading start (right) in RTL
  chevronEnd: 'm15 18-6-6 6-6', // points to the reading end (left) in RTL
  building: 'M4 21V7l7-4v18M11 21h9V10l-9-3M7 9v.01M7 13v.01M7 17v.01M15 13v.01M15 17v.01',
  refresh: 'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7',
  expand: 'M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7',
  share: 'M18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6M8.6 13.5l6.8 4M15.4 6.5l-6.8 4',
  calendar: 'M5 4h14a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2M8 2v4M16 2v4M3 10h18',
  chat: 'M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M12 8v5M12 16h.01',
  plus: 'M12 5v14M5 12h14',
  folder: 'M3 6h6l2 2h10v11H3z', // المشاريع
  menu: 'M4 7h16M4 12h16M4 17h16',
  send: 'M19 12H5M11 6l-6 6 6 6', // points to the reading end (left): "send it"
  mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3M5 11a7 7 0 0 0 14 0M12 18v3',
  play: 'M8 5v14l11-7z', // a reply's voice: "اسمعه تاني"
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 21a8 8 0 0 1 16 0',
  heart: 'M12 20s-7.5-4.6-9.2-9.1A4.8 4.8 0 0 1 12 6.6a4.8 4.8 0 0 1 9.2 4.3C19.5 15.4 12 20 12 20',
  logout: 'M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10',
  camera: 'M4 8a2 2 0 0 1 2-2h2l1.5-2h5L16 6h2a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8',
  spark: 'M12 3l1.8 5.4L19 10l-5.2 1.6L12 17l-1.8-5.4L5 10l5.2-1.6zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z', // why a unit is recommended
  home: 'M3 11l9-8 9 8M5 9.5V20h5v-6h4v6h5V9.5', // the team dashboard: الرئيسية
  inbox: 'M4 13h4l2 3h4l2-3h4M5 5h14l1 8v6H4v-6z', // requests handed over by Daleel
  users: 'M16 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 18.5V20M10 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M20 20v-1.5a3.5 3.5 0 0 0-2.5-3.35M15.5 4.15a3.5 3.5 0 0 1 0 6.7', // people: customers, the team
  tag: 'M3 12V4h8l9 9-8 8zM7.5 8h.01', // prices
  megaphone: 'M4 10v4h3l7 4V6L7 10zM17.5 9a4 4 0 0 1 0 6', // offers
  bell: 'M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0', // reminders
  file: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6', // documents (the RAG PDFs)
  chart: 'M4 20h16M7 16v-5M12 16V7M17 16v-8', // the team's performance
  pulse: 'M3 12h4l3-7 4 14 3-7h4', // المؤشرات: the system's pulse
  target: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM12 12h.01', // الأقرب للشراء
  model: 'M12 3v4M12 17v4M5 8l3 2M16 14l3 2M5 16l3-2M16 10l3-2M9 9h6v6H9z', // موديل التقييم
  views: 'M3 5h7v6H3zM14 5h7v6h-7zM3 15h7v4H3zM14 15h7v4h-7z', // a project's stills: pick a view
  key: 'M14.5 9.5a4.5 4.5 0 1 1-1.3-3.2 4.5 4.5 0 0 1 1.3 3.2M13.2 12.7 20 19.5M17 16.5l2-2M18.5 18l1.5-1.5', // passwords
  headset: 'M4 15v-3a8 8 0 0 1 16 0v3M4 15h3v5H5a1 1 0 0 1-1-1zM20 15h-3v5h2a1 1 0 0 0 1-1zM17 20c0 1-2 1.5-4.5 1.5', // الدعم الفني
  minus: 'M5 12h14',
  pause: 'M8 5v14M16 5v14', // the model's slow turn: stop it
  orbit: 'M12 8c5 0 9 1.8 9 4s-4 4-9 4-9-1.8-9-4c0-1.2 1.2-2.3 3.2-3M9 6l-3 2.8L9 11', // the 3D model: turn it
  pin: 'M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11M12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5', // where it is on the model
  layers: 'M12 3 3 8l9 5 9-5zM3 13l9 5 9-5', // a building's floors
  cube: 'M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5 12 12l8-4.5M12 12v9', // 3D
} as const

export type IconName = keyof typeof PATHS

/** Input: the icon's name, its size in px (default 16), any other <svg> prop. Hidden from screen readers:
 *  the text next to it says what it means. */
export function Icon({ name, size = 16, ...rest }: { name: IconName; size?: number } & SVGProps<SVGSVGElement>) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      {...rest}
    >
      <path d={PATHS[name]} />
    </svg>
  )
}
