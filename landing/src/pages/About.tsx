import { GITHUB } from '../site'
import { Closing } from './Home'

const STACK = [
  ['Agents', 'LangGraph workflows with human approval for refunds'],
  ['AI', 'Groq Llama 3.3 70B, Whisper for voice, rule-based fallbacks when AI is off'],
  ['Shopify', 'One-click OAuth, HMAC-verified, expiring tokens that refresh'],
  ['Data', 'One SQLite database per store, saved to Neon Postgres'],
  ['App', 'Streamlit, FastAPI and an MCP server'],
  ['Quality', '136 automated tests and a 22-scenario agent eval'],
]

export default function About() {
  return (
    <>
      <section className="page-hero">
        <div className="aurora soft" aria-hidden="true"><i className="a1" /><i className="a2" /></div>
        <p className="kicker"><span className="pulse" aria-hidden="true" /> About</p>
        <h1>Built for the <span className="grad">small Indian seller</span></h1>
        <p className="lede">
          Big marketplaces run AI for delivery risk, support and returns in-house. Small sellers can’t, and they lose
          the most on refused COD parcels. SellerPilot packs those tools into one desk.
        </p>
      </section>
      <section className="band" aria-labelledby="stack-h">
        <div className="sec-head">
          <h2 id="stack-h">How it’s built</h2>
          <p className="muted">Open source. Read the code, the tests and the design decisions.</p>
        </div>
        <dl className="stack-list">
          {STACK.map(([k, v]) => (
            <div key={k}><dt className="mono">{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
        <a className="btn btn-line" href={GITHUB}>View the code on GitHub</a>
      </section>
      <Closing title="See it on your own orders." />
    </>
  )
}
