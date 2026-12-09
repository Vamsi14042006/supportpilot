"""Order tracker for sellers who sell on their own website, WhatsApp, Instagram or by phone.

Every order, whatever channel it came from, lives in the store's own database with:
  * channel        website | whatsapp | instagram | phone | shop
  * stage          to confirm -> to pack -> packed -> shipped -> delivered (or returned / cancelled)
  * payment        paid | upi_pending | cod (collect on delivery) | collected | refused
  * a timeline     every change is an event the seller (and the customer's tracking page) can see
  * a track token  an unguessable id for the customer's tracking link (no login, no other customer's data)

`extract_order` turns a pasted WhatsApp/Instagram chat into a validated order draft: an LLM structured
call (Pydantic) with a deterministic fallback, so it works with no AI key too. The seller always checks the
draft before it is saved: the AI never creates an order on its own.
"""
from __future__ import annotations

import re
import secrets
from datetime import date, datetime, timezone
from hashlib import sha1

from pydantic import BaseModel, Field

from .db import Database
from .llm import BaseLLM

CHANNELS = {"website": "Website", "whatsapp": "WhatsApp", "instagram": "Instagram", "phone": "Phone call",
            "shop": "Shop counter", "link": "Order link"}
STAGES = [("placed", "To confirm"), ("confirmed", "To pack"), ("packed", "Packed"), ("shipped", "Shipped"),
          ("delivered", "Delivered"), ("rto", "Returned"), ("cancelled", "Cancelled")]
STAGE_LABEL = dict(STAGES) | {"in_transit": "Shipped", "out_for_delivery": "Shipped", "returned": "Returned"}
NEXT = {"placed": "confirmed", "confirmed": "packed", "packed": "shipped", "in_transit": "delivered",
        "shipped": "delivered", "out_for_delivery": "delivered"}
NEXT_LABEL = {"confirmed": "Mark confirmed", "packed": "Mark packed", "shipped": "Mark shipped",
              "delivered": "Mark delivered"}
PAYMENTS = {"paid": "Paid", "upi_pending": "UPI not paid yet", "cod": "COD, collect on delivery",
            "collected": "COD collected", "refused": "COD refused"}
