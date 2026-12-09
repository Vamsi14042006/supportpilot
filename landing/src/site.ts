export const APP = 'https://vamsi-supportpilot.streamlit.app'
export const GITHUB = 'https://github.com/Vamsi14042006/supportpilot'

export type PageId = 'home' | 'product' | 'how-it-works' | 'pricing' | 'about'
export const PAGES: { id: PageId; label: string; title: string }[] = [
  { id: 'home', label: 'Home', title: 'SellerPilot: catch risky COD orders before they ship' },
  { id: 'product', label: 'Product', title: 'Product · SellerPilot' },
  { id: 'how-it-works', label: 'How it works', title: 'How it works · SellerPilot' },
  { id: 'pricing', label: 'Pricing', title: 'Pricing · SellerPilot' },
  { id: 'about', label: 'About', title: 'About · SellerPilot' },
]

// Limits as enforced in supportpilot/accounts.py (PLANS, TRIAL_DAYS).
export const PLANS = [
  { name: 'Free', price: '₹0', per: '', stores: '1', orders: 'Up to 1,000', replies: '300' },
  { name: 'Growth', price: '₹999', per: '/month', stores: '3', orders: 'Up to 20,000', replies: '5,000' },
  { name: 'Pro', price: '₹2,499', per: '/month', stores: '10', orders: 'Up to 1,00,000', replies: '25,000' },
]
