import { useEffect, useRef, useState } from 'react'

/* Sample order #1001. Everything here is illustrative and stays in the browser: no network calls. */
type Lang = 'en' | 'hi' | 'te'
type Step = 1 | 2 | 3

const LANGS: { id: Lang; label: string; long: string }[] = [
  { id: 'en', label: 'English', long: 'English' },
  { id: 'hi', label: 'हिन्दी', long: 'Hindi' },
  { id: 'te', label: 'తెలుగు', long: 'Telugu' },
]

const DRAFTS: Record<Lang, string> = {
  en:
    "Hi Lakshmi, thank you for your order #1001 (Kalamkari cotton saree, ₹1,499) from Weavers' Lane. " +
    'Please reply YES to confirm your Cash on Delivery order, and send your flat or house number so the courier can find you.',
  hi:
    "नमस्ते लक्ष्मी जी, Weavers' Lane से आपके ऑर्डर #1001 (कलमकारी कॉटन साड़ी, ₹1,499) के लिए धन्यवाद। " +
    'कैश ऑन डिलीवरी ऑर्डर पक्का करने के लिए कृपया YES लिखें, और अपना फ़्लैट या मकान नंबर भेजें ताकि कूरियर आप तक पहुँच सके।',
  te:
    "నమస్తే లక్ష్మి గారు, Weavers' Lane లో మీ ఆర్డర్ #1001 (కలంకారీ కాటన్ చీర, ₹1,499) కి ధన్యవాదాలు. " +
    'మీ క్యాష్ ఆన్ డెలివరీ ఆర్డర్‌ను నిర్ధారించడానికి దయచేసి YES అని పంపండి, కొరియర్ మిమ్మల్ని చేరుకోవడానికి మీ ఫ్లాట్ లేదా ఇంటి నంబర్ కూడా పంపండి.',
}

const SIGNALS = [
  { pts: '+20', title: 'No flat or house number', body: 'The courier has a street and a landmark, but not a door.' },
  { pts: '+10', title: 'The address is a landmark', body: '“Near Benz Circle” covers a busy junction, not one building.' },
  {
    pts: '+10',
    title: 'First order from this buyer',
    body: 'No history yet. That is not a bad sign, only less evidence, so a quick confirmation settles it.',
  },
  {
    pts: '±0',
    title: 'PIN 520010: too few past COD orders',
    body: 'Not enough deliveries here to judge the area, so it neither raises nor lowers the score.',
  },
]

const STEPS: { n: Step; label: string; short: string }[] = [
  { n: 1, label: 'Inspect the order', short: 'Inspect' },
  { n: 2, label: 'Review the risk', short: 'Review risk' },
  { n: 3, label: 'Prepare the action', short: 'Prepare action' },
]

async function copyText(text: string, fallbackEl: HTMLTextAreaElement | null): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    if (!fallbackEl) return false
    fallbackEl.select()
    try {
      return document.execCommand('copy')
    } catch {
      return false
    }
  }
}