PREFIX = {"whatsapp": "WA", "instagram": "IG", "phone": "PH", "shop": "SH", "website": "WEB", "link": "OL"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS order_events (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, kind TEXT,
    text TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS store_settings (key TEXT PRIMARY KEY, value TEXT);
"""
COLUMNS = [("channel", "TEXT"), ("payment_status", "TEXT"), ("quantity", "INTEGER DEFAULT 1"), ("notes", "TEXT"),
           ("track_token", "TEXT")]


def ensure(db: Database) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("PRAGMA table_info(orders)")}
        for col, typ in COLUMNS:
            if col not in have:
                c.execute(f"ALTER TABLE orders ADD COLUMN {col} {typ}")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(db: Database, order_id: str, kind: str, text: str) -> None:
    db.execute("INSERT INTO order_events (order_id, kind, text, created_at) VALUES (?,?,?,?)",
               (order_id, kind, text, now()))


def setting(db: Database, key: str, default: str = "") -> str:
    ensure(db)
    row = db.one("SELECT value FROM store_settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(db: Database, key: str, value: str) -> None:
    ensure(db)
    db.execute("INSERT OR REPLACE INTO store_settings (key, value) VALUES (?,?)", (key, value.strip()))


def payment_of(o: dict) -> str:
    """Older orders (CSV, Shopify) have no payment_status: derive it from method and stage."""
    if o.get("payment_status"):
        return o["payment_status"]
    if (o.get("payment_method") or "").upper() == "COD":
        return {"delivered": "collected", "rto": "refused"}.get(o.get("status"), "cod")
    return "paid"


def channel_of(o: dict) -> str:
    return o.get("channel") or "website"  # orders from Shopify or a CSV export


def orders(db: Database, stage: str | None = None, channel: str | None = None, limit: int = 300) -> list[dict]:
    ensure(db)
    rows = db.query("SELECT o.*, c.name AS customer_name, c.phone, c.city FROM orders o LEFT JOIN customers c "
                    "USING(customer_id) ORDER BY o.order_date DESC, o.rowid DESC LIMIT ?", (limit,))
    out = []
    for o in rows:
        o["channel"], o["payment"] = channel_of(o), payment_of(o)
        o["stage"] = STAGE_LABEL.get(o["status"], (o["status"] or "").replace("_", " ").title())
        if stage and o["stage"] != stage:
            continue
        if channel and o["channel"] != channel:
            continue
        out.append(o)
    return out


def get(db: Database, order_id: str) -> dict | None:
    ensure(db)
    o = db.one("SELECT o.*, c.name AS customer_name, c.phone, c.city FROM orders o LEFT JOIN customers c "
               "USING(customer_id) WHERE order_id=?", (order_id,))
    if o:
        o["channel"], o["payment"] = channel_of(o), payment_of(o)
        o["stage"] = STAGE_LABEL.get(o["status"], o["status"])
        o["events"] = db.query("SELECT kind, text, created_at FROM order_events WHERE order_id=? ORDER BY id",
                               (order_id,))
    return o


def summary(db: Database) -> dict:
    """Counts per stage and money: received, UPI still unpaid, COD to collect."""
    rows = orders(db, limit=100000)
    open_ = [o for o in rows if o["status"] not in ("delivered", "rto", "cancelled")]
    counts = {label: 0 for _, label in STAGES}
    for o in rows:
        counts[o["stage"]] = counts.get(o["stage"], 0) + 1
    return {"counts": counts, "total": len(rows),
            "received": sum(o["amount"] or 0 for o in rows if o["payment"] in ("paid", "collected")),
            "upi_pending": sum(o["amount"] or 0 for o in rows if o["payment"] == "upi_pending"),
            "cod_to_collect": sum(o["amount"] or 0 for o in open_ if o["payment"] == "cod"),
            "channels": {ch: sum(o["channel"] == ch for o in rows) for ch in CHANNELS}}


def payments_due(db: Database) -> list[dict]:
    rows = orders(db, limit=100000)
    return [o for o in rows if o["payment"] == "upi_pending" or
            (o["payment"] == "cod" and o["status"] not in ("rto", "cancelled"))]


def next_id(db: Database, channel: str) -> str:
    p = PREFIX.get(channel, "SP")
    n = db.one("SELECT COUNT(*) AS n FROM orders WHERE order_id LIKE ?", (f"{p}-%",))["n"] + 101
    while db.one("SELECT 1 AS x FROM orders WHERE order_id=?", (f"{p}-{n}",)):
        n += 1
    return f"{p}-{n}"


def add_order(db: Database, d: dict) -> dict:
    """Save a checked order (from a pasted chat, voice or the form). Returns the stored order."""
    ensure(db)
    name = (d.get("customer_name") or "").strip()
    phone = re.sub(r"\D", "", d.get("phone") or "")[-10:]
    product = (d.get("product") or "").strip()
    qty, price = max(1, int(d.get("quantity") or 1)), int(d.get("unit_price") or 0)
    if not name or not product:
        raise ValueError("Add at least the customer's name and what they ordered.")
    if price <= 0:
        raise ValueError("Add the price, so the order total and payment reminders are right.")
    channel = d.get("channel") if d.get("channel") in CHANNELS else "whatsapp"
    pay = d.get("payment") if d.get("payment") in PAYMENTS else "upi_pending"
    cid = "C" + sha1((phone or name).encode()).hexdigest()[:6]
    oid = next_id(db, channel)
    with db.conn() as c:
        if not c.execute("SELECT 1 FROM customers WHERE customer_id=?", (cid,)).fetchone():
            c.execute("INSERT INTO customers (customer_id, name, phone, city, tier) VALUES (?,?,?,?,?)",
                      (cid, name, phone, (d.get("city") or "").strip(), "standard"))
        c.execute("INSERT INTO orders (order_id, customer_id, product, category, amount, payment_method, status, "
                  "order_date, address, pincode, channel, payment_status, quantity, notes, track_token) VALUES "
                  "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (oid, cid, product, d.get("category") or "general", qty * price,
                   "COD" if pay == "cod" else "UPI", "placed", date.today().isoformat(),
                   (d.get("address") or "").strip(), re.sub(r"\D", "", d.get("pincode") or "")[:6], channel, pay,
                   qty, (d.get("notes") or "").strip()[:500], secrets.token_urlsafe(12)))
    log(db, oid, "created", f"Order added from {CHANNELS[channel]}")
    return get(db, oid)


def set_stage(db: Database, order_id: str, status: str, courier: str = "", tracking_id: str = "") -> dict:
    ensure(db)
    o = get(db, order_id)
    if o is None:
        raise KeyError(order_id)
    if status not in STAGE_LABEL:
        raise ValueError(f"Unknown stage {status}")
    if o["status"] == status:
        return o  # double click / rerun: nothing to do
    sets, args = ["status=?"], [status]
    if status == "delivered":
        sets.append("delivered_date=?")
        args.append(date.today().isoformat())
        if o["payment"] == "cod":
            sets.append("payment_status='collected'")
    if status == "rto" and o["payment"] == "cod":
        sets.append("payment_status='refused'")
    if courier:
        sets.append("courier=?")
        args.append(courier)
    if tracking_id:
        sets.append("tracking_id=?")
        args.append(tracking_id)
    db.execute(f"UPDATE orders SET {', '.join(sets)} WHERE order_id=?", (*args, order_id))
    log(db, order_id, "stage", f"{STAGE_LABEL[status]}" + (f" with {courier}" if courier else ""))
    return get(db, order_id)


def delete_order(db: Database, order_id: str) -> bool:
    """Remove an order the seller added by mistake (test or duplicate), with its timeline. A customer who
    isn't on any other order is removed too. Orders from a connected website come back on the next sync
    only if the website still has them."""
    ensure(db)
    o = db.one("SELECT customer_id FROM orders WHERE order_id=?", (order_id,))
    if o is None:
        return False
    with db.conn() as c:
        c.execute("DELETE FROM order_events WHERE order_id=?", (order_id,))
        c.execute("DELETE FROM refunds WHERE order_id=?", (order_id,))
        c.execute("DELETE FROM orders WHERE order_id=?", (order_id,))
        try:
            c.execute("DELETE FROM outbox WHERE ref LIKE ?", (f"%:{order_id}",))
        except Exception:  # noqa: BLE001 - outbox only exists once automations have run
            pass
        if not c.execute("SELECT 1 FROM orders WHERE customer_id=?", (o["customer_id"],)).fetchone():
            c.execute("DELETE FROM customers WHERE customer_id=?", (o["customer_id"],))
    return True


def set_payment(db: Database, order_id: str, payment: str) -> dict:
    ensure(db)
    if payment not in PAYMENTS:
        raise ValueError(f"Unknown payment state {payment}")
    o = get(db, order_id)
    if o is None:
        raise KeyError(order_id)
    if o["payment"] != payment:
        db.execute("UPDATE orders SET payment_status=? WHERE order_id=?", (payment, order_id))
        log(db, order_id, "payment", PAYMENTS[payment])
    return get(db, order_id)


def token_for(db: Database, order_id: str) -> str:
    """The order's tracking token (created on first use for older orders)."""
    ensure(db)
    row = db.one("SELECT track_token FROM orders WHERE order_id=?", (order_id,))
    if row is None:
        raise KeyError(order_id)
    if row["track_token"]:
        return row["track_token"]
    tok = secrets.token_urlsafe(12)
    db.execute("UPDATE orders SET track_token=? WHERE order_id=?", (tok, order_id))
    return tok


def public_view(db: Database, token: str) -> dict | None:
    """What a customer sees on their tracking link: no address, no phone, nothing from other orders."""
    ensure(db)
    if not token or len(token) < 10:
        return None
    row = db.one("SELECT order_id FROM orders WHERE track_token=?", (token,))
    if row is None:
        return None
    o = get(db, row["order_id"])
    first = (o.get("customer_name") or "").split(" ")[0]
    steps = [("placed", "Order received"), ("confirmed", "Confirmed"), ("packed", "Packed"),
             ("shipped", "Shipped"), ("delivered", "Delivered")]
    order_rank = {"placed": 0, "confirmed": 1, "packed": 2, "shipped": 3, "in_transit": 3, "out_for_delivery": 3,
                  "delivered": 4}
    at = order_rank.get(o["status"], -1)
    return {"order_id": o["order_id"], "first_name": first, "product": o["product"], "quantity": o.get("quantity"),
            "amount": o["amount"], "payment": PAYMENTS.get(o["payment"], o["payment"]),
            "stage": o["stage"], "courier": o.get("courier"), "tracking_id": o.get("tracking_id"),
            "steps": [{"label": lbl, "done": i <= at, "current": i == at} for i, (_, lbl) in enumerate(steps)],
            "returned": o["status"] in ("rto", "cancelled")}


# ------------------------------------------------------------------ AI: chat -> order draft
class OrderDraft(BaseModel):
    customer_name: str = Field("", description="customer's name as written in the chat")
    phone: str = Field("", description="10-digit Indian mobile number, digits only, if present")
    address: str = Field("", description="full delivery address if present")
    city: str = ""
    pincode: str = Field("", description="6-digit PIN code if present")
    product: str = Field("", description="what they want, including size/colour, e.g. 'Cotton Kurta Set, M, blue'")
    quantity: int = 1
    unit_price: int = Field(0, description="price per item in rupees if stated in the chat, else 0")
    payment: str = Field("upi_pending", description="'cod' for cash on delivery, 'paid' if they say they paid, "
                                                    "else 'upi_pending'")
    is_order: bool = Field(True, description="false if the message is only a question, not an order")


EXTRACT_PROMPT = """You read a chat between an Indian small seller and a customer (WhatsApp/Instagram, may be
English, Hindi or Hinglish) and pull out ONE order. Use only what the chat says: never invent a price, phone,
address or name. Leave a field empty (or 0) when the chat doesn't say it. Return JSON for the schema."""

WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4}
SPEAKER = re.compile(r"^\s*(?:\[[^\]]*\]\s*)?(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4},?\s*\d{1,2}:\d{2}\s*(?:[ap]m)?\s*-\s*)?"
                     r"([A-Za-z][A-Za-z .]{1,30}):\s", re.I | re.M)


def heuristic_draft(text: str) -> OrderDraft:
    t = text or ""
    low = t.lower()
    speakers = [s.strip() for s in SPEAKER.findall(t) if s.strip().lower() not in ("you", "me", "seller")]
    name = re.search(r"\bname\s*[:\-]\s*([A-Za-z][A-Za-z .]{1,40})", t, re.I)
    phone = re.search(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5})(?!\d)", t)
    pin = re.search(r"(?<!\d)([1-9]\d{5})(?!\d)", re.sub(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", "", t))
    addr = re.search(r"\b(?:address|addr|deliver to|ship to)\s*[:\-]\s*(.+)", t, re.I)
    price = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]{2,7})|([\d,]{2,7})\s*(?:rs|rupees|/-|each\b|per piece|only\b)|"
                      r"\b(?:price|cost|rate)\s*(?:is|:|-)?\s*([\d,]{2,7})\b", t, re.I)
    want = re.search(r"\b(?:want|need|order|send|book|chahiye)\b[^\n]*", t, re.I)
    # the quantity comes from the line that asks for the item, never from an address ("12 Test Street")
    qty_src = want.group(0).lower() if want else low
    qty = re.search(r"\b(\d{1,2}|one|two|three|four|five|ek|do|teen|char)\s*(?:x\s*)?(?:pcs?|pieces?|nos?|sets?|"
                    r"units?|items?)?\s+([a-z][a-z \-]{2,40}?)(?=\s*(?:,|\.|\bsize\b|\bin\b|\bcolou?r\b|\bfor\b|"
                    r"\bat\b|₹|\d|$))", qty_src, re.M)
    product = ""
    if want:
        product = re.sub(r"^(?:i\s+)?(?:want|need|order|send|book)\s+(?:to\s+order\s+)?", "", want.group(0),
                         flags=re.I).strip(" .!")
        product = re.sub(r"\b(?:please|pls|chahiye)\b", "", product, flags=re.I)
        # drop price and payment words: "for 499 rupees, cash on delivery" belongs in other fields
        product = re.sub(r"\s*(?:\bfor\b|\bat\b|@)?\s*(?:₹|rs\.?|inr)\s*[\d,]+(?:\s*(?:rupees|rs|/-))?", " ", product,
                         flags=re.I)
        product = re.sub(r"\s*(?:\bfor\b|\bat\b|@)?\s*[\d,]{2,7}\s*(?:rupees|rs\.?|/-)", " ", product, flags=re.I)
        product = re.sub(r"[,.]?\s*\b(?:cash on delivery|cod|by upi|via upi|upi|gpay|phonepe|paid)\b.*$", "", product,
                         flags=re.I)
        product = re.sub(r"\b(?:each|per piece|per pc|only)\b", " ", product, flags=re.I)
        product = re.sub(r"^\s*(?:a|an|one|1)\s+(?=[a-z])", "", product, flags=re.I)
        product = re.sub(r"\s{2,}", " ", product).strip(" ,.")
    n = 1
    if qty:
        g = qty.group(1)
        n = int(g) if g.isdigit() else WORDNUM.get(g, 1)
        product = re.sub(rf"^\s*{re.escape(g)}\s*(?:x\s*)?", "", product, flags=re.I).strip()
    pay = "cod" if re.search(r"\bcod\b|cash on delivery|cash", low) else \
        "paid" if re.search(r"\b(paid|payment done|sent the money|transferred)\b", low) else "upi_pending"
    address = addr.group(1).strip() if addr else ""
    city = ""
    if address:
        parts = [p.strip() for p in re.split(r",", re.sub(r"\b[1-9]\d{5}\b", "", address)) if p.strip()]
        city = parts[-1] if parts else ""
    amount = (price.group(1) or price.group(2) or price.group(3)).replace(",", "") if price else "0"
    question_only = not want and "?" in t and not addr
    return OrderDraft(customer_name=(name.group(1).strip() if name else (speakers[0] if speakers else "")),
                      phone=re.sub(r"\D", "", phone.group(1)) if phone else "", address=address, city=city,
                      pincode=pin.group(1) if pin else "", product=product[:80], quantity=n,
                      unit_price=int(amount) if amount.isdigit() else 0, payment=pay, is_order=not question_only)


