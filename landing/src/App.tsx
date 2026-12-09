import { useEffect, useState } from 'react'
import { APP, GITHUB, PAGES, type PageId } from './site'
import Home from './pages/Home'
import Product from './pages/Product'
import How from './pages/How'
import Pricing from './pages/Pricing'
import About from './pages/About'

const VIEWS: Record<PageId, () => React.JSX.Element> = {
  home: Home, product: Product, 'how-it-works': How, pricing: Pricing, about: About,
}

function fromHash(): PageId {
  const h = location.hash.replace('#', '')
  return (PAGES.some((p) => p.id === h) ? h : 'home') as PageId
}

export default function App() {
  const [page, setPage] = useState<PageId>(fromHash)
  const [menu, setMenu] = useState(false)

  useEffect(() => {
    const on = () => {
      const next = fromHash()
      setPage(next)
      setMenu(false)
      window.scrollTo({ top: 0 })
      document.getElementById('main')?.focus({ preventScroll: true })
    }
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])

  useEffect(() => {
    document.title = PAGES.find((p) => p.id === page)!.title
  }, [page])

  const View = VIEWS[page]
  return (
    <>
      <a
        className="skip"
        href="#home"
        onClick={(e) => {
          e.preventDefault()
          document.getElementById('main')?.focus()
        }}
      >
        Skip to content
      </a>
      <header className="top">
        <a className="wordmark" href="#home" aria-label="SellerPilot home">
          <span className="wm">Seller<span>Pilot</span></span>
        </a>
        <nav id="site-nav" className={menu ? 'open' : ''} aria-label="Site">
          {PAGES.map((p) => (
            <a key={p.id} href={`#${p.id}`} aria-current={page === p.id ? 'page' : undefined}>
              {p.label}
            </a>
          ))}
        </nav>
        <a className="btn btn-ink btn-sm top-cta" href={APP}>Open SellerPilot</a>
        <button
          type="button"
          className="menu-btn"
          aria-expanded={menu}
          aria-controls="site-nav"
          aria-label={menu ? 'Close menu' : 'Open menu'}
          onClick={() => setMenu((m) => !m)}
        >
          <span aria-hidden="true" />
        </button>
      </header>

      <main id="main" tabIndex={-1} key={page} className="page-enter">
        <View />
      </main>

      <footer className="foot">
        <div className="foot-brand">
          <span className="wordmark"><span className="wm">Seller<span>Pilot</span></span></span>
          <p className="muted small">Orders, names and amounts on this site are sample data.</p>
        </div>
        <nav aria-label="Footer">
          {PAGES.map((p) => <a key={p.id} href={`#${p.id}`}>{p.label}</a>)}
          <a href={APP}>Open the app</a>
          <a href={GITHUB}>Source on GitHub</a>
        </nav>
      </footer>
    </>
  )
}