export default function OrderJourney({ focusSignal }: { focusSignal: number }) {
  const [step, setStep] = useState<Step>(1)
  const [reviewed, setReviewed] = useState(false)
  const [lang, setLang] = useState<Lang>('en')
  const [drafts, setDrafts] = useState<Record<Lang, string>>(DRAFTS)
  const [copied, setCopied] = useState<Record<Lang, 'idle' | 'copied' | 'failed'>>({ en: 'idle', hi: 'idle', te: 'idle' })
  const [approved, setApproved] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const stepRefs = useRef<(HTMLButtonElement | null)[]>([])

  useEffect(() => {
    if (focusSignal > 0) {
      rootRef.current?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' })
      stepRefs.current[0]?.focus({ preventScroll: true })
      setStep(1)
    }
  }, [focusSignal])

  const go = (s: Step) => {
    if (s >= 2) setReviewed(true)
    setStep(s)
  }

  const onStepKey = (e: React.KeyboardEvent, i: number) => {
    const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!dir) return
    e.preventDefault()
    const j = (i + dir + STEPS.length) % STEPS.length
    stepRefs.current[j]?.focus()
    go(STEPS[j].n)
  }

  const reset = () => {
    setStep(1)
    setReviewed(false)
    setLang('en')
    setDrafts(DRAFTS)
    setCopied({ en: 'idle', hi: 'idle', te: 'idle' })
    setApproved(false)
    stepRefs.current[0]?.focus()
  }

  const copy = async () => {
    const ok = await copyText(drafts[lang], textRef.current)
    setCopied((c) => ({ ...c, [lang]: ok ? 'copied' : 'failed' }))
  }

  const status = approved
    ? { tone: 'done', text: 'Tag cod-verify applied in this preview · hold until the buyer replies YES' }
    : reviewed
      ? { tone: 'warn', text: 'Needs confirmation before dispatch' }
      : { tone: 'new', text: 'New order · not reviewed yet' }

  return (
    <div className="journey" ref={rootRef} id="sample" aria-label="Sample order walkthrough">
      <div className="manifest-head">
        <div className="mh-left">
          <span className="sample-label">Sample data</span>
          <span className="mono order-no">#1001</span>
        </div>
        <div className="barcode" aria-hidden="true" />
        <button type="button" className="link-btn" onClick={reset}>
          Reset sample
        </button>
      </div>

      <div className="order-band">
        <dl className="kv">
          <div><dt>Amount</dt><dd className="num">₹1,499</dd></div>
          <div><dt>Payment</dt><dd>Cash on delivery</dd></div>
          <div><dt>City</dt><dd>Vijayawada, AP</dd></div>
        </dl>
        <div className="tags" aria-live="polite">
          <span className="tag-label mono">Shopify tags</span>
          {approved ? (
            <span className="chip chip-tag">cod-verify <em>preview</em></span>
          ) : (
            <span className="chip chip-empty">none</span>
          )}
        </div>
      </div>

      <p className={`order-status s-${status.tone}`} role="status">
        <span className="dot" aria-hidden="true" />
        {status.text}
      </p>

      <div className="stepper" role="tablist" aria-label="Steps">
        {STEPS.map((s, i) => (
          <button
            key={s.n}
            ref={(el) => {
              stepRefs.current[i] = el
            }}
            role="tab"
            id={`step-tab-${s.n}`}
            aria-selected={step === s.n}
            aria-controls={`step-panel-${s.n}`}
            tabIndex={step === s.n ? 0 : -1}
            className={`step-btn ${step === s.n ? 'on' : ''} ${s.n < step || (s.n === 2 && reviewed) ? 'seen' : ''}`}
            onClick={() => go(s.n)}
            onKeyDown={(e) => onStepKey(e, i)}
          >
            <span className="mono step-n">0{s.n}</span>
            <span className="step-l">
              <span className="long">{s.label}</span>
              <span className="short">{s.short}</span>
            </span>
          </button>
        ))}
      </div>

      <div className="panels">
        {step === 1 && (
          <section className="panel" role="tabpanel" id="step-panel-1" aria-labelledby="step-tab-1">
            <div className="receipt">
              <Row k="Order" v={<span className="mono">#1001 · placed 10:42 (sample)</span>} />
              <Row k="Customer" v="Lakshmi K. · first order" />
              <Row k="Item" v="Kalamkari cotton saree × 1" />
              <Row k="Amount" v={<span className="num strong">₹1,499</span>} />
              <Row k="Payment" v="Cash on delivery" />
              <Row
                k="Ship to"
                v={
                  <span className="addr">
                    <mark className="gap-mark">flat / house no. missing</mark> Near Benz Circle, Labbipet, Vijayawada,
                    Andhra Pradesh 520010
                  </span>
                }
              />
            </div>
            <p className="panel-note">Looks routine. Before you pack it, let SellerPilot check it.</p>
            <button type="button" className="btn btn-accent" onClick={() => go(2)}>
              Review the risk
            </button>
          </section>
        )}

        {step === 2 && (
          <section className="panel reveal" role="tabpanel" id="step-panel-2" aria-labelledby="step-tab-2">
            <div className="score-row">
              <div className="score" role="img" aria-label="Risk score 40 out of 100, medium">
                <span className="num">40</span>
                <span className="of">/100</span>
              </div>
              <div>
                <p className="score-verdict">Medium risk: confirm first</p>
                <p className="muted small">Transparent points, the same rules as the app. 35 or more means confirm before dispatch.</p>
              </div>
            </div>
            <ol className="signals">
              {SIGNALS.map((s, i) => (
                <li key={s.title} style={{ ['--i' as string]: i }}>
                  <span className="mono pts">{s.pts}</span>
                  <span>
                    <strong>{s.title}</strong>
                    <span className="muted"> {s.body}</span>
                  </span>
                </li>
              ))}
            </ol>
            <p className="recommend">
              <strong>Recommended:</strong> hold dispatch, confirm on WhatsApp, and ask for the flat number.
            </p>
            <button type="button" className="btn btn-accent" onClick={() => go(3)}>
              Prepare the action
            </button>
          </section>
        )}

        {step === 3 && (
          <section className="panel reveal" role="tabpanel" id="step-panel-3" aria-labelledby="step-tab-3">
            <div className="draft-head">
              <h3 className="panel-title">WhatsApp confirmation draft</h3>
              <div className="langs" role="radiogroup" aria-label="Draft language">
                {LANGS.map((l) => (
                  <button
                    key={l.id}
                    type="button"
                    role="radio"
                    aria-checked={lang === l.id}
                    aria-label={l.long}
                    className={`lang ${lang === l.id ? 'on' : ''}`}
                    onClick={() => setLang(l.id)}
                    lang={l.id}
                  >
                    {l.label}
                  </button>
                ))}
              </div>
            </div>
            <label className="sr-only" htmlFor="draft">
              Draft message in {LANGS.find((l) => l.id === lang)?.long}
            </label>
            <textarea
              id="draft"
              ref={textRef}
              className="draft"
              lang={lang}
              value={drafts[lang]}
              rows={5}
              onChange={(e) => {
                const v = e.target.value
                setDrafts((d) => ({ ...d, [lang]: v }))
                setCopied((c) => ({ ...c, [lang]: 'idle' }))
              }}
            />
            <div className="row-actions">
              <button type="button" className="btn btn-ink" onClick={copy}>
                Copy draft
              </button>
              <span className={`state state-${copied[lang]}`} aria-live="polite">
                {copied[lang] === 'copied' && 'Copied to your clipboard. Not sent: paste it in WhatsApp yourself.'}
                {copied[lang] === 'failed' && 'Couldn’t copy automatically. Select the text and copy it.'}
                {copied[lang] === 'idle' && 'Draft only. Nothing is sent from this page.'}
              </span>
            </div>

            <div className="approve">
              <div>
                <p className="approve-title">Tag #1001 in Shopify</p>
                <p className="muted small">
                  Adds <span className="mono">cod-verify</span> so your packers hold it. In the app this needs your
                  approval; here it only changes the preview.
                </p>
              </div>
              {approved ? (
                <div className="approved" role="status">
                  <span className="mono">✓</span> Approved by you · applied in preview only
                  <button type="button" className="link-btn" onClick={() => setApproved(false)}>
                    Undo
                  </button>
                </div>
              ) : (
                <button type="button" className="btn btn-accent" onClick={() => setApproved(true)}>
                  Approve tag (preview)
                </button>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  )
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="r">
      <span className="rk">{k}</span>
      <span className="rl" aria-hidden="true" />
      <span className="rv">{v}</span>
    </div>
  )
}