def extract_order(llm: BaseLLM, text: str, catalog: dict[str, int] | None = None) -> tuple[OrderDraft, str, list[str]]:
    """Returns (draft, 'ai'|'rules', warnings). Warnings name what the seller must check or fill in."""
    draft, how = None, "rules"
    if not llm.offline and text.strip():
        try:
            draft, how = llm.structured(OrderDraft, EXTRACT_PROMPT, f"CHAT:\n{text[:6000]}", label="order_extract"), "ai"
        except Exception:  # noqa: BLE001 - the rule-based reader below still works
            draft, how = None, "ai_failed"
    if draft is None:
        draft = heuristic_draft(text)
    # never trust a price the chat didn't contain; fill it from the seller's own price list instead
    if draft.unit_price and str(draft.unit_price) not in re.sub(r",", "", text):
        draft.unit_price = 0
    if not draft.unit_price and catalog:  # same item sold before: use that price ("Cotton Kurta Set, M" ~ "kurta sets")
        want = draft.product.lower()
        hit = next((p for name, p in reversed(list(catalog.items()))
                    if name.split(",")[0].strip().lower().rstrip("s") in want), 0)
        draft.unit_price = hit
    draft.phone = re.sub(r"\D", "", draft.phone)[-10:]
    draft.pincode = re.sub(r"\D", "", draft.pincode)[:6]
    warn = []
    if not draft.is_order:
        warn.append("This looks like a question, not an order.")
    if not draft.customer_name:
        warn.append("Customer name not found.")
    if len(draft.phone) != 10:
        warn.append("Phone number not found: add it so you can send WhatsApp updates.")
    if not re.fullmatch(r"[1-9]\d{5}", draft.pincode):
        warn.append("PIN code missing or invalid.")
    if draft.address and not re.search(r"\d", draft.address.split(",")[0]):
        warn.append("Address has no house or flat number.")
    if not draft.unit_price:
        warn.append("Price not mentioned in the chat: please fill it in.")
    if not draft.product:
        warn.append("Couldn't tell what they ordered.")
    return draft, how, warn


