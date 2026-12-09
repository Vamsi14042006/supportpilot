# SellerPilot website

The marketing site for SellerPilot: five pages (Home, Product, How it works, Pricing, About) with an
interactive sample COD order (#1001) that scores risk and drafts a WhatsApp confirmation in English,
Hindi and Telugu. Every "Open SellerPilot" button goes to the Streamlit app.

Built with React 19, TypeScript and Vite. Fonts are bundled (Archivo, IBM Plex Sans, Noto Sans
Devanagari/Telugu), and the build is one self-contained `index.html`.

```bash
cd landing
npm install
npm run dev      # local preview
npm run build    # writes dist/index.html
```

Orders, names and amounts on the site are sample data and connect to nothing.
