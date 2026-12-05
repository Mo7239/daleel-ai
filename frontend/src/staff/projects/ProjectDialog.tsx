// "مشروع جديد": the market first (3 cards; fixed afterwards), then the name, developer, place and the listings'
// prefix. A sale project also gives its construction status and expected delivery. Its pin on the map is required
// (batch T1): a pasted Google Maps link, or a click on the map. After it: upload its first PDF.
// "عدّل" (`editing`): the same form filled in, everything but the market and the prefix (listing codes use it).
import { useState } from 'react'

import { PlacePicker } from '@/components/map/PlacePicker'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { GOVERNORATES, isApiError, type ConstructionStatus, type Market, type Pin, type PlacesApi, type ProjectRow, type ProjectsApi } from '@/lib/api'
import { pinIn } from '@/lib/api/places'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'

const MARKETS: { key: Market; label: string; hint: string }[] = [
  { key: 'sale', label: 'تمليك', hint: 'شقق وفيلات للبيع: سعر إجمالي وتقسيط' },
  { key: 'rent', label: 'إيجار', hint: 'إيجار شهري: تأمين وأقل مدة ومفروشة ولا لأ' },
  { key: 'land', label: 'أراضي', hint: 'قطع أرض للبنا: سعر المتر ونسبة البناء' },
]
const CONSTRUCTION: { key: ConstructionStatus; label: string }[] = [
  { key: 'ready', label: 'جاهز للاستلام' },
  { key: 'under_construction', label: 'تحت الإنشاء' },
  { key: 'off_plan', label: 'على الخريطة' },
]
const box = 'mt-1.5 h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60'
const lbl = 'block text-[13px] text-soft'

type Props = { api: ProjectsApi; places: PlacesApi; editing?: ProjectRow; onClose: () => void; onDone: (row: ProjectRow) => void }

