import { useState } from 'react'
import OrderJourney from '../OrderJourney'
import Moments from '../Moments'
import { APP } from '../site'

export default function Home() {
  const [focusSignal, setFocusSignal] = useState(0)
  return (
    <>
      <section className="hero">
        <div className="aurora" aria-hidden="true"><i className="a1" /><i className="a2" /><i className="a3" /></div>
        <div className="hero-copy">
          <p className="kicker"><span className="pulse" aria-hidden="true" /> AI operations for Shopify sellers in India</p>
          <h1>Catch risky <span className="grad">COD orders</span> before they ship.</h1>
          <p className="lede">
            SellerPilot helps Shopify sellers review cash-on-delivery orders, answer customers, and understand why
            products come back.
          </p>
          <div className="ctas">
            <a className="btn btn-accent btn-lg" href={APP}>Open SellerPilot</a>
            <button type="button" className="btn btn-line btn-lg" onClick={() => setFocusSignal((n) => n + 1)}>
              Try a sample order
            </button>
          </div>
          <p className="fine">Free plan. The order on this page is sample data and connects to nothing.</p>
        </div>
        <div className="stage3d">
          <span className="float f1" aria-hidden="true">Risk 40/100 · confirm first</span>
          <span className="float f2" aria-hidden="true">WhatsApp draft · EN · हिन्दी · తెలుగు</span>
          <span className="float f3" aria-hidden="true">Shopify tag · cod-verify</span>
          <OrderJourney focusSignal={focusSignal} />
        </div>
      </section>

      <section className="band" aria-labelledby="moments-h">
        <div className="sec-head">
          <h2 id="moments-h">The same desk, three more times a day</h2>
          <p className="muted">Sample output from the app, on the same kind of orders.</p>
        </div>
        <Moments />
        <div className="more-links">
          <a className="btn btn-line" href="#product">See everything it does</a>
          <a className="link-arrow" href="#how-it-works">How it connects to Shopify</a>
        </div>
      </section>

      <Closing />
    </>
  )
}

export function Closing({ title = 'Check tomorrow’s COD orders tonight.' }: { title?: string }) {
  return (
    <section className="closing" aria-label="Get started">
      <h2>{title}</h2>
      <a className="btn btn-accent btn-lg" href={APP}>Open SellerPilot</a>
    </section>
  )
}