# ------------------------------------------------------------------ WhatsApp messages the seller sends
def reminder_text(o: dict, store_name: str, upi_id: str = "") -> str:
    first = (o.get("customer_name") or "there").split(" ")[0]
    pay = (f"upi://pay?pa={upi_id}&pn={store_name.replace(' ', '%20')}&am={o['amount']}&cu=INR&tn={o['order_id']}"
           if upi_id else "[add your UPI ID in Channels & setup]")
    return (f"Hi {first}! Your order {o['order_id']} ({o['product']}, ₹{o['amount']:,}) from {store_name} is ready. "
            f"Please pay by UPI here and we'll ship it right away:\n{pay}")


def tracking_text(o: dict, store_name: str, link: str) -> str:
    first = (o.get("customer_name") or "there").split(" ")[0]
    return (f"Hi {first}! Track your {store_name} order {o['order_id']} ({o['product']}) here: {link}\n"
            "You'll see when it's packed, shipped and out for delivery.")


# ------------------------------------------------------------------ many chats at once
# "[9/12/26, 10:12:33 AM] Meera: hi" (iPhone export, copy) | "9/12/26, 10:12 am - Meera: hi" (Android export)
# | "[10:12, 9/12/2026] Meera: hi" (WhatsApp Web copy)
MSG = re.compile(r"^\u200e?\[?(\d{1,2}[/.\-]\d{1,2}(?:[/.\-]\d{2,4})?,?\s+\d{1,2}[:.]\d{2}(?:[:.]\d{2})?\s*(?:[ap]\.?m\.?)?|"
                 r"\d{1,2}[:.]\d{2}(?:\s*[ap]m)?,\s*\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4})\]?\s*(?:-\s*)?([^:\n]{1,40}):\s?(.*)$",
                 re.I)
