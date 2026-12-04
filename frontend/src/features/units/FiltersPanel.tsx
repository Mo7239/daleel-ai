// The filters: the side panel on wide screens, the bottom sheet on phones (same component). Every choice comes
// from the API's real data (GET /units/filters): types with their counts, the real lowest and highest price ...
// Where (batch R1): the governorates and projects, each shown only when there is more than one to choose from (a
// chosen governorate narrows the projects). The rent page: a monthly price, the furnishing, no phases. The lands
// page (batch L1): the use, the price, the area and the utilities — none of a flat's facts.
import type { ReactNode } from 'react'

import { money } from '@/components/units/format'
import { Icon } from '@/components/ui/Icon'
import { RangeSlider } from '@/components/ui/RangeSlider'
import type { FilterOption, UnitFilters, UnitMarket } from '@/lib/api'
import { cx } from '@/lib/cx'

import { activeCount, EMPTY_QUERY, FLOOR_BANDS, toggle, withFilter, type FloorBand, type UnitQuery } from './query'

const PRICE_STEP: Record<UnitMarket, number> = { sale: 50_000, rent: 500, land: 50_000 }

/** Input: the panel's choices, the current query, and where a change goes (the page writes it to the URL). */
type FiltersPanelProps = {
  filters: UnitFilters
  query: UnitQuery
  onChange: (next: UnitQuery) => void
  market?: UnitMarket
  className?: string
}

export function FiltersPanel({ filters, query, onChange, market = 'sale', className }: FiltersPanelProps) {
  const set = (change: Partial<Omit<UnitQuery, 'page'>>) => onChange(withFilter(query, change))
  const rent = market === 'rent'
  const land = market === 'land'
  const step = PRICE_STEP[market]
  const governorates = filters.governorates ?? []
  const projects = (filters.projects ?? []).filter((p) => query.governorates.length === 0 || query.governorates.includes(p.governorate))
  // choosing governorates drops the chosen projects that aren't in them (no hidden filter keeps the list empty)
  const pickGovernorate = (g: string) => {
    const next = toggle(query.governorates, g)
    const inside = new Set((filters.projects ?? []).filter((p) => next.length === 0 || next.includes(p.governorate)).map((p) => p.value))
    set({ governorates: next, projects: query.projects.filter((p) => inside.has(p)) })
  }
  return (
    <div className={className}>
      <div className="mb-1 flex items-center justify-between">
        <h2 className="text-base font-semibold">الفلاتر</h2>
        {activeCount(query) > 0 && (
          <button
            type="button"
            onClick={() => onChange({ ...EMPTY_QUERY, sort: query.sort })}
            className="cursor-pointer text-[12.5px] text-faint underline-offset-4 hover:text-soft hover:underline"
          >
            امسح
          </button>
        )}
      </div>

      {governorates.length > 1 && (
        <Group title="المحافظة">
          <Chips options={governorates} chosen={query.governorates} onToggle={pickGovernorate} counts />
        </Group>
      )}

      {(projects.length > 1 || query.projects.length > 0) && (
        <Group title="المشروع">
          <Chips options={projects} chosen={query.projects} onToggle={(v) => set({ projects: toggle(query.projects, v) })} counts />
        </Group>
      )}

      {land ? (
        <Group title="الاستخدام">
          <Chips options={filters.land_uses ?? []} chosen={query.landUses} onToggle={(v) => set({ landUses: toggle(query.landUses, v) })} counts />
        </Group>
      ) : (
        <Group title="نوع الوحدة">
          <Chips options={filters.unit_types} chosen={query.types} onToggle={(v) => set({ types: toggle(query.types, v) })} counts />
        </Group>
      )}

      {filters.price && filters.price.min < filters.price.max && (
        <Group title={rent ? 'الإيجار الشهري (ج.م)' : 'السعر (ج.م)'}>
          <RangeSlider
            label={rent ? 'الإيجار الشهري' : 'السعر'}
            min={floorTo(filters.price.min, step)}
            max={ceilTo(filters.price.max, step)}
            step={step}
            value={[query.priceMin, query.priceMax]}
            onCommit={(priceMin, priceMax) => set({ priceMin, priceMax })}
            format={money}
          />
        </Group>
      )}

      {filters.area && filters.area.min < filters.area.max && (
        <Group title="المساحة (م²)">
          <RangeSlider
            label="المساحة"
            min={filters.area.min}
            max={filters.area.max}
            step={1}
            value={[query.areaMin, query.areaMax]}
            onCommit={(areaMin, areaMax) => set({ areaMin, areaMax })}
            format={String}
          />
        </Group>
      )}

      {land ? (
        <Group title="المرافق" last>
          <Chips
            options={filters.utilities ?? []}
            chosen={query.utilities ? [query.utilities] : []}
            onToggle={(v) => set({ utilities: query.utilities === v ? null : v })}
            counts
          />
        </Group>
      ) : rent ? (
        <>
          {(filters.furnishings ?? []).length > 0 && (
            <Group title="الفرش">
              <Chips
                options={filters.furnishings ?? []}
                chosen={query.furnishing ? [query.furnishing] : []}
                onToggle={(v) => set({ furnishing: query.furnishing === v ? null : v })}
                counts
              />
            </Group>
          )}
          <Group title="الجنينة">
            <Check label="بجنينة" checked={query.garden} onChange={(garden) => set({ garden })} />
          </Group>
        </>
      ) : (
        <>
          <Group title="المرحلة">
            <Chips
              options={filters.phases.map((p) => ({ ...p, label: p.label.replace('المرحلة ', '') }))}
              chosen={query.phases}
              onToggle={(v) => set({ phases: toggle(query.phases, v) })}
            />
          </Group>

          <Group title="التسليم">
            <Check label="جاهزة للاستلام" checked={query.ready} onChange={(ready) => set({ ready })} />
            <Check label="بجنينة" checked={query.garden} onChange={(garden) => set({ garden })} />
          </Group>
        </>
      )}

      {!land && (
        <>
        <Group title="التشطيب">
          <Chips
            options={filters.finishings}
            chosen={query.finishing ? [query.finishing] : []}
            onToggle={(v) => set({ finishing: query.finishing === v ? null : v })}
          />
        </Group>

        <Group title="الإطلالة">
          <Chips options={filters.views} chosen={query.views} onToggle={(v) => set({ views: toggle(query.views, v) })} />
        </Group>

        <Group title="الدور" last>
          <Chips
            options={(Object.keys(FLOOR_BANDS) as FloorBand[]).map((b) => ({ value: b, label: FLOOR_BANDS[b].label, count: 0 }))}
            chosen={query.floor ? [query.floor] : []}
            onToggle={(v) => set({ floor: query.floor === v ? null : (v as FloorBand) })}
          />
        </Group>
        </>
      )}
    </div>
  )
}