export function ProjectDialog({ api, places, editing, onClose, onDone }: Props) {
  const [market, setMarket] = useState<Market | null>(editing?.market ?? null)
  const [name, setName] = useState(editing?.name ?? '')
  const [developer, setDeveloper] = useState(editing?.developer ?? '')
  const [governorate, setGovernorate] = useState(editing?.governorate ?? '')
  const [city, setCity] = useState(editing?.city ?? '')
  const [area, setArea] = useState(editing?.area ?? '')
  const [prefix, setPrefix] = useState(editing?.prefix ?? '')
  const [feddan, setFeddan] = useState(editing?.total_area_feddan != null ? String(editing.total_area_feddan) : '')
  const [construction, setConstruction] = useState<ConstructionStatus | ''>(editing?.construction ?? '')
  const [delivery, setDelivery] = useState(editing?.delivery ?? '')
  const [pin, setPin] = useState<Pin | null>(editing?.pin ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const sale = market === 'sale'
  const missing = [
    ...(!market ? ['نوع المشروع'] : []),
    ...(name.trim().length < 2 ? ['الاسم'] : []),
    ...(developer.trim().length < 2 ? ['المطوّر'] : []),
    ...(!governorate ? ['المحافظة'] : []),
    ...(city.trim().length < 2 ? ['المدينة'] : []),
    ...(area.trim().length < 2 ? ['المنطقة'] : []),
    ...(!editing && !/^[A-Z]{2,3}$/.test(prefix) ? ['كود الإعلانات (حرفين أو 3)'] : []),
    ...(sale && !construction ? ['حالة المشروع'] : []),
    ...(sale && !delivery ? ['ميعاد الاستلام'] : []),
    ...(!pin ? ['مكانه على الخريطة'] : []),
  ]

  const save = async () => {
    if (missing.length || !market) return
    setBusy(true)
    setError(null)
    const fields = {
      name: name.trim(),
      developer: developer.trim(),
      governorate,
      city: city.trim(),
      area: area.trim(),
      total_area_feddan: feddan.trim() || null,
      construction: sale ? construction || null : null,
      delivery: sale ? delivery || null : null,
      place: pin ? pinIn(pin) : null,
    }
    try {
      onDone(editing ? await api.edit(editing.code, fields) : await api.create({ ...fields, market, prefix }))
    } catch (e) {
      setError(isApiError(e) ? e.message : editing ? 'مقدرناش نحفظ التعديل. جرّب تاني.' : 'مقدرناش نضيف المشروع. جرّب تاني.')
      setBusy(false)
    }
  }

  return (
    <Modal title={editing ? `عدّل ${editing.name}` : 'مشروع جديد'} busy={busy} wide onClose={onClose}>
      {editing ? (
        <p className="mt-4 rounded-xl border border-line-strong px-4 py-3 text-[13px] leading-6 text-soft">
          النوع: <b className="text-cream">{editing.market_ar}</b> · كود الإعلانات: <b dir="ltr" className="text-cream">{editing.example_code}</b>
          <span className="block text-[12px] text-faint">النوع والكود مبيتغيروش، لأن إعلانات المشروع وأسعاره ماشية عليهم.</span>
        </p>
      ) : (
      <fieldset className="mt-4">
        <legend className={lbl}>نوع المشروع</legend>
        <div className="mt-2 grid gap-2.5 sm:grid-cols-3">
          {MARKETS.map((m) => (
            <button key={m.key} type="button" aria-pressed={market === m.key} onClick={() => setMarket(m.key)} className={cx('cursor-pointer rounded-2xl border p-3.5 text-start transition', market === m.key ? 'border-bronze/60 bg-bronze/8' : 'border-line-strong hover:bg-cream/4')}>
              <b className={cx('block text-[15px]', market === m.key && 'text-bronze')}>{m.label}</b>
              <span className="mt-1 block text-[12px] leading-5 text-faint">{m.hint}</span>
            </button>
          ))}
        </div>
        <p className="mt-2 text-[12px] text-faint">النوع مبيتغيرش بعد ما المشروع يتعمل. الكمبوند اللي فيه تمليك وإيجار بيتعمل مشروعين.</p>
      </fieldset>
      )}
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className={lbl}>
          اسم المشروع
          <input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="ريحانة · إيجار" className={box} />
        </label>
        <label className={lbl}>
          المطوّر
          <input value={developer} maxLength={120} onChange={(e) => setDeveloper(e.target.value)} className={box} />
        </label>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <label className={lbl}>
          المحافظة
          <select value={governorate} onChange={(e) => setGovernorate(e.target.value)} className={box}>
            <option value="" disabled>
              اختار
            </option>
            {GOVERNORATES.map(([code, ar]) => (
              <option key={code} value={code}>
                {ar}
              </option>
            ))}
          </select>
        </label>
        <label className={lbl}>
          المدينة
          <input value={city} maxLength={60} onChange={(e) => setCity(e.target.value)} placeholder="طلخا" className={box} />
        </label>
        <label className={lbl}>
          المنطقة
          <input value={area} maxLength={80} onChange={(e) => setArea(e.target.value)} placeholder="طريق المنصورة طلخا" className={box} />
        </label>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {!editing && (
        <label className={lbl}>
          كود الإعلانات
          <input value={prefix} dir="ltr" maxLength={3} onChange={(e) => setPrefix(e.target.value.toUpperCase().replace(/[^A-Z]/g, ''))} placeholder="RR" className={cx(box, 'uppercase')} />
          <span className="mt-1 block text-[12px] text-faint">حرفين أو 3 بالإنجليزي، والإعلانات بتاخد {prefix || 'RR'}-001 و {prefix || 'RR'}-002…</span>
        </label>
        )}
        <label className={lbl}>
          مساحة المشروع بالفدان <span className="text-faint">· اختياري</span>
          <input value={feddan} dir="ltr" inputMode="decimal" onChange={(e) => setFeddan(e.target.value.replace(/[^\d.]/g, ''))} className={box} />
        </label>
      </div>
      {sale && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className={lbl}>
            حالة المشروع
            <select value={construction} onChange={(e) => setConstruction(e.target.value as ConstructionStatus)} className={box}>
              <option value="" disabled>
                اختار
              </option>
              {CONSTRUCTION.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.label}
                </option>
              ))}
            </select>
          </label>
          <label className={lbl}>
            الاستلام المتوقع
            <input type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} className={box} />
          </label>
        </div>
      )}
      <fieldset className="mt-4">
        <legend className={lbl}>مكان المشروع على الخريطة</legend>
        <p className="mt-1 text-[12px] text-faint">كل وحدات المشروع بتاخد المكان ده، إلا الوحدة اللي يتحطلها مكان خاص بيها.</p>
        <PlacePicker pin={pin} onChange={setPin} resolve={places.resolve} label="خريطة: مكان المشروع" className="mt-2" />
      </fieldset>
      {!editing && (
        <p className="mt-4 rounded-xl border border-bronze/25 bg-bronze/5 px-4 py-3 text-[13px] leading-6 text-soft">
          بعد ما تضيفه: ارفع أول مستند عربي للمشروع من "المستندات". أول ما يجهز، المشروع بيظهر في قايمة إضافة الإعلانات.
        </p>
      )}
      {error && <Alert className="mt-3">{error}</Alert>}
      {missing.length > 0 && <p className="mt-3 text-[13px] text-muted">ناقص: {missing.join('، ')}</p>}
      <div className="mt-4 flex gap-3">
        <Button fit loading={busy} disabled={missing.length > 0} onClick={() => void save()}>
          {editing ? 'احفظ التعديل' : 'أضف المشروع'}
        </Button>
        <Button fit variant="secondary" disabled={busy} onClick={onClose}>
          إلغاء
        </Button>
      </div>
    </Modal>
  )
}