SELLER_NAMES = {"you", "me", "seller", "admin", "store", "shop"}


def split_chats(text: str, seller: str = "") -> list[dict]:
    """Split pasted WhatsApp text into one chat per customer.

    Lines with a WhatsApp time stamp are grouped by who sent them (the seller's own replies are kept with the
    customer they answered, so "Price is 799" still counts). Text without time stamps is split on blank lines
    or '---'. Returns [{'customer': name, 'text': chat}] in first-seen order.
    """
    lines = (text or "").replace("\r\n", "\n").split("\n")
    stamped = [MSG.match(ln.strip()) for ln in lines]
    me = {seller.strip().lower()} | SELLER_NAMES if seller else SELLER_NAMES
    if sum(1 for m in stamped if m) >= 1:
        chats: dict[str, list[str]] = {}
        current = None
        for ln, m in zip(lines, stamped):
            if m:
                who = m.group(2).strip().lstrip("~").strip()
                if who.lower() not in me and not who.lower().startswith("messages and calls"):
                    current = who
                    chats.setdefault(who, [])
                if current is not None:
                    chats[current].append(ln.strip())
            elif ln.strip() and current is not None:
                chats[current][-1] += " " + ln.strip()  # a message that ran onto the next line
        return [{"customer": who, "text": "\n".join(msgs)} for who, msgs in chats.items() if msgs]
    blocks = [b.strip() for b in re.split(r"\n\s*(?:-{3,}|={3,})\s*\n|\n\s*\n", text or "") if b.strip()]
    out = []
    for b in blocks:
        m = re.match(r"^([A-Za-z][A-Za-z .]{1,30}):", b)
        out.append({"customer": m.group(1).strip() if m else "", "text": b})
    return out


