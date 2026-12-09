import Moments from '../Moments'
import { Closing } from './Home'

const FEATURES = [
  {
    tag: 'COD risk review',
    title: 'Every cash-on-delivery order, checked before you pack it',
    body: 'Each COD order gets a score from your own history: past refusals in that PIN code, the buyer’s record, and whether the address has a flat number or only a landmark. You see the reasons in plain words and the next step.',
    points: ['Transparent points, not a black box', 'Hold, confirm on WhatsApp, or ship', 'Tags the order in Shopify after you approve'],
    visual: (
      <div className="vis">
        <div className="vis-row"><span className="mono">#1001</span><span>Vijayawada</span><span className="pill-o">Medium 40</span></div>
        <div className="vis-row"><span className="mono">#0994</span><span>Guntur</span><span className="pill-r">High 75</span></div>
        <div className="vis-row"><span className="mono">#0990</span><span>Nellore</span><span className="pill-o">Medium 45</span></div>
        <div className="vis-row"><span className="mono">#0986</span><span>Hyderabad</span><span className="pill-b">Low 10</span></div>
        <p className="vis-cap">Sample queue</p>
      </div>
    ),
  },
  {
    tag: 'Customer replies',
    title: 'Answers customers in their language, from their real order',
    body: 'The support agent reads the order before it replies, follows your refund rules exactly, and replies in Telugu, Hindi, Tamil or English. Refunds above your limit wait for you.',
    points: ['Order tracking, cancellations, refunds', 'Your rules, enforced in code', 'Big refunds always come to you'],
    visual: (
      <div className="vis">
        <div className="bubble in" lang="hi">मेरा ऑर्डर #0987 कब आएगा?</div>
        <div className="bubble out" lang="hi">आपका ऑर्डर #0987 Delhivery से भेजा गया है, गुरुवार तक पहुँच जाएगा।</div>
        <p className="vis-cap">Sample conversation</p>
      </div>
    ),
  },
  {
    tag: 'Return insights',
    title: 'Finds why products come back, and the listing fix',
    body: 'SellerPilot groups every return reason by product, finds the main cause, and writes the change to your listing. Savings are shown as estimates, with how they were worked out.',
    points: ['Root cause per product', 'Ready-to-paste listing fix', 'Small samples are flagged, not over-read'],
    visual: (
      <div className="vis">
        <div className="vis-bar"><span>Size / fit</span><i style={{ width: '49%' }} /></div>
        <div className="vis-bar"><span>Defect / quality</span><i style={{ width: '25%' }} /></div>
        <div className="vis-bar"><span>Not as described</span><i style={{ width: '15%' }} /></div>
        <div className="vis-bar"><span>Damaged in transit</span><i style={{ width: '8%' }} /></div>
        <p className="vis-cap">Share of returns by reason, sample store</p>
      </div>
    ),
  },
  {
    tag: 'Ask SellerPilot',
    title: 'Ask in plain words, or say it out loud',
    body: '“Which COD orders need attention today?” “Why are shoes returned?” Answers come from your own orders, read-only. When it suggests a change, it shows the store, the orders and the change, and waits for your confirm.',
    points: ['Voice or text', 'Read-only answers', 'Writes only after you confirm'],
    visual: (
      <div className="vis">
        <p className="query">Tag the risky COD orders in Shopify</p>
        <div className="confirm-card">
          <b>Confirm</b>
          <span>Store: Weavers’ Lane</span>
          <span>Change: add tag cod-verify</span>
          <span>Orders: #0994, #1001</span>
        </div>
        <p className="vis-cap">Sample confirm step</p>
      </div>
    ),
  },
]

export default function Product() {
  return (
    <>
      <section className="page-hero">
        <div className="aurora soft" aria-hidden="true"><i className="a1" /><i className="a2" /></div>
        <p className="kicker"><span className="pulse" aria-hidden="true" /> Product</p>
        <h1>An operations desk for <span className="grad">every order</span></h1>
        <p className="lede">Four AI helpers that work on your Shopify orders. Each one explains itself, and none of them acts without you.</p>
      </section>

      {FEATURES.map((f, i) => (
        <section key={f.tag} className={`feature ${i % 2 ? 'flip' : ''}`} aria-labelledby={`f-${i}`}>
          <div className="feature-copy">
            <p className="slip-tag mono">{f.tag}</p>
            <h2 id={`f-${i}`}>{f.title}</h2>
            <p className="muted">{f.body}</p>
            <ul className="ticks">{f.points.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
          {f.visual}
        </section>
      ))}

      <section className="band" aria-labelledby="moments-h">
        <div className="sec-head">
          <h2 id="moments-h">What it looks like on a busy day</h2>
          <p className="muted">Sample output from the app.</p>
        </div>
        <Moments />
      </section>
      <Closing title="See your own orders in SellerPilot." />
    </>
  )
}