function Group({ title, children, last = false }: { title: string; children: ReactNode; last?: boolean }) {
  return (
    <fieldset className={cx('py-4', !last && 'border-b border-line')}>
      <legend className="float-start mb-2.5 w-full text-[13px] text-soft">{title}</legend>
      <div className="clear-both">{children}</div>
    </fieldset>
  )
}

/** Toggle buttons (aria-pressed): one tap chooses, another tap removes. */
function Chips({ options, chosen, onToggle, counts = false }: {
  options: FilterOption[]
  chosen: string[]
  onToggle: (value: string) => void
  counts?: boolean
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = chosen.includes(o.value)
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onToggle(o.value)}
            className={cx(
              'cursor-pointer rounded-[9px] border px-2.5 py-1.5 text-[13px] transition',
              on ? 'border-bronze bg-bronze/12 text-cream' : 'border-line-strong text-muted hover:border-cream/30 hover:text-soft',
            )}
          >
            {o.label}
            {counts && <span className="ms-1 text-[11.5px] text-faint">{o.count}</span>}
          </button>
        )
      })}
    </div>
  )
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-2.5 py-1 text-[13.5px] text-soft">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="peer sr-only" />
      <span
        aria-hidden
        className={cx(
          'grid size-[18px] place-items-center rounded-[5px] border-[1.5px] transition peer-focus-visible:outline-2 peer-focus-visible:outline-bronze-line',
          checked ? 'border-bronze bg-bronze text-on-bronze' : 'border-line-strong',
        )}
      >
        {checked && <Icon name="check" size={12} strokeWidth={3} />}
      </span>
      {label}
    </label>
  )
}

const floorTo = (n: number, step: number) => Math.floor(n / step) * step
const ceilTo = (n: number, step: number) => Math.ceil(n / step) * step