# ------------------------------------------------------------------ the seller's order link
def parse_catalog(text: str) -> list[dict]:
    """'Cotton kurta set - 799' / 'Silk saree ₹2,499' lines -> [{'name', 'price'}]. Lines without a price are
    skipped (customers must see what they'll pay)."""
    out, seen = [], set()
    for ln in (text or "").splitlines():
        m = re.match(r"^\s*[-*•]?\s*(.+?)\s*(?:[-–:|@=]|\bat\b|\brs\.?|₹)+\s*(?:rs\.?|₹)?\s*([\d,]{1,7})\s*(?:/-|rs)?\s*$",
                     ln, re.I)
        if not m:
            continue
        name, price = m.group(1).strip(" -:₹"), int(m.group(2).replace(",", "") or 0)
        if name and price > 0 and name.lower() not in seen:
            seen.add(name.lower())
            out.append({"name": name[:80], "price": price})
    return out[:60]


def catalog_text(items: list[dict]) -> str:
    return "\n".join(f"{i['name']} - {i['price']}" for i in items)


def place_link_order(db: Database, form: dict, catalog: list[dict]) -> dict:
    """A customer's order from the seller's public order link. Prices come from the seller's list, never from
    the form, and the order waits in 'To confirm' like every other order."""
    prices = {c["name"]: c["price"] for c in catalog}
    item = form.get("product") or ""
    if item not in prices:
        raise ValueError("Pick an item from the list.")
    phone = re.sub(r"\D", "", form.get("phone") or "")[-10:]
    if not re.fullmatch(r"[6-9]\d{9}", phone):
        raise ValueError("Enter your 10-digit mobile number, so the seller can confirm on WhatsApp.")
    if not (form.get("customer_name") or "").strip():
        raise ValueError("Enter your name.")
    if len((form.get("address") or "").strip()) < 8:
        raise ValueError("Enter your full delivery address with house or flat number.")
    if not re.fullmatch(r"[1-9]\d{5}", re.sub(r"\D", "", form.get("pincode") or "")):
        raise ValueError("Enter your 6-digit PIN code.")
    qty = max(1, min(20, int(form.get("quantity") or 1)))
    pay = "cod" if form.get("payment") == "cod" else "upi_pending"
    note = (form.get("notes") or "").strip()
    return add_order(db, {"customer_name": form["customer_name"].strip()[:60], "phone": phone,
                          "address": form["address"].strip()[:200], "city": (form.get("city") or "").strip()[:40],
                          "pincode": form["pincode"], "product": item, "quantity": qty, "unit_price": prices[item],
                          "payment": pay, "channel": "link", "notes": note[:300]})
