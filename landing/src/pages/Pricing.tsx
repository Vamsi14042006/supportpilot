import { APP, PLANS } from '../site'
import { Closing } from './Home'

const FAQ = [
  ['How does the free trial work?', 'Growth and Pro start with a 14-day free trial from inside the app. No card needed.'],
  ['Can I pay online?', 'Not yet. Online payment isn’t open, so you can start on Free or a trial today.'],
  ['What counts as an AI customer reply?', 'Each reply the support agent writes to a customer in a month, across your stores.'],
  ['What if my store can’t connect to Shopify?', 'Upload a CSV of orders instead. The app shows Shopify’s reason when access is blocked.'],
]

export default function Pricing() {
  return (
    <>
      <section className="page-hero">
        <div className="aurora soft" aria-hidden="true"><i className="a1" /><i className="a2" /></div>
        <p className="kicker"><span className="pulse" aria-hidden="true" /> Pricing</p>
        <h1>Start free. <span className="grad">Grow when you’re ready.</span></h1>
        <p className="lede">Paid plans start with a 14-day free trial in the app.</p>
      </section>
      <section className="band" aria-label="Plans">
        <div className="plans">
          {PLANS.map((p) => (
            <article key={p.name} className={`plan ${p.name === 'Growth' ? 'hot' : ''}`}>
              {p.name === 'Growth' && <span className="plan-flag">14-day free trial</span>}
              <h3>{p.name}</h3>
              <p className="plan-price"><span className="num">{p.price}</span><span className="muted">{p.per || ' forever'}</span></p>
              <ul>
                <li><b className="num">{p.stores}</b> store{p.stores === '1' ? '' : 's'}</li>
                <li><b className="num">{p.orders}</b> orders</li>
                <li><b className="num">{p.replies}</b> AI customer replies a month</li>
              </ul>
              <a className={`btn ${p.name === 'Growth' ? 'btn-accent' : 'btn-line'}`} href={APP}>
                {p.name === 'Free' ? 'Start free' : `Try ${p.name}`}
              </a>
            </article>
          ))}
        </div>
      </section>
      <section className="band" aria-labelledby="faq-h">
        <div className="sec-head"><h2 id="faq-h">Questions</h2></div>
        <div className="faq">
          {FAQ.map(([q, a]) => (
            <details key={q}>
              <summary>{q}</summary>
              <p className="muted">{a}</p>
            </details>
          ))}
        </div>
      </section>
      <Closing title="Try it free today." />
    </>
  )
}
