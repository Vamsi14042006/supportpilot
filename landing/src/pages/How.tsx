import { Closing } from './Home'

export default function How() {
  return (
    <>
      <section className="page-hero">
        <div className="aurora soft" aria-hidden="true"><i className="a1" /><i className="a2" /></div>
        <p className="kicker"><span className="pulse" aria-hidden="true" /> How it works</p>
        <h1>From store address to <span className="grad">checked orders</span></h1>
        <p className="lede">Connecting takes about a minute. After that, every new order is checked as it arrives.</p>
      </section>

      <section className="band" aria-labelledby="connect-h">
        <div className="sec-head"><h2 id="connect-h">Connect your store</h2></div>
        <ol className="flow">
          <li>
            <span className="flow-n">1</span>
            <h3>Enter your store address</h3>
            <div className="fake-input" aria-hidden="true"><span>your-store</span><span className="muted">.myshopify.com</span></div>
          </li>
          <li>
            <span className="flow-n">2</span>
            <h3>Approve access on Shopify</h3>
            <p className="small muted">Read orders, add order tags, read customers. Nothing else.</p>
          </li>
          <li>
            <span className="flow-n">3</span>
            <h3>Orders import</h3>
            <p className="small muted">Existing orders come in, then new ones every 30 seconds.</p>
          </li>
        </ol>
        <p className="caveat">
          Live access depends on Shopify’s permissions for the app, including access to protected customer data. Not
          every store can connect today; when Shopify blocks access, the app shows Shopify’s reason. No Shopify? Upload
          a CSV of orders instead.
        </p>
      </section>

      <section className="band" aria-labelledby="life-h">
        <div className="sec-head"><h2 id="life-h">What happens to each order</h2></div>
        <ol className="timeline">
          <li><b>Order arrives</b><span className="muted">From Shopify within 30 seconds, or from your CSV.</span></li>
          <li><b>Risk is scored</b><span className="muted">COD orders get points for missing flat numbers, landmark-only addresses, refusal history and buyer history.</span></li>
          <li><b>You see what needs you</b><span className="muted">The Today screen lists risky orders, refunds to approve and anything that failed.</span></li>
          <li><b>You decide</b><span className="muted">Copy the WhatsApp confirmation, approve the Shopify tag, or ship it.</span></li>
          <li><b>It’s recorded</b><span className="muted">Every action shows whether it was drafted, written to Shopify, or failed.</span></li>
        </ol>
      </section>

      <section className="band" aria-labelledby="safe-h">
        <div className="sec-head"><h2 id="safe-h">You stay in control</h2></div>
        <div className="safe-grid">
          <div className="slip"><h3>Nothing sends itself</h3><p className="muted small">WhatsApp messages open ready to send. You press send.</p></div>
          <div className="slip"><h3>No money moves</h3><p className="muted small">Approving a refund records your decision and tells the customer. You refund in Shopify.</p></div>
          <div className="slip"><h3>Your data stays yours</h3><p className="muted small">Each store has its own database. Every request checks that the store is yours.</p></div>
          <div className="slip"><h3>Keys are encrypted</h3><p className="muted small">Shopify access tokens are encrypted at rest and refresh themselves.</p></div>
        </div>
      </section>
      <Closing title="Connect your store in a minute." />
    </>
  )
}
