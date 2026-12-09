/* Three sample product moments, shared by Home and Product. */
export default function Moments() {
  return (
    <div className="moment-grid">
      <article className="slip slip-chat">
        <p className="slip-tag mono">Customer reply · Telugu</p>
        <div className="bubble in" lang="te">
          నా ఆర్డర్ #0987 ఎప్పుడు వస్తుంది?
        </div>
        <div className="bubble out" lang="te">
          మీ ఆర్డర్ #0987 Delhivery ద్వారా పంపబడింది. గురువారం నాటికి మీకు చేరుతుంది.
        </div>
        <p className="slip-foot muted small">
          Answered from the live order, in the language the customer wrote in: Telugu, Hindi, Tamil or English.
        </p>
      </article>
      <article className="slip slip-return">
        <p className="slip-tag mono">Return insight · last 180 days</p>
        <p className="big-stat">
          <span className="num">47%</span> of Running Shoes came back
        </p>
        <div className="bar" role="img" aria-label="47 percent returned, mostly for size and fit">
          <span style={{ width: '47%' }} />
        </div>
        <p className="small">Most reasons say “runs small”.</p>
        <div className="fix">
          <span className="mono small">Listing fix</span>
          <p>“Runs small. If you’re between sizes, order one size up.”</p>
        </div>
        <p className="slip-foot muted small">Sample store. Savings shown in the app are labelled as estimates.</p>
      </article>
      <article className="slip slip-ask">
        <p className="slip-tag mono">Ask SellerPilot</p>
        <p className="query">Which COD orders need attention today?</p>
        <table className="mini">
          <caption className="sr-only">COD orders that need attention (sample)</caption>
          <thead>
            <tr>
              <th scope="col">Order</th>
              <th scope="col">City</th>
              <th scope="col">Amount</th>
              <th scope="col">Why</th>
            </tr>
          </thead>
          <tbody>
            <tr><td className="mono">#1001</td><td>Vijayawada</td><td className="num">₹1,499</td><td>no flat number</td></tr>
            <tr><td className="mono">#0994</td><td>Guntur</td><td className="num">₹2,299</td><td>buyer refused 2 earlier</td></tr>
            <tr><td className="mono">#0990</td><td>Nellore</td><td className="num">₹899</td><td>landmark-only address</td></tr>
          </tbody>
        </table>
        <p className="slip-foot muted small">Read-only answers from your own orders. Changes need your confirm.</p>
      </article>
    </div>
  )
}
