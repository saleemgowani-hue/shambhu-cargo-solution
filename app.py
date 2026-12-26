"""Shambhu Cargo Solution - Voice LR: bolkar Transport LR (Bilty) bharein, bill, truck report.
Mic -> Whisper (Hindi) -> Claude (fields) -> editable form -> SQLite -> PDF."""
import io, json, re, sqlite3, difflib, datetime as dt
import pandas as pd
import re
import streamlit as st
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

st.set_page_config(page_title="Shambhu Cargo Solution - Voice LR", page_icon="🚚", layout="centered")
try:
    S = dict(st.secrets)
except Exception:
    S = {}
# Company ki shuruaati details. Badalne ke liye app ka "Company Details" page (ya secrets.toml) use karein.
DEFAULTS = {
    "COMPANY_NAME": "SHAMBHU CARGO SOLUTION",
    "TAGLINE": "तेज और सुरक्षित डिलीवरी ,यही खासियत है हमारी",
    "WM_TAGLINE": "तेज़ और सुरक्षित डिलीवरी, यही खासियत है हमारी",
    "LR_TOPLINE": "श्री गणेशाय नमः",
    "LR_ADDRESS": "UKHRI ROAD BALDEV BAG JABALPUR,|S...../........................., JABALPUR|Madhya Pradesh -",
    "COMPANY_ADDRESS": "Ukhri Road, Baldev Bag, Jabalpur, Madhya Pradesh",
    "GSTIN": "23CFVPS2148B1ZD", "TPT_REG": "MP-420013695", "BRANCH_CODE": "SCS/JBP/2025",
    "MOBILES": "8839343188, 9522557292", "EMAIL": "shambhusanodiya1234@gmail.com",
    "SERVICE_AREA": "बलदेव बाग जबलपुर ,बालाघाट, सिवनी, छिंदवाड़ा",
    "PLACES": "JABALPUR, BALAGHAT, SEONI, CHHINDWARA",
    "INS_TEXT": "Insurance details is not available or not insured.",
    "DEM_AFTER": "1 hour", "DEM_RATE": "0",
    "LR_PREFIX": "", "LR_MARK": "//", "LR_START": "23945",
    "LR_COPIES": "CONSIGNEE COPY,CONSIGNOR COPY,DRIVER COPY,TRANSPORTER COPY", "LR_COPY_MODE": "1",
    "BANK_HOLDER": "SHAMBHU CARGO SOLUTION", "BANK_NAME": "UCO", "BANK_AC": "32250110034132", "BANK_BRANCH": "", "BANK_IFSC": "",
    "BILL_PREFIX": "SCS/", "BILL_START": "1", "BILL_COPIES": "ORIGINAL FOR RECIPIENT", "WA_TO": "918839343188",
}
import os
PW_ROW = "__APP_PASSWORD__"   # Supabase mein password ka hash isi naam ki row mein (LR list mein nahi dikhti)
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lr.db")

# ---------- database ----------
def db():
    c = sqlite3.connect(DB)
    c.execute("create table if not exists parties(name text primary key)")
    c.execute("create table if not exists settings(k text primary key, v text)")
    c.execute("""create table if not exists lr(id integer primary key autoincrement,
        lr_no text, date text, consignor text, consignee text, frm text, to_ text,
        truck text, packages text, packing text, descr text, weight text, cweight text,
        ftype text, freight text, advance text, created text)""")
    have = [r[1] for r in c.execute("pragma table_info(lr)")]
    for col in ("rate", "stch", "gench", "value", "invoice", "items", "data", "updated"):
        if col not in have:
            c.execute(f"alter table lr add column {col} text")
    return c

def parties():
    with db() as c:
        return [r[0] for r in c.execute("select name from parties order by name")]

CFG_KEY = "__COMPANY_DETAILS__"
@st.cache_data(ttl=60, show_spinner=False)
def _cfg_saved():
    """Company Details: laptop par lr.db, online par Supabase (restart par na mite)."""
    if _sb():
        return json.loads(kv_get(CFG_KEY) or "{}")
    with db() as c:
        return {k: v for k, v in c.execute("select k, v from settings where k not like '\\_\\_%' escape '\\'") if v is not None}

def cfg(key, default=""):
    """Pehle app ki Company Details, phir secrets.toml, phir is company ki shuruaati details. Khaali karke save kiya ho to khaali."""
    try:
        s = _cfg_saved()
    except Exception:
        s = {}
    if key in s:
        return str(s[key])
    return str(S.get(key, DEFAULTS.get(key, default)))

def cfg_save(vals):
    if _sb():
        cur = json.loads(kv_get(CFG_KEY) or "{}"); cur.update(vals)
        kv_set(CFG_KEY, json.dumps(cur, ensure_ascii=False))
    else:
        with db() as c:
            for k, v in vals.items():
                c.execute("insert or replace into settings values(?,?)", (k, v))
    _cfg_saved.clear()

# ---------- LR storage (laptop: SQLite file | online: Supabase, taaki restart par LR na mitein) ----------
SBT = "/rest/v1/" + (re.sub(r"[^A-Za-z0-9_]", "", str(S.get("SUPABASE_TABLE", ""))) or "lr_shambhu")   # is company ki apni table

def _sb():
    u, k = str(S.get("SUPABASE_URL", "")).strip().rstrip("/"), str(S.get("SUPABASE_KEY", "")).strip()
    if not (u and k):
        return None
    h = {"apikey": k, "Content-Type": "application/json"}
    if not k.startswith("sb_"):   # purani (JWT) keys ko Authorization bhi chahiye; naye sb_secret_/sb_publishable_ keys ko nahi
        h["Authorization"] = "Bearer " + k
    return u, h

def storage_mode():
    return "Supabase (online, surakshit)" if _sb() else "Is computer ki file (lr.db)"

def _chk(r):
    if r.status_code >= 400:
        raise RuntimeError(f"Supabase {r.status_code}: {r.text[:300]}")

def lr_pack(d):
    o = {k: d.get(k, "") for k in KEYS + EXTRA}
    o["sign"] = bool(d.get("sign", True)); o["qr"] = bool(d.get("qr", True)); o["items"] = d.get("items") or []
    if d.get("bill"):
        o["bill"] = d["bill"]
    if d.get("billed_in"):   # ye LR kisi doosri LR ke bill mein juda hai
        o["billed_in"] = d["billed_in"]
    return o

def _from_row(r):
    if r.get("data"):
        d = json.loads(r["data"])
    else:   # purane LR (jo naye format se pehle save hue)
        d = {k: r.get(k) or "" for k in KEYS + ["date", "ftype"]}
        d["frm"], d["to"] = r.get("frm") or "", r.get("to_") or ""
        d["items"] = json.loads(r["items"]) if r.get("items") else [{"packages": r.get("packages") or "", "packing": r.get("packing") or "", "descr": r.get("descr") or ""}]
        d["sign"] = True
    d.setdefault("wunit", "KG"); d.setdefault("cunit", "KG")
    for k in KEYS + ["date", "ftype"]:
        d.setdefault(k, "")
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["_updated"] = r.get("updated") or r.get("created") or ""
    return d

def lr_all():
    """Saare saved LR, sabse naya pehle."""
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + SBT + "?select=lr_no,data,updated&order=updated.desc&limit=2000", headers=sb[1], timeout=20)
        _chk(r)
        return [_from_row({"data": x["data"], "updated": x.get("updated")}) for x in r.json() if not str(x.get("lr_no", "")).startswith("__")]
    with db() as c:
        c.row_factory = sqlite3.Row
        rows = [dict(x) for x in c.execute("select * from lr order by coalesce(updated, created) desc, id desc")]
    return [_from_row(x) for x in rows]

def _norm_no(no):
    return str(no or "").strip().upper()

def lr_exists(no):
    n = _norm_no(no)
    return bool(n) and any(_norm_no(x["lr_no"]) == n for x in lr_all())

@st.cache_data(ttl=60, show_spinner=False)
def lr_numbers():
    """Live duplicate warning ke liye saved LR numbers (1 min cache, save par turant refresh)."""
    try:
        return {_norm_no(x["lr_no"]) for x in lr_all()}
    except Exception:
        return set()

def lr_get(no):
    """Ek saved LR (ya None)."""
    n = _norm_no(no)
    try:
        return next((x for x in lr_all() if _norm_no(x["lr_no"]) == n), None)
    except Exception:
        return None

def lr_save(d):
    """Naya LR jodta hai ya wahi LR number ho to usi ko update karta hai."""
    if "bill" not in d or "billed_in" not in d:   # LR edit karne par uska bill / bill ka link na mite
        old = lr_get(d.get("lr_no")) or {}
        d = dict(d)
        if "bill" not in d and old.get("bill"):
            d["bill"] = old["bill"]
        if "billed_in" not in d and old.get("billed_in"):
            d["billed_in"] = old["billed_in"]
    data = json.dumps(lr_pack(d), ensure_ascii=False)
    now = dt.datetime.now().isoformat(timespec="seconds")
    with db() as c:
        for p in (d["consignor"], d["consignee"]):
            c.execute("insert or ignore into parties values(?)", (p,))
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + SBT + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": d["lr_no"], "data": data, "updated": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"})
        _chk(r)
        lr_numbers.clear()
        party_names.clear(); place_names.clear(); truck_names.clear()
        remember_gst(d)
        return
    cols = ["lr_no", "date", "consignor", "consignee", "frm", "to_", "truck", "packages", "packing", "descr",
            "weight", "cweight", "ftype", "freight", "advance", "value", "invoice"]
    vals = [wtxt(d, "weight") if c_ == "weight" else wtxt(d, "cweight") if c_ == "cweight" else d.get("to" if c_ == "to_" else c_, "") for c_ in cols]
    vals += [json.dumps(d.get("items") or [], ensure_ascii=False), data, now]
    with db() as c:
        row = c.execute("select id from lr where lr_no=?", (d["lr_no"],)).fetchone()
        if row:
            c.execute("update lr set " + ",".join(f"{x}=?" for x in cols + ["items", "data", "updated"]) + " where id=?", vals + [row[0]])
        else:
            c.execute(f"insert into lr({','.join(cols)},items,data,updated,created) values({','.join('?' * (len(cols) + 4))})", vals + [now])
    lr_numbers.clear()
    party_names.clear(); place_names.clear(); truck_names.clear()
    remember_gst(d)

def next_lr_no():
    pre = cfg("LR_PREFIX")
    start = int(num(cfg("LR_START")) or 1)
    try:
        nums = [int(m.group(1)) for x in lr_all() if (m := re.fullmatch(re.escape(pre) + r"(\d+)", x["lr_no"]))]
    except Exception:
        nums = []
    return f"{pre}{max(nums + [start - 1]) + 1}"

def match_party(name):
    if not name:
        return name
    p = party_names()
    low = {x.lower(): x for x in p}
    m = difflib.get_close_matches(name.lower(), list(low), n=1, cutoff=0.75)
    return low[m[0]] if m else name

# ---------- voice + AI ----------
# Model band ho jaaye (404) to agle model par apne aap chala jaata hai
GEM_MODELS = [m for m in [S.get("GEMINI_MODEL"), "gemini-3.5-flash-lite", "gemini-flash-latest"] if m]

@st.cache_resource
def _gem():
    # client ko cache mein sambhal ke rakhte hain, warna request ke beech band ho jaata hai
    from google import genai
    return genai.Client(api_key=S["GEMINI_API_KEY"])

def _gen(**kw):
    last = None
    for m in GEM_MODELS:
        try:
            return _gem().models.generate_content(model=m, **kw)
        except Exception as e:
            last = e
            if "404" in str(e) or "NOT_FOUND" in str(e):
                continue
            raise
    raise last

def transcribe(audio_bytes, mime="audio/wav", name="voice.wav"):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=[
            "Transcribe this Hindi/Hinglish/Marathi transport LR dictation exactly. "
            "Write names in English letters, numbers as digits. Return only the text.",
            types.Part.from_bytes(data=audio_bytes, mime_type=mime)])
        return r.text.strip()
    from openai import OpenAI
    cl = OpenAI(api_key=S["OPENAI_API_KEY"])
    r = cl.audio.transcriptions.create(
        model="whisper-1", file=(name, audio_bytes), language="hi",
        prompt="Transport LR bilty: from, to, consignor, consignee, packages, wooden box, "
               "weight kg, freight, TBB, To Pay, Paid, truck number, advance")
    return r.text

PROMPT = """Extract transport LR (consignment note) fields from the spoken text (Hindi/Hinglish/Marathi/English).
Return ONLY a JSON object with these keys; use "" if not said, never guess:
lr_no, date (YYYY-MM-DD or ""), consignor, consignee, frm, to, truck (uppercase, no spaces, e.g. MH31AB1234),
items (LIST, one entry per different goods/item mentioned; each entry is an object with: packages (number), packing (e.g. wooden box, bori, drum, or size LxBxH), descr (goods name), rate (freight rate of that item, number, "" if not said); example: "28 bucket, 1 drum aur 2 oil peti" gives three entries with descr BUCKET, DRUM, OIL PETI), runit (what the rate is per: "PKG" for per nag/piece/article, "MT", "KG" or "FIXED"; "" if not said), weight (actual weight, number exactly as said, do NOT convert), wunit (unit of actual weight: "KG", "MT" (ton/tonne/metric ton) or "Fixed" if the weight is said to be fixed; "" if not said), cweight, cunit,
ftype (payment status, one of TBB, To Pay, Paid, or ""), freight (basic freight / bhada, rupees number), svc (service charge, number), load (loading and unloading charge / hamali, number), cod (COD / DOD charge, number), other (other charges, number), advance (rupees number), payby (who pays the remaining amount: "Consignor" or "Consignee" or ""),
consignor_mob, consignee_mob (mobile numbers, digits), consignor_addr, consignee_addr (addresses), consignor_gst, consignee_gst (GSTIN), dtype (delivery type: "Door" or "Godown" or ""), remark (other remark text),
value (declared value of goods as said, text), invoice (INVOICE NUMBER(S) / bill number as text, exactly as said, e.g. INV-2456; several invoices separated by comma).
Charged weight is not needed: put the weight in weight and leave cweight empty. If a weight has no unit said, leave its unit "". Write names in English letters. Text: """

def extract(text):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=PROMPT + text,
            config=types.GenerateContentConfig(response_mime_type="application/json"))
        raw = r.text
    else:
        import anthropic
        cl = anthropic.Anthropic(api_key=S["ANTHROPIC_API_KEY"])
        m = cl.messages.create(model=S.get("CLAUDE_MODEL", "claude-haiku-5-5"), max_tokens=500,
                               messages=[{"role": "user", "content": PROMPT + text}])
        raw = m.content[0].text
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    return json.loads(raw)

# ---------- Party GST (ek baar daala to yaad rehta hai) ----------
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

def _pkey(name):
    return re.sub(r"\s+", " ", str(name or "")).strip().upper()

def gst_master():
    """{PARTY NAAM: GSTIN} - bill wali party list se."""
    try:
        return {k: v.get("gstin", "") for k, v in bill_parties().items() if v.get("gstin")}
    except Exception:
        return {}

def remember_gst(d):
    """LR save hone par Consignor/Consignee ka GSTIN, mobile, address party list mein yaad rakho."""
    try:
        p = bill_parties(); changed = False
        for who in ("consignor", "consignee"):
            nm = str(d.get(who, "") or "").strip()
            g, mob, ad = (str(d.get(who + x, "") or "").strip() for x in ("_gst", "_mob", "_addr")); g = g.upper()
            if not nm or not (g or mob or ad):
                continue
            rec = dict(p.get(_pkey(nm), {"name": nm, "addr": "", "tax": "NONE"})); was = dict(rec)
            if g and rec.get("gstin") != g:
                rec["gstin"] = g
                if state_of(g)[0] in GST_STATES:
                    rec["state"] = state_of(g)[0]
            if mob:
                rec["mob"] = mob
            if ad and ad != _oneline(rec.get("addr")):
                rec["addr"] = ad
            if rec != was:
                p[_pkey(nm)] = rec; changed = True
        if changed:
            kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()
    except Exception:
        pass   # party yaad na rahe to bhi LR save ho jaana chahiye

def _oneline(x):
    return re.sub(r"\s*,?\s*\n\s*", ", ", str(x or "").strip())

def _party_gst_cb(who):
    """Consignor/Consignee ka naam badla to uska saved GSTIN, mobile, address bhar do."""
    ss = st.session_state
    ps = bill_parties()
    p = ps.get(_pkey(ss.get("f_" + who)))
    for k, fld in (("f_cnor_gst" if who == "consignor" else "f_cnee_gst", "gstin"), (f"f_{who}_mob", "mob"), (f"f_{who}_addr", "addr")):
        cur = str(ss.get(k, "")).strip()
        if p and p.get(fld):
            ss[k] = _oneline(p[fld])
        elif cur and cur in {_oneline(v.get(fld)) for v in ps.values()}:   # pichhli (doosri) party ka tha - hatao; haath se daala naya rehne do
            ss[k] = ""

@st.cache_data(ttl=60, show_spinner=False)
def party_names():
    """Dropdown ke liye saved Consignor/Consignee naam: Parties list + purane LR + laptop ki list."""
    seen = {}
    def add(n):
        n = re.sub(r"\s+", " ", str(n or "")).strip()
        if n and _pkey(n) not in seen:
            seen[_pkey(n)] = n
    try:
        for v in bill_parties().values():
            add(v.get("name"))
    except Exception:
        pass
    try:
        for x in lr_all():
            add(x.get("consignor")); add(x.get("consignee"))
    except Exception:
        pass
    try:
        for n in parties():
            add(n)
    except Exception:
        pass
    return sorted(seen.values(), key=str.upper)

@st.cache_data(ttl=60, show_spinner=False)
def place_names():
    """From / To dropdown ke liye purane LR ki jagah ke naam."""
    seen = {_pkey(n): n.strip() for n in cfg("PLACES").split(",") if n.strip()}
    try:
        for x in lr_all():
            for n in (x.get("frm"), x.get("to")):
                n = re.sub(r"\s+", " ", str(n or "")).strip()
                if n and _pkey(n) not in seen:
                    seen[_pkey(n)] = n
    except Exception:
        pass
    return sorted(seen.values(), key=str.upper)

@st.cache_data(ttl=60, show_spinner=False)
def truck_names():
    try:
        return sorted({t for x in lr_all() for t in lr_trucks(x.get("truck"))})
    except Exception:
        return []

def _place_pick_cb(k):
    ss = st.session_state
    if ss.get("pick_" + k):
        ss["f_" + k] = ss["pick_" + k]

def _party_pick_cb(who):
    """Dropdown se party chuni to naam aur saved GSTIN form mein bhar do."""
    ss = st.session_state
    v = ss.get("pick_" + who)
    if v:
        ss["f_" + who] = v
        _party_gst_cb(who)

def _gst_upper_cb(k):
    st.session_state[k] = re.sub(r"\s+", "", str(st.session_state.get(k, ""))).upper()

# ---------- LR copies: 1 ya 4 (user ki choice, yaad rehti hai) ----------
def lr_all_copies():
    return [x.strip().upper() for x in str(cfg("LR_COPIES", "CONSIGNEE COPY,CONSIGNOR COPY,DRIVER COPY,TRANSPORTER COPY")).split(",") if x.strip()]

def lr_copy_mode():
    m = str(st.session_state.get("lr_ncopy") or cfg("LR_COPY_MODE", "1"))
    return m if m in ("1", "2") else "all"

def lr_copy_list():
    allc, m = lr_all_copies(), lr_copy_mode()
    return [""] if m == "1" or not allc else allc[:2] if m == "2" else allc

def _ncopy_cb(wkey):
    v = st.session_state.get(wkey, "all")
    st.session_state["lr_ncopy"] = v
    try:
        cfg_save({"LR_COPY_MODE": v})
    except Exception:
        pass

def copy_choice(wkey):
    """LR PDF ki copies chunne ka option (Naya LR aur Saved LR dono jagah, ek hi choice)."""
    n = len(lr_all_copies()) or 1
    st.session_state[wkey] = lr_copy_mode()
    st.radio("LR PDF mein kitni copies?", ["1", "2", "all"], key=wkey, horizontal=True, on_change=_ncopy_cb, args=(wkey,),
             format_func=lambda v: "1 copy" if v == "1" else "2 copies (ek A4 par)" if v == "2" else f"{n} copies ({(n + 1) // 2} A4 page)")

# ---------- form state ----------
MAXI = 8   # ek LR mein max item lines
KEYS = ["lr_no", "consignor", "consignee", "frm", "to", "truck",
        "weight", "freight", "svc", "load", "cod", "other", "advance", "value", "invoice", "remark", "ins",
        "consignor_mob", "consignor_addr", "consignee_mob", "consignee_addr"]
EXTRA = ["cweight", "date", "ftype", "wunit", "cunit", "consignor_gst", "consignee_gst", "po_no", "rate", "runit", "mode", "dtype", "payby"]
FTYPES = ["To Pay", "Paid", "TBB"]
MODES = ["By Road", "By Rail", "By Air"]
DTYPES = ["Door", "Godown"]
PAYBY = ["Consignor", "Consignee"]
ITEMF = {"ipk": "packages", "ipack": "packing", "idesc": "descr", "irate": "rate"}
def init():
    ss = st.session_state
    for k in [k for k in ss if str(k).startswith("f_") and k != "f_wa"]:
        ss[k] = ss[k]   # doosre page par jaakar wapas aane par adhura form na mite
    for k in KEYS:
        ss.setdefault("f_" + k, "")
    ss.setdefault("n_items", 1)
    for i in range(MAXI):
        for p in ITEMF:
            ss.setdefault(f"f_{p}_{i}", "")
    for k, v in (("f_ftype", "To Pay"), ("f_mode", "By Road"), ("f_dtype", "Door"), ("f_payby", "Consignor"), ("f_date", dt.date.today()), ("f_cnor_gst", ""),
                 ("f_cnee_gst", ""), ("f_po", ""), ("f_runit", "PKG"), ("f_sign", True), ("f_qr", True)):
        ss.setdefault(k, v)
    if not ss["f_lr_no"]:
        ss["f_lr_no"] = next_lr_no()

LABEL = {"lr_no": "LR No.", "consignor": "Consignor", "consignee": "Consignee", "frm": "From", "to": "To",
         "truck": "Truck No.", "weight": "Weight", "cweight": "Weight Charged", "freight": "Basic Freight", "svc": "Service Charge",
         "load": "Loading/Unloading", "cod": "COD/DOD", "other": "Other Charges", "advance": "Advance", "value": "Value", "invoice": "Invoice No.",
         "remark": "Remark", "ins": "Insurance", "consignor_mob": "Consignor Mobile", "consignor_addr": "Consignor Address",
         "consignee_mob": "Consignee Mobile", "consignee_addr": "Consignee Address"}
CORE = ["consignor", "consignee", "frm", "to", "truck", "freight"]   # khaali reh jaayein to yaad dilana

def apply(d):
    """Sirf wahi fields bharta hai jo bole gaye; baaki jaise hain waise rehte hain."""
    ss = st.session_state
    filled = []
    val = lambda k: str(d.get(k, "") or "").strip()
    for who in ("consignor", "consignee"):   # pehle naam aur uski yaad rakhi details, phir jo bola gaya wo upar se
        if val(who):
            ss["f_" + who] = match_party(val(who)); filled.append(LABEL[who])
            _party_gst_cb(who)
        g = re.sub(r"\s+", "", val(who + "_gst")).upper()
        if g:
            ss["f_cnor_gst" if who == "consignor" else "f_cnee_gst"] = g; filled.append(LABEL[who] + " GSTIN")
    for k in KEYS:
        if val(k) and k not in ("consignor", "consignee", "weight", "ins"):
            ss["f_" + k] = truck_key(val(k)) if k == "truck" else val(k); filled.append(LABEL[k])
    items = d.get("items")
    if not isinstance(items, list):
        items = []
    items = [it for it in items if isinstance(it, dict) and any(str(it.get(x, "") or "").strip() for x in ("packages", "packing", "descr"))][:MAXI]
    if items:
        ss["n_items"] = len(items)
        for i in range(MAXI):
            it = items[i] if i < len(items) else {}
            for p, k in ITEMF.items():
                ss[f"f_{p}_{i}"] = str(it.get(k, "") or "").strip()
        filled.append(f"Items ({len(items)})")
    w = val("weight") or val("cweight"); u = val("wunit") or val("cunit")
    if w or u:
        ss["f_weight"] = parse_wt(f"{w} {u}")[0]; filled.append("Weight")
    for k, opts in (("ftype", FTYPES), ("dtype", DTYPES), ("payby", PAYBY), ("mode", MODES)):
        if d.get(k) in opts:
            ss["f_" + k] = d[k]
            if k == "ftype":
                filled.append("Payment Status")
    if d.get("runit") in RATE_UNITS:
        ss["f_runit"] = d["runit"]
    if not val("freight"):
        _lr_rate_cb()   # rate bola gaya ho to freight apne aap
    try:
        if d.get("date"):
            ss["f_date"] = dt.date.fromisoformat(d["date"])
    except (ValueError, TypeError):
        pass
    return filled

def num(x):
    try:
        return float(str(x if x is not None else "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0

def lr_totals(d):
    """Basic freight + saare charges, advance ke baad baaki."""
    tot = round(sum(num(d.get(k)) for k in ("freight", "svc", "load", "cod", "other")), 2); adv = num(d.get("advance"))
    return {"total": tot, "adv": adv, "bal": round(tot - adv, 2)}

def get_items(ss):
    out = []
    for i in range(int(ss.get("n_items", 1))):
        it = {"packages": str(ss.get(f"f_ipk_{i}", "")).strip(), "packing": str(ss.get(f"f_ipack_{i}", "")).strip(),
              "descr": re.sub(r"\s*\n\s*", " ", str(ss.get(f"f_idesc_{i}", ""))).strip()}
        if any(it.values()):
            it["rate"] = str(ss.get(f"f_irate_{i}", "")).strip()
            out.append(it)
    return out

def parse_wt(text):
    """Actual Wt box ka text ('2 MT', '500 kg', '2.5 ton', 'Fixed', '5 MT fixed') ->
    (chhapne wala text, unit 'KG'/'MT'/'Fixed'). Unit na likha ho to KG."""
    t = str(text or "").strip()
    if not t:
        return "", "KG"
    low = t.lower()
    m = re.search(r"\d[\d,]*(?:\.\d+)?", t)
    n = m.group(0).replace(",", "") if m else ""
    fixed = "fix" in low
    low = re.sub(r"fix(ed)?", " ", low)   # '3mtfixed' jaisa likha ho to bhi MT pakde
    # number se chipka unit bhi chalega: 3MT, 3mt, 2.5ton, 500kg
    if re.search(r"(?<![a-z])(mt|m\.\s*t\.?|tons?|tonnes?|tn)(?![a-z])|टन", low):
        base = "MT"
    elif re.search(r"(kg|kgs|kilo|किलो)", low):
        base = "KG"
    else:
        base = "KG" if n else ""
    if fixed:
        return (f"{n} {base} FIXED".replace("  ", " ") if n else "FIXED"), "Fixed"
    return (f"{n} {base}" if n else t), (base or "KG")

def wtxt(d, which="weight"):
    """Chhapa jaane wala text. Actual: '2 MT', '500 KG', 'Fixed'. Charged: sirf unit - 'MT', 'KG' ya 'FIXED'."""
    wunit = d.get("wunit") or "KG"
    v = str(d.get("weight", "") or "").strip()
    if which == "weight":
        if wunit == "Fixed" and not v:
            return "FIXED"
        if v and not re.search(r"[A-Za-z\u0900-\u097F]", v):   # purane LR: sirf number + alag unit
            return f"{v} {wunit}"
        return v
    unit = d.get("cunit") or wunit
    if not v and unit != "Fixed":
        return ""
    return {"Fixed": "FIXED"}.get(unit, unit)

def items_summary(items):
    """DB / list / WhatsApp ke liye chhota saar."""
    pk = [it["packages"] for it in items if it["packages"]]
    try:
        total = f"{sum(float(x) for x in pk):g}" if pk else ""
    except ValueError:
        total = " + ".join(pk)
    packing = ", ".join(dict.fromkeys(it["packing"] for it in items if it["packing"]))
    descr = "; ".join(it["descr"] for it in items if it["descr"])
    return total, packing, descr

# ---------- QR code ----------
def lr_qr_text(d):
    """QR mein LR ki zaroori details (scan karne par text dikhta hai)."""
    try:
        dd = dt.date.fromisoformat(d["date"]).strftime("%d-%m-%Y")
    except ValueError:
        dd = d["date"]
    goods = "; ".join(" ".join(x for x in (it["packages"], it["packing"], it["descr"]) if x) for it in (d.get("items") or []))
    rows = [("LR No", d["lr_no"]), ("Date", dd), ("From", d["frm"]), ("To", d["to"]), ("Consignor", d["consignor"]),
            ("Consignee", d["consignee"]), ("Truck", d["truck"]), ("Goods", goods[:70]),
            ("Wt", wtxt(d)), ("Payment", f"{d.get('ftype', '')} Rs {lr_totals(d)['total']:g}"),
            ("Inv", d.get("invoice", "")[:40])]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)

import re, base64, hmac, hashlib, zlib

_F = ["lr_no", "date", "frm", "to", "consignor", "consignee", "truck", "weight", "wunit", "cunit", "ftype", "freight", "svc", "load", "cod", "other",
      "advance", "value", "invoice", "po_no", "remark", "ins", "mode", "dtype", "payby", "consignor_gst", "consignor_mob", "consignor_addr",
      "consignee_gst", "consignee_mob", "consignee_addr"]

def _qr_secret():
    return str(S.get("QR_SECRET") or S.get("SUPABASE_KEY") or "shambhu-voice-lr").encode()

def _clean(x):
    return str(x or "").replace("\x1f", " ").replace("\x1e", " ").replace("\x1d", " ")

def _pack_tok(raw, tag):
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(raw.encode("utf-8")) + co.flush()
    return base64.urlsafe_b64encode(hmac.new(_qr_secret() + tag, comp, hashlib.sha256).digest()[:6] + comp).decode().rstrip("=")

def lr_token(d, descr_max=None):
    """LR ki saari details ek chhote, signed token mein (database ke bina link se LR wapas ban jaata hai)."""
    cut = lambda v: v[:descr_max] if descr_max else v
    head = [cut(_clean(d.get(k, ""))) if k.endswith("_addr") or k == "remark" else _clean(d.get(k, "")) for k in _F] + ["1" if d.get("sign", True) else "0"]
    rows = ["\x1f".join([_clean(it.get("packages")), _clean(it.get("packing")), cut(_clean(it.get("descr"))), _clean(it.get("rate"))]) for it in d.get("items") or []]
    return _pack_tok("\x1f".join(head) + "\x1d" + "\x1e".join(rows), b"/lr")

def lr_from_token(tok):
    b = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
    sig, comp = b[:6], b[6:]
    if not hmac.compare_digest(sig, hmac.new(_qr_secret() + b"/lr", comp, hashlib.sha256).digest()[:6]):
        raise ValueError("signature galat")
    head, _, rest = zlib.decompressobj(-15).decompress(comp, 20000).decode("utf-8").partition("\x1d")
    p = head.split("\x1f")
    d = {k: p[i] for i, k in enumerate(_F)}
    d["sign"] = p[len(_F)] != "0"; d["cweight"] = ""
    d["items"] = [dict(zip(("packages", "packing", "descr", "rate"), (r.split("\x1f") + [""] * 4)[:4])) for r in rest.split("\x1e")] if rest else []
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    return d

def lr_sig(no):
    return base64.urlsafe_b64encode(hmac.new(_qr_secret() + b"/no", _norm_no(no).encode(), hashlib.sha256).digest()[:9]).decode()

def lr_qr_payload(d):
    """APP_URL ho to QR mein LR kholne ka link, warna LR ki details ka text."""
    base = str(cfg("APP_URL")).strip().rstrip("/")
    if base:
        if not base.startswith("http"):
            base = "https://" + base
        if _sb():   # online: LR Supabase mein hai, isliye chhota link aur saaf QR
            from urllib.parse import quote
            return base + "/?no=" + quote(str(d.get("lr_no", "")), safe="") + "&s=" + lr_sig(d.get("lr_no"))
        url = base + "/?lr=" + lr_token(d)
        if len(url) > 420:
            url = base + "/?lr=" + lr_token(d, descr_max=30)
        return url
    return lr_qr_text(d)

def pdf_name(d):
    """PDF ki file ka naam = Consignor + LR number + date (search karna aasaan)."""
    import unicodedata
    def clean(x, n):
        t = "".join(ch if (unicodedata.category(ch)[0] in "LMN" or ch in " .-_") else " " for ch in str(x or ""))
        return re.sub(r"\s+", " ", t).strip(" .")[:n]
    try:
        ds = dt.date.fromisoformat(str(d.get("date"))).strftime("%d-%m-%Y")
    except Exception:
        ds = ""
    return " ".join(x for x in (clean(d.get("consignor"), 50), clean(d.get("lr_no"), 20), ds) if x) + ".pdf"

def fit_a4(pdf_bytes, landscape=True, margin=18):
    """Har page ko A4 par (printer ke kinare chhod kar) poora fit karo - koi column na kate."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return pdf_bytes
    src = fitz.open(stream=pdf_bytes, filetype="pdf")
    out = fitz.open()
    W, H = (842, 595) if landscape else (595, 842)
    for i in range(len(src)):
        r = src[i].rect
        sc = min((W - 2 * margin) / r.width, (H - 2 * margin) / r.height)
        w, h = r.width * sc, r.height * sc
        x0, y0 = (W - w) / 2, margin if not landscape else (H - h) / 2
        pg = out.new_page(width=W, height=H)
        pg.show_pdf_page(fitz.Rect(x0, y0, x0 + w, y0 + h), src, i)
    out.set_metadata(src.metadata or {})
    return out.tobytes(garbage=3, deflate=True)

def _auto_dl(data, fname, mime="application/pdf"):
    """Save ke baad PDF apne aap download (browser mein)."""
    import streamlit.components.v1 as components, time as _t
    b64 = base64.b64encode(data).decode()
    components.html(f"""<!-- {_t.time()} --><script>
(function(){{ const s = atob("{b64}"); const a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
let W = window; try {{ if (window.parent && window.parent.document) W = window.parent; }} catch (e) {{}}
const l = W.document.createElement("a"); l.href = W.URL.createObjectURL(new W.Blob([a], {{type: "{mime}"}})); l.download = {json.dumps(fname)};
l.style.display = "none"; W.document.body.appendChild(l); l.click(); setTimeout(() => l.remove(), 2000); }})();
</script>""", height=0)

def _defer_cb(key):
    """Button ka kaam agle run mein (taaza details ke saath) - taaki aakhri bhara box bhi save/PDF mein aaye."""
    st.session_state["_defer"] = key

def _run_defer(key, cb, args=(), dl=None):
    ss = st.session_state
    if dl is not None and ss.get("_autodl") == key:
        ss.pop("_autodl", None)
        _auto_dl(dl[0], dl[1])
        st.download_button("⬇️ PDF download na hui ho to yahan dabayein", dl[0], file_name=dl[1], mime="application/pdf",
                           use_container_width=True, key="again_" + key)
    if ss.get("_defer") != key:
        return
    ss.pop("_defer", None)
    for m in ("msg2", "bmsg"):
        ss.pop(m, None)
    _before = {k: ss[k] for k in list(ss.keys()) if str(k).startswith(("msg", "bmsg"))}
    g = globals()
    _ob = g.get("open_bill_cb")
    if _ob:   # bill page kholna agle run ki shuruaat mein (menu ban chuka hai)
        g["open_bill_cb"] = lambda no, *a, **k: ss.__setitem__("_open_bill_next", no)
    try:
        r = cb(*args)
    finally:
        if _ob:
            g["open_bill_cb"] = _ob
    ok = r is True or (r is None and any(str(k).startswith(("msg", "bmsg")) and isinstance(v, (tuple, list)) and v and v[0] == "success"
                                         and _before.get(k) is not v for k, v in ss.items()))
    if dl is not None and ok:
        ss["_autodl"] = key
    st.rerun()

def print_button(pdf_bytes, label="🖨️ Print", key="p", auto=False):
    """Button dabate hi browser ka Print dialog khulta hai (PDF chhupi frame mein load hoti hai).
    Mobile par PDF naye tab mein khulti hai, wahan se Share > Print karein."""
    import streamlit.components.v1 as components
    b64 = base64.b64encode(pdf_bytes).decode()
    components.html(f"""
<style>
 body{{margin:0;font-family:"Source Sans Pro",sans-serif}}
 button{{width:100%;height:40px;border-radius:8px;border:1px solid rgba(49,51,63,.25);background:#fff;
   font-size:15px;cursor:pointer;color:#31333F}}
 button:hover{{border-color:#ff4b4b;color:#ff4b4b}}
</style>
<button id="b">{label}</button>
<script>
const b64 = "{b64}";
function blobUrl(){{
  const bin = atob(b64); const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([arr], {{type: "application/pdf"}}));
}}
document.getElementById("b").onclick = function(){{
  const url = blobUrl();
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)) {{ window.open(url, "_blank"); return; }}
  let f = document.getElementById("pf");
  if (f) f.remove();
  f = document.createElement("iframe");
  f.id = "pf"; f.style.position = "fixed"; f.style.width = "1px"; f.style.height = "1px";
  f.style.border = "0"; f.style.opacity = "0"; f.src = url;
  f.onload = function(){{
    setTimeout(function(){{
      try {{ f.contentWindow.focus(); f.contentWindow.print(); }}
      catch (e) {{ window.open(url, "_blank"); }}
    }}, 300);
  }};
  document.body.appendChild(f);
}};
if ({'true' if auto else 'false'} && !/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)) {{ document.getElementById("b").click(); }}
</script>""", height=44)

def pdf_to_png(pdf_bytes):
    try:
        try:
            import pymupdf as fz
        except ImportError:
            import fitz as fz
        doc = fz.open(stream=pdf_bytes, filetype="pdf")
        return doc[0].get_pixmap(dpi=140).tobytes("png")
    except Exception:
        return None

def _qr(text):
    """QR banata hai reportlab ke apne encoder se (koi extra library nahi chahiye)."""
    from reportlab.graphics.barcode import qrencoder
    q = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.L)
    q.addData(text)
    q.make()
    return q

def qr_matrix(text):
    q = _qr(text)
    n = q.getModuleCount()
    return [[bool(q.isDark(r, c)) for c in range(n)] for r in range(n)]

def qr_png(text, box=12, border=4):
    from PIL import Image
    m = qr_matrix(text)
    n = len(m)
    im = Image.new("1", ((n + 2 * border) * box,) * 2, 1)
    px = im.load()
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                for y in range((r + border) * box, (r + border + 1) * box):
                    for x in range((c + border) * box, (c + border + 1) * box):
                        px[x, y] = 0
    buf = io.BytesIO()
    im.convert("L").save(buf, "PNG")
    return buf.getvalue()

# ---------- PDF: Shambhu Cargo Solution ka apna LR format ----------
# Code string mein hai taaki Streamlit ka 'magic' har draw call ka None screen par na chhape.
_PDF_SRC = r'''
from reportlab.lib.utils import simpleSplit, ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase.pdfmetrics import stringWidth
HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(HERE, "logo.png")
SIGN = os.path.join(HERE, "signature.png")
STAMP = os.path.join(HERE, "stamp.png")   # rubber stamp (bill par sign ke saath) - Company Details se upload ho sakta hai
WMARK = os.path.join(HERE, "watermark.jpg")
try:
    import uharfbuzz as _uhb   # Hindi ki matra/aadhe akshar sahi chhapne ke liye
    _SHAPE = True
except Exception:
    _SHAPE = False
def font_path(f):
    """Font 'fonts' folder mein ho ya app.py ke saath; na mile to reportlab ka apna font, taaki app band na ho."""
    for p in (os.path.join(HERE, "fonts", f), os.path.join(HERE, f)):
        if os.path.exists(p):
            return p
    import reportlab
    return os.path.join(os.path.dirname(reportlab.__file__), "fonts", "Vera.ttf" if f in ("DejaVuSans.ttf", "NotoSansDevanagari-Regular.ttf") else "VeraBd.ttf")
for _n, _f in (("DV", "DejaVuSans.ttf"), ("DVB", "DejaVuSans-Bold.ttf"), ("ABK", "ArchivoBlack.ttf"), ("MTX", "Montserrat-ExtraBold.ttf"),
               ("HI", "NotoSansDevanagari-Regular.ttf"), ("HIB", "NotoSansDevanagari-Bold.ttf")):
    if _n not in pdfmetrics.getRegisteredFontNames():
        _p = font_path(_f)
        pdfmetrics.registerFont(TTFont(_n, _p))
_HI_FILE = {"HI": "NotoSansDevanagari-Regular.ttf", "HIB": "NotoSansDevanagari-Bold.ttf"}

_HB = {}
def _hi_glyphs(s, f):
    """HarfBuzz se sahi jude hue akshar: [(glyph ka path, x, y)], kul chaudai (font units, upem)."""
    key = (s, f)
    if key in _HB:
        return _HB[key]
    if len(_HB) > 3000:
        _HB.clear()
    if ("font", f) not in _HB:
        with open(font_path(_HI_FILE[f]), "rb") as fh:
            face = _uhb.Face(_uhb.Blob(fh.read()))
        _HB[("font", f)] = (_uhb.Font(face), face.upem)
    font, upem = _HB[("font", f)]
    b = _uhb.Buffer(); b.add_str(s); b.guess_segment_properties(); _uhb.shape(font, b)
    out, x = [], 0
    for gi, gp in zip(b.glyph_infos, b.glyph_positions):
        path = []
        df = _uhb.DrawFuncs()
        df.set_move_to_func(lambda a, b_, u: path.append(("M", a, b_))); df.set_line_to_func(lambda a, b_, u: path.append(("L", a, b_)))
        df.set_quadratic_to_func(lambda a, b_, e, g_, u: path.append(("Q", a, b_, e, g_))); df.set_cubic_to_func(lambda a, b_, e, g_, h, k, u: path.append(("C", a, b_, e, g_, h, k)))
        df.set_close_path_func(lambda u: path.append(("Z",)))
        font.draw_glyph(gi.codepoint, df, None)
        out.append((path, x + gp.x_offset, gp.y_offset)); x += gp.x_advance
    _HB[key] = (out, x, upem)
    return _HB[key]

def _hi_width(s, f, sz):
    if _SHAPE:
        g = _hi_glyphs(s, f)
        return g[1] * sz / g[2]
    return stringWidth(s, f, sz)

def _hi_draw(c, x, y, s, f, sz):
    gl, _, upem = _hi_glyphs(s, f); k = sz / upem
    p = c.beginPath()
    for path, ox, oy in gl:
        PX = lambda v: x + (v + ox) * k
        PY = lambda v: y + (v + oy) * k
        cur = (0, 0)
        for op in path:
            if op[0] == "M":
                p.moveTo(PX(op[1]), PY(op[2])); cur = op[1:3]
            elif op[0] == "L":
                p.lineTo(PX(op[1]), PY(op[2])); cur = op[1:3]
            elif op[0] == "Q":
                (a, b), (e, g) = op[1:3], op[3:5]
                p.curveTo(PX(cur[0] + 2 * (a - cur[0]) / 3), PY(cur[1] + 2 * (b - cur[1]) / 3), PX(e + 2 * (a - e) / 3), PY(g + 2 * (b - g) / 3), PX(e), PY(g)); cur = (e, g)
            elif op[0] == "C":
                p.curveTo(*(fn(v) for fn, v in zip((PX, PY) * 3, op[1:]))); cur = op[5:7]
            else:
                p.close()
    c.drawPath(p, stroke=0, fill=1, fillMode=1)

def runs_of(s, f):
    """Text ko (hissa, font) mein baanto: Hindi akshar Devanagari font mein, baaki diye hue font mein."""
    hf = "HIB" if f in ("DVB", "ABK", "MTX", "Helvetica-Bold") else "HI"
    return [(m.group(0), hf if m.group(1) else f) for m in re.finditer(r"([\u0900-\u097F\u200c\u200d]+(?: +[\u0900-\u097F\u200c\u200d]+)*)|[^\u0900-\u097F\u200c\u200d]+", str(s or ""))]

def tw(s, f, sz):
    return sum(_hi_width(t, g, sz) if g.startswith("HI") else stringWidth(t, g, sz) for t, g in runs_of(s, f))

def put(c, x, y, s, f, sz, al="l"):
    """Mila-jula (English + Hindi) text likho; x,y points mein."""
    w = tw(s, f, sz)
    x -= {"l": 0, "c": w / 2, "r": w}[al]
    for t, g in runs_of(s, f):
        c.setFont(g, sz)
        if g.startswith("HI"):
            if _SHAPE:
                _hi_draw(c, x, y, t, g, sz)
            else:
                c.drawString(x, y, t)
            x += _hi_width(t, g, sz)
        else:
            c.drawString(x, y, t); x += stringWidth(t, g, sz)
    return w

def wrap_any(s, f, sz, w):
    """Shabd-shabd karke lines todna (Hindi bhi); bahut lamba shabd ho to beech se."""
    out, cur = [], ""
    for word in str(s or "").split():
        while tw(word, f, sz) > w and len(word) > 1:
            k = len(word)
            while k > 1 and tw(word[:k], f, sz) > w:
                k -= 1
            if cur:
                out.append(cur); cur = ""
            out.append(word[:k]); word = word[k:]
        t = (cur + " " + word).strip()
        if tw(t, f, sz) <= w or not cur:
            cur = t
        else:
            out.append(cur); cur = word
    if cur:
        out.append(cur)
    return out

from reportlab.platypus.flowables import Flowable
class TextCell(Flowable):
    """Table ke khaane ka text: English + Hindi, apne aap agli line mein."""
    def __init__(self, s, sz=7.6, bold=False, al=0, col="#111111"):
        Flowable.__init__(self)
        self.s, self.sz, self.f, self.al, self.col = re.sub(r"\s+", " ", str(s if s is not None else "")), sz, "DVB" if bold else "DV", al, col
    def wrap(self, w, h):
        self.lines = wrap_any(self.s, self.f, self.sz, w) or [""]
        self.width, self.height = w, len(self.lines) * self.sz * 1.28
        return self.width, self.height
    def draw(self):
        c = self.canv; c.setFillColor(self.col)
        for i, ln in enumerate(self.lines):
            put(c, (0, self.width / 2, self.width)[self.al], self.height - self.sz * (1 + 1.28 * i), ln, self.f, self.sz, "lcr"[self.al])

@st.cache_resource(show_spinner=False)
def _img(path, mtime):
    return ImageReader(path)

def img(path):
    return _img(path, os.path.getmtime(path))

def g0(x):
    """0 / 1250 / 1250.5"""
    return f"{num(x):.2f}".rstrip("0").rstrip(".")

K = 595.28 / 738.0      # photo wali LR ka 1 pixel = itne point; LR A4 ke upar ke aadhe hisse mein aati hai
PW, PH = 595.28, 841.89
HALF = PH / 2

def draw_lr(c, d, top, COPY=""):
    """Ek LR (Shambhu Cargo Solution ka apna format). top = LR ka upari kinara (points, neeche se)."""
    COMPANY = cfg("COMPANY_NAME")
    X = lambda x: x * K
    Y = lambda y: top - y * K
    GREY, DARK = (.55, .55, .55), (.13, .13, .13)
    def T(x, y, s, sz=8.6, f="DV", rgb=(.2, .2, .2), al="l", maxw=None):
        s = str(s or "")
        if not s:
            return 0
        p = sz * K
        while maxw and tw(s, f, p) > maxw * K and p > 2.6:
            p -= 0.15
        c.setFillColorRGB(*rgb)
        return put(c, X(x), Y(y), s, f, p, al) / K
    def BX(x1, y1, x2, y2):
        c.setStrokeColorRGB(*GREY); c.setLineWidth(.6); c.roundRect(X(x1), Y(y2), (x2 - x1) * K, (y2 - y1) * K, 2.2, stroke=1, fill=0)
    def L(x1, y1, x2, y2, w=.55, dash=None):
        c.setStrokeColorRGB(.15, .15, .15); c.setLineWidth(w); c.setDash(*dash) if dash else c.setDash()
        c.line(X(x1), Y(y1), X(x2), Y(y2)); c.setDash()
    def UL(x, y, s, sz, f="DVB", al="l"):
        w = T(x, y, s, sz, f, (0, 0, 0), al)
        x0 = x - {"l": 0, "c": w / 2, "r": w}[al]
        L(x0, y + 1.6, x0 + w, y + 1.6, .5)
        return w
    def FLOW(x, y, parts, width, step, sz=8.6, maxl=3):
        """'Label: **value**' wala text jo jagah khatam hone par agli line mein jaata hai. parts = [(text, bold)]"""
        words = [(wd, b) for t, b in parts for wd in re.findall(r"\S+|\s{3,}", str(t))]
        cx, ln = 0.0, 0; sp = tw(" ", "DV", sz * K) / K
        for wd, b in words:
            if not wd.strip():      # badi khaali jagah (Mobile se pehle)
                cx += sp * len(wd); continue
            f = "DVB" if b else "DV"
            w = tw(wd, f, sz * K) / K
            if cx and cx + w > width:
                cx, ln = 0.0, ln + 1
                if ln >= maxl:
                    return ln
            T(x + cx, y + ln * step, wd, sz, f, DARK if b else (.25, .25, .25), maxw=width)
            cx += min(w, width) + sp
        return ln + 1

    # ---------- halka watermark ----------
    if os.path.exists(WMARK):
        c.drawImage(img(WMARK), X(0), Y(509), 738 * K, 420 * K)
    T(373.5, 364, COMPANY, 36, "MTX", (.83, .85, .89), "c", maxw=563)
    T(368, 396, "“" + cfg("WM_TAGLINE") + "”", 26, "DVB", (.945, .895, .855), "c", maxw=450)

    # ---------- header ----------
    if os.path.exists(LOGO):
        c.drawImage(img(LOGO), X(63), Y(94), 80 * K, 79 * K, preserveAspectRatio=True, anchor="c", mask="auto")
    T(443, 19.5, cfg("LR_TOPLINE"), 7, "DVB", (.88, .05, .1), "c")
    T(448, 49, COMPANY, 27, "ABK", (0, 0, 0), "c", maxw=381)
    tg = cfg("TAGLINE")
    if tg:
        tws = min(tw(tg, "DVB", 11 * K) / K, 380)
        c.setFillColorRGB(.855, .855, .855); c.roundRect(X(448 - tws / 2 - 9), Y(66), (tws + 18) * K, 15 * K, 4.5, stroke=0, fill=1)
        T(448, 61.7, tg, 11, "DVB", (.1, .1, .1), "c", maxw=380)
    for i, ln in enumerate((cfg("LR_ADDRESS") or cfg("COMPANY_ADDRESS")).split("|")[:3]):
        T(175.3, 76 + 10.6 * i, ln.strip(), 8.25, "DVB", (0, 0, 0), maxw=200)
    bc = cfg("BRANCH_CODE")
    if bc:
        c.setFillColorRGB(.86, .87, .86); c.roundRect(X(380), Y(93.4), 129 * K, 13 * K, 3.8, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 0); c.roundRect(X(379), Y(91.4), 130 * K, 13.4 * K, 3.8, stroke=0, fill=1)
        T(443, 87.6, "Branch Code : " + bc, 7.9, "DVB", (.1, .1, .1), "c", maxw=122)
    mob = "-".join(m.strip() for m in cfg("MOBILES").split(",") if m.strip())
    c.setLineCap(1)
    if mob:
        w = T(719, 76.4, mob, 8.2, "DVB", (0, 0, 0), "r", maxw=190)
        x0 = 719 - w - 10   # phone ka chhota nishaan
        c.setStrokeColorRGB(.35, .35, .35); c.setLineWidth(1.3)
        p = c.beginPath(); p.moveTo(X(x0), Y(69)); p.curveTo(X(x0 + .4), Y(73), X(x0 + 3), Y(75.6), X(x0 + 7), Y(76)); c.drawPath(p)
        c.setLineWidth(2.1); c.line(X(x0), Y(69), X(x0 + 1), Y(70.6)); c.line(X(x0 + 5.8), Y(75), X(x0 + 7.2), Y(76))
    em = cfg("EMAIL")
    if em:
        w = T(719, 87.4, em, 8.2, "DVB", (0, 0, 0), "r", maxw=190)
        x0 = 719 - w - 11.5   # email ka nishaan
        c.setStrokeColorRGB(.25, .25, .25); c.setLineWidth(.5); c.setFillColorRGB(1, .95, .2)
        c.rect(X(x0), Y(87), 9 * K, 7 * K, stroke=1, fill=1)
        c.line(X(x0), Y(80), X(x0 + 4.5), Y(84)); c.line(X(x0 + 9), Y(80), X(x0 + 4.5), Y(84))
    c.setStrokeColorRGB(.2, .2, .2); c.setLineWidth(.5); c.setFillColorRGB(.95, .9, .2)   # globe
    c.circle(X(715), Y(94.8), 3.5 * K, stroke=1, fill=1); c.ellipse(X(713.4), Y(98.3), X(716.6), Y(91.3)); c.line(X(711.5), Y(94.8), X(718.5), Y(94.8))
    c.setLineCap(0)

    # ---------- khaane ----------
    for b in ((29, 103, 375, 149), (376, 103, 722, 149), (29, 152, 259.8, 208), (261, 152, 491, 208), (492.2, 152, 722, 208),
              (29, 210.5, 479.6, 424), (481, 210.5, 722, 424), (29, 427, 258, 471), (259.3, 427, 479.6, 471), (481, 427, 722, 471)):
        BX(*b)
    UL(33, 119.5, "AT OWNER'S RISK", 8.4)
    FLOW(33, 129.6, [("GST No.:", 0), (cfg("GSTIN"), 1)], 330, 10, 8.25)
    FLOW(33, 139.7, [("TPT Reg.No.:", 0), (cfg("TPT_REG"), 1)], 330, 10, 8.25)
    if COPY:
        T(367, 119.5, COPY, 8.4, "DVB", (.1, .1, .1), "r")
    try:
        dd = dt.date.fromisoformat(str(d.get("date"))).strftime("%d/%m/%Y")
    except ValueError:
        dd = str(d.get("date") or "")
    FLOW(380, 113, [("LR Date:", 0), (dd, 1)], 125, 10, 8.25, 1)
    FLOW(507, 113, [("LR No:", 0), (cfg("LR_MARK") + str(d.get("lr_no") or ""), 1)], 212, 10, 8.25, 1)
    FLOW(380, 123.4, [("Transport Mode:", 0), (d.get("mode") or "By Road", 1)], 335, 10, 8.25, 1)
    w1 = T(380, 133.4, "From: ", 8.25, "DV", (.25, .25, .25))
    fr, to_ = f'"{d.get("frm", "")}"'.upper(), f'"{d.get("to", "")}"'.upper()
    wf = T(380 + w1, 133.4, fr, 8.25, "DVB", (.13, .13, .13), maxw=140)
    xt = max(479, 380 + w1 + wf + 8)
    w2 = T(xt, 133.4, "To: ", 8.25, "DV", (.25, .25, .25))
    T(xt + w2, 133.4, to_, 8.25, "DVB", (.13, .13, .13), maxw=716 - xt - w2)
    w1 = T(380, 145.4, "Delivery Type: ", 8.25, "DV", (.25, .25, .25)); T(380 + w1, 145.4, d.get("dtype") or "Door", 9.2, "DVB", (.13, .13, .13), maxw=60)
    w1 = T(500, 145.4, "Payment Status: ", 8.25, "DV", (.25, .25, .25)); T(500 + w1, 145.4, d.get("ftype"), 10, "DVB", (.13, .13, .13))

    for x, who, lab in ((33, "consignor", "Consignor: "), (264.5, "consignee", "Consignee: ")):
        w1 = T(x, 162.6, lab, 10.4, "DVB", DARK)
        nm = re.sub(r"\s+", " ", str(d.get(who) or "")).strip()
        if tw(nm, "DVB", 8 * K) <= (222 - w1) * K:
            T(x + w1, 162.6, nm, 10.4, "DVB", DARK, maxw=222 - w1)
        else:   # lamba naam: do line mein
            l1 = wrap_any(nm, "DVB", 7.4 * K, (222 - w1) * K); l2 = nm[len(l1[0]):].strip()
            T(x + w1, 158.6, l1[0], 7.4, "DVB", DARK); T(x + w1, 166.2, l2, 7.4, "DVB", DARK, maxw=222 - w1)
        n = FLOW(x, 173.6, [("GST No:", 0), (d.get(who + "_gst") or "", 1), ("          ", 0), ("Mobile:", 0), (d.get(who + "_mob") or "", 1)], 222, 10.4, 8.2, 2)
        FLOW(x, 173.6 + 10.5 * n + .3, [("Address:", 0), (d.get(who + "_addr") or "", 1)], 226, 10.2, 8.2, 4 - n)
    ins = str(d.get("ins") or "").strip() or cfg("INS_TEXT")
    il = wrap_any(ins, "DV", 11.6 * K, 178 * K)[:4]
    sz = 11.6 if len(il) <= 3 else 9.5
    y = 183.5 - 13.6 * (len(il) - 2) / 2 - 6.4
    for ln in il:
        T(607, y, ln, sz, "DV", (.2, .2, .2), "c", maxw=215); y += 13.6 if len(il) <= 3 else 11

    # ---------- saaman ki table ----------
    for x in (55, 260, 353, 411.3):
        L(x, 233, x, 343.3)
    L(31, 256.3, 478, 256.3); L(31, 330, 478, 330); L(31, 343.3, 478, 343.3)
    for x, y, t in ((42.5, 243.4, "Sr"), (42.5, 253.6, "no."), (157, 248, "Product / Material"), (306.5, 243.4, "Packaging Type"), (306.5, 253.6, "(LxBxH)"),
                    (382, 243.4, "Articles"), (382, 253.6, "Packages"), (445, 248, "Freight Rate")):
        T(x, y, t, 8, "DVB", (.17, .17, .17), "c")
    items = d.get("items") or []
    rowsn = []
    for it in items:
        _dl = wrap_any(it.get("descr", ""), "DV", 8.3 * K, 196 * K)[:3] or [""]
        _pl = wrap_any(re.sub(r"(\d)([A-Za-z])", r"\1 \2", str(it.get("packing") or "")), "DV", 8.3 * K, 86 * K)[:3]   # packing bhi 2-3 line (chhota font nahi)
        rowsn.append((it, _dl + [""] * max(0, len(_pl) - len(_dl))))
    nl = sum(len(w) for _, w in rowsn) or 1
    step = min(12.0, 70.0 / nl); fs = min(8.4, step * .92)
    if step < 5.5:      # bahut saara likha ho: har item ek line
        rowsn = [(it, [it.get("descr", "")]) for it, _ in rowsn]; step = min(12.0, 70.0 / max(1, len(rowsn))); fs = min(8.4, step * .92)
    y = 257.5 + step * .74
    for i, (it, lines) in enumerate(rowsn):
        T(42.5, y, str(i + 1), fs, al="c")
        _pl = wrap_any(re.sub(r"(\d)([A-Za-z])", r"\1 \2", str(it.get("packing") or "")), "DV", fs * K, 86 * K) or [""]
        if len(_pl) > max(1, len(lines)):
            _pl = _pl[:max(1, len(lines)) - 1] + [" ".join(_pl[max(1, len(lines)) - 1:])]
        for k_, ln_ in enumerate(_pl):
            T(306.5, y + k_ * step, ln_, fs, al="c", maxw=88)
        T(382, y, it.get("packages"), fs, al="c", maxw=54)
        T(445, y, it.get("rate") or "-", fs, al="c", maxw=62)
        for ln in lines:
            T(157, y, ln, fs, al="c", maxw=199); y += step
    T(382, 339.8, "Total: " + (items_summary(items)[0] or "0"), 8.4, "DVB", (.17, .17, .17), "c", maxw=56)
    # other remark (truck/invoice/weight/value bhi yahin, sirf bhare hon to)
    L(255, 344, 255, 401)
    T(256.5, 375.4, "Other Remark:", 10.2, "DVB", DARK)
    ex = [f"{lab}: {v}" for lab, v in (("Truck No", d.get("truck")), ("Weight", wtxt(d)), ("Invoice", d.get("invoice")), ("Value", d.get("value")),
                                       ("PO No", d.get("po_no"))) if str(v or "").strip()]
    rem = str(d.get("remark") or "").strip()
    lines = wrap_any(" | ".join(ex), "DVB", 8 * K, 217 * K) + wrap_any(rem, "DV", 8 * K, 217 * K)
    nb = len(wrap_any(" | ".join(ex), "DVB", 8 * K, 217 * K)); st_ = 10.0 if len(lines) <= 4 else 8.6
    for i, ln in enumerate(lines[:5]):
        T(258, 385.6 + st_ * i, ln, 8 if st_ > 9 else 7.4, "DVB" if i < nb else "DV", DARK, maxw=219)
    if d.get("qr", True):   # QR - baayein khaali khaane mein
        try:
            mat = qr_matrix(lr_qr_payload(d)); n = len(mat); qs = 72.0; cq = qs / n; qx, qy = 36.0, 347.6
            c.setFillColorRGB(1, 1, 1); c.rect(X(qx - 2.5), Y(qy + qs + 2.2), (qs + 5) * K, (qs + 4.6) * K, stroke=0, fill=1)
            c.setFillColorRGB(0, 0, 0)
            for r_, row_ in enumerate(mat):
                for k_, v_ in enumerate(row_):
                    if v_:
                        c.rect(X(qx + k_ * cq), Y(qy + (r_ + 1) * cq), cq * K + .05, cq * K + .05, stroke=0, fill=1)
            T(114, 418, "Scan to open LR" if cfg("APP_URL") else "Scan for LR details", 7)
        except Exception:
            pass

    # ---------- charges ----------
    t = lr_totals(d)
    L(661.3, 211, 661.3, 341.6)
    for y, dash in ((225, 1), (237.2, 1), (250.2, 1), (273.2, 1), (285.8, 1), (299.2, 1), (314.4, 0), (326.6, 0), (341.6, 0), (354, 0)):
        L(482, y, 721, y, .5, ((1.4, 1.1),) if dash else None)
    for lab, yl, sz, bold, v in (("Total Basic Freight", 221.3, 9.3, 1, d.get("freight")), ("Service Charge", 233.8, 8.6, 0, d.get("svc")),
                                 ("Loading Charges & Unloading Charge", 246.6, 8.6, 0, d.get("load")),
                                 ("Other Charges", 282, 8.6, 0, d.get("other")), ("Subtotal", 295.6, 9.3, 1, t["total"]),
                                 ("Total Freight", 310.5, 12.5, 1, t["total"]), ("Advance Paid", 323, 8.6, 0, d.get("advance")),
                                 ("Remaining Payable Amount", 337.4, 10.5, 1, t["bal"])):
        f = "DVB" if bold else "DV"
        T(660, yl, lab, sz, f, DARK if bold else (.25, .25, .25), "r")
        T(714, yl, g0(v), sz, f, DARK if bold else (.25, .25, .25), "r", maxw=46)
    T(660, 259.2, "Cash On Delivery(COD) & Delivery On", 8.6, al="r"); T(660, 269.8, "Date(DOD)", 8.6, al="r"); T(714, 264.6, g0(d.get("cod")), 8.6, al="r", maxw=46)
    T(483, 351, "Remaining Amount to be paid by: " + (d.get("payby") or "Consignor"), 8.2, "DVB", DARK)
    T(601, 363.6, "For " + COMPANY, 8.4, al="c", maxw=230)
    if d.get("sign", True) and os.path.exists(SIGN):
        c.drawImage(img(SIGN), X(558), Y(398), 84 * K, 30 * K, preserveAspectRatio=True, anchor="c", mask="auto")
    T(601, 421, "Authorized Signatory", 8.6, al="c")

    # ---------- neeche ----------
    def MIX(xc, y, parts, sz=8.25):
        w = sum(tw(s, "DVB" if b else "DV", sz * K) for s, b in parts) / K; x = xc - w / 2
        for s, b in parts:
            x += T(x, y, s, sz, "DVB" if b else "DV", (0, 0, 0) if b else (.2, .2, .2))
    MIX(143.5, 441.6, [("Bank Name: ", 0), (cfg("BANK_NAME"), 1)]); MIX(143.5, 452.6, [("Bank A/C No.: ", 0), (cfg("BANK_AC"), 1)]); MIX(143.5, 463, [("IFSC: ", 0), (cfg("BANK_IFSC"), 1)])
    MIX(367.5, 447, [("\"Total amount of goods as ", 0), ("per the invoice", 1), ("\"", 0)], 8.3); T(367.5, 457.4, "This is computer generated LR/ Bilty.", 8.3, al="c")
    T(601.5, 437, "Schedule of demurrage charges", 8.4, "DVB", (0, 0, 0), "c"); T(601.5, 447.2, "Demurrage charges applicable from reporting time after:", 8.1, al="c", maxw=234)
    UL(601.5, 457.2, cfg("DEM_AFTER"), 8.4, al="c")
    v = f"₹ {g0(cfg('DEM_RATE'))} Per Hour"; wa = tw("Applicable Charge : ", "DV", 8.4 * K) / K; wb = tw(v, "DVB", 8.4 * K) / K
    T(601.5 - (wa + wb) / 2, 467.6, "Applicable Charge : ", 8.4); UL(601.5 - (wa + wb) / 2 + wa, 467.6, v, 8.4)
    w = T(33, 482.3, "Service Area: ", 8.3, "DVB", (0, 0, 0)); T(33 + w, 482.3, cfg("SERVICE_AREA"), 8.9, "DVB", (.1, .1, .1), maxw=680 - w)
    UL(33, 493, "Receiver's Comments:", 8.3)

def make_pdf(d):
    """LR ka PDF, A4 khadi. 1 copy: photo jaisi (upar ka aadha page). 2/4 copies: har page par 2 LR, beech mein kaatne ki line."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PW, PH)); c.setTitle(f"LR {d.get('lr_no', '')}")
    copies = lr_copy_list()
    for i, COPY in enumerate(copies):
        if i and i % 2 == 0:
            c.showPage()
        draw_lr(c, d, PH if i % 2 == 0 else HALF, COPY)
        if i % 2:
            c.setStrokeColorRGB(.6, .6, .6); c.setLineWidth(.4); c.setDash(3, 3); c.line(0, HALF, PW, HALF); c.setDash()
    c.showPage(); c.save()
    return buf.getvalue()
'''
exec(compile(_PDF_SRC, 'pdf_code', 'exec'), globals())

def prep_logo(data, max_w=900):
    """Logo apne asli rangon mein: bahar ka safed hissa hatao."""
    from PIL import Image, ImageDraw, ImageChops
    im = Image.open(io.BytesIO(data)); im = im.convert("RGBA")
    im.thumbnail((max_w, max_w), Image.LANCZOS)
    if im.getchannel("A").getextrema()[0] >= 250:
        rgb = im.convert("RGB"); m = rgb.copy(); key = (255, 0, 254)
        for xy in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)):
            if min(rgb.getpixel(xy)) > 235:
                ImageDraw.floodfill(m, xy, key, thresh=30)
        diff = ImageChops.difference(m, Image.new("RGB", m.size, key)).convert("L").point(lambda v: 255 if v else 0)
        im.putalpha(diff)
    bb = im.getchannel("A").getbbox()
    buf = io.BytesIO(); (im.crop(bb) if bb else im).save(buf, "PNG")
    return buf.getvalue()

def prep_png(data, ink=None, max_w=700):
    """Logo/signature ki photo ko transparent PNG banata hai (light ya kaale background se)."""
    from PIL import Image, ImageFilter, ImageDraw
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.width > 1100:
        im = im.resize((1100, int(im.height * 1100 / im.width)), Image.LANCZOS)
    if im.mode in ("RGBA", "LA") and im.getchannel("A").getextrema()[0] < 250:
        out = im.convert("RGBA")
    else:
        g = im.convert("L")
        mean = g.resize((1, 1), Image.BOX).getpixel((0, 0))
        if mean > 100:      # halka background (safed/copy ka kaagaz), gehri lakeer
            import numpy as np
            a = np.asarray(im.convert("RGB")).astype(np.float32)
            gg = a.mean(axis=2)
            gi = Image.fromarray(gg.astype(np.uint8))
            bg = np.asarray(gi.filter(ImageFilter.MaxFilter(23)).filter(ImageFilter.GaussianBlur(18))).astype(np.float32)
            al = np.clip((np.clip(bg - gg, 0, 255) - 38) / 45.0, 0, 1)
            al = al ** 0.7                               # halki lakeer thodi gehri
            strong = al > 0.8
            if ink:
                col = tuple(ink)                         # signature: tay kiya hua ink rang
            else:                                        # logo: photo ka apna rang (aam taur par kaala)
                col = tuple(int(x) for x in (np.median(a[strong], axis=0) if strong.sum() > 50 else (0, 0, 0)))
            out = Image.new("RGBA", im.size, col + (0,))
            out.putalpha(Image.fromarray((al * 255).astype(np.uint8)))
        else:               # kaala background, patli outline wali lakeer
            mask = g.point(lambda v: 255 if v > 8 else 0).filter(ImageFilter.MaxFilter(3))
            fl = mask.copy()
            ImageDraw.floodfill(fl, (0, 0), 128)
            filled = fl.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3))
            alpha = filled.filter(ImageFilter.GaussianBlur(1.2))
            out = Image.new("RGBA", im.size, tuple(ink or (10, 25, 140)) + (0,))
            out.putalpha(alpha)
    box = out.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    if box:
        m = 6
        out = out.crop((max(0, box[0] - m), max(0, box[1] - m), min(out.width, box[2] + m), min(out.height, box[3] + m)))
    if out.width > max_w:
        out = out.resize((max_w, int(out.height * max_w / out.width)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()

# ---------- WhatsApp par PDF bhejna (Meta WhatsApp Cloud API) ----------
def wa_ready():
    return bool(S.get("WA_TOKEN") and S.get("WA_PHONE_ID"))

def wa_number(raw):
    n = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return "91" + n if len(n) == 10 else n

def send_wa(pdf_bytes, fname, to, caption, summary):
    """PDF ko WhatsApp par bhejta hai. WA_TEMPLATE ho to approved template (kabhi bhi chalta hai),
    warna seedha document (sirf tab jab samne wale ne pichhle 24 ghante mein business number ko message kiya ho)."""
    import requests
    ver = S.get("WA_API_VERSION", "v25.0")
    base = f"https://graph.facebook.com/{ver}/{S['WA_PHONE_ID']}"
    head = {"Authorization": "Bearer " + str(S["WA_TOKEN"])}
    r = requests.post(base + "/media", headers=head, timeout=60,
                      data={"messaging_product": "whatsapp", "type": "application/pdf"},
                      files={"file": (fname, pdf_bytes, "application/pdf")})
    if r.status_code >= 300:
        raise RuntimeError("PDF upload fail: " + r.text[:300])
    media_id = r.json()["id"]
    to = wa_number(to)
    if S.get("WA_TEMPLATE"):
        msg = {"messaging_product": "whatsapp", "to": to, "type": "template",
               "template": {"name": S["WA_TEMPLATE"], "language": {"code": S.get("WA_LANG", "en")},
                            "components": [
                                {"type": "header", "parameters": [{"type": "document", "document": {"id": media_id, "filename": fname}}]},
                                {"type": "body", "parameters": [{"type": "text", "text": summary}]}]}}
    else:
        msg = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "document",
               "document": {"id": media_id, "filename": fname, "caption": caption}}
    r = requests.post(base + "/messages", headers=head, json=msg, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(r.text[:400])
    return r.json()

def wa_after_download(pdf_bytes, fname, to, caption, summary):
    try:
        send_wa(pdf_bytes, fname, to, caption, summary)
        st.session_state["msg2"] = ("success", f"PDF WhatsApp par {wa_number(to)} ko bhej diya gaya.")
    except Exception as e:
        st.session_state["msg2"] = ("error", f"WhatsApp par nahi gaya: {e}")

MIME = {"wav": "audio/wav", "mp3": "audio/mp3", "m4a": "audio/aac", "aac": "audio/aac",
        "ogg": "audio/ogg", "opus": "audio/ogg", "oga": "audio/ogg", "flac": "audio/flac"}

def do_fill():
    ss = st.session_state
    text = ss.get("spoken", "").strip()
    g = ss.get("audio_gen", 0)
    up, mic = ss.get(f"upl_{g}"), ss.get(f"mic_{g}")
    src = up or mic
    try:
        if not (S.get("GEMINI_API_KEY") or S.get("ANTHROPIC_API_KEY")):
            ss["msg"] = ("error", "API key nahi mili. .streamlit/secrets.toml mein GEMINI_API_KEY daalein, phir app dobara chalayein. Tab tak form haath se bhar sakte hain.")
            return
        if src is not None:
            data = src.getvalue()
            h = hash(data)
            if ss.get("last_audio") != h or not text:
                ext = (src.name.rsplit(".", 1)[-1].lower() if up else "wav")
                mime = MIME.get(ext, "audio/wav")
                fname = "voice." + ("ogg" if ext in ("opus", "oga") else ext)
                ss["spoken"] = text = transcribe(data, mime, fname)
                ss["last_audio"] = h
        if not text:
            ss["msg"] = ("warning", "Pehle bolein, audio file upload karein ya likhein.")
            return
        filled = apply(extract(text))
        empty = [LABEL[k] for k in CORE if not ss["f_" + k]]
        if not get_items(ss):
            empty.insert(0, "Items")
        if filled:
            m = f"{len(filled)} field bhare: " + ", ".join(filled) + "."
            if empty:
                m += " Baaki haath se bharein: " + ", ".join(empty) + "."
            ss["msg"] = ("success", m + " Check karke theek karein.")
        else:
            ss["msg"] = ("warning", "Awaaz/text mein koi field nahi mila. Form haath se bhar sakte hain, ya dobara bolkar dekhein.")
    except Exception as e:
        ss["msg"] = ("error", f"Error: {e}")

def add_item():
    if st.session_state["n_items"] < MAXI:
        st.session_state["n_items"] += 1

def del_item():
    n = st.session_state["n_items"]
    if n > 1:
        for p in ITEMF:
            st.session_state[f"f_{p}_{n - 1}"] = ""
        st.session_state["n_items"] = n - 1

def save_current(d, auto=False):
    """LR ko save/update karta hai. auto=True: PDF download par apne aap."""
    ss = st.session_state
    no = str(d.get("lr_no", "")).strip()
    if not no or not d["consignor"] or not d["consignee"]:
        ss["msg2"] = ("warning" if auto else "error", "LR No, Consignor aur Consignee zaroori hain" + (" - isliye LR save nahi hua." if auto else "."))
        return False
    try:
        if lr_exists(no) and ss.get("edit_lr") != no:
            ss["msg2"] = ("error", f"LR {no} pehle se saved hai, naya save nahi hua. LR number badlein, ya 'Saved LR' se use edit karein.")
            return False
        was = ss.get("edit_lr") == no
        lr_save(d)
        ss["edit_lr"] = no
        ss["msg2"] = ("success", f"LR {no} " + ("update ho gaya." if was else "save ho gaya."))
        return True
    except Exception as e:
        ss["msg2"] = ("error", f"LR save nahi hua: {e}")
        return False

def save_print_cb(d):
    """Save + Print: pehle LR save, phir print khulega."""
    if save_current(d):
        st.session_state["do_print_lr"] = True

def dl_cb(d, *wa):
    save_current(d, auto=True)
    if wa:
        wa_after_download(*wa)

def edit_lr_cb(d):
    for _pick_clear_ in ("consignor", "consignee", "frm", "to"):
        st.session_state["pick_" + _pick_clear_] = None
    ss = st.session_state
    for k in KEYS:
        ss["f_" + k] = str(d.get(k, "") or "")
    items = d.get("items") or []
    ss["n_items"] = max(1, min(len(items), MAXI))
    for i in range(MAXI):
        it = items[i] if i < len(items) else {}
        for p, k in ITEMF.items():
            ss[f"f_{p}_{i}"] = str(it.get(k, "") or "")
    for k, opts in (("ftype", FTYPES), ("mode", MODES), ("dtype", DTYPES), ("payby", PAYBY)):
        ss["f_" + k] = d.get(k) if d.get(k) in opts else opts[0]
    ss["f_weight"] = wtxt(d, "weight")
    ss["f_sign"] = bool(d.get("sign", True)); ss["f_qr"] = bool(d.get("qr", True))
    gm = gst_master()
    ss["f_cnor_gst"] = d.get("consignor_gst") or gm.get(_pkey(d.get("consignor")), "")
    ss["f_cnee_gst"] = d.get("consignee_gst") or gm.get(_pkey(d.get("consignee")), "")
    ss["f_po"] = d.get("po_no", "")
    ss["f_runit"] = d.get("runit") if d.get("runit") in RATE_UNITS else "PKG"
    try:
        ss["f_date"] = dt.date.fromisoformat(str(d.get("date")))
    except ValueError:
        ss["f_date"] = dt.date.today()
    ss["edit_lr"] = d["lr_no"]
    ss["page"] = "Naya LR"

def calc_freight(items, unit, weight):
    """Freight Rate se Basic Freight. PKG: nag x rate (har item), FIXED: rate ka jod, MT/KG: wajan x rate. Na bane to None."""
    if not any(num(it.get("rate")) for it in items):
        return None
    if unit == "PKG":
        return round(sum(num(it.get("packages")) * num(it.get("rate")) for it in items), 2)
    if unit == "FIXED":
        return round(sum(num(it.get("rate")) for it in items), 2)
    w, wu = parse_wt(weight)
    return rate_amount(w if w else "", next(it["rate"] for it in items if num(it.get("rate"))), unit) if wu != "Fixed" else None

def _lr_rate_cb():
    """LR form: Freight Rate / nag / weight / unit badla to Basic Freight apne aap."""
    ss = st.session_state
    a = calc_freight(get_items(ss), ss.get("f_runit"), ss.get("f_weight", ""))
    if a is not None:
        ss["f_freight"] = f"{a:.2f}".rstrip("0").rstrip(".")

@st.fragment
def _party_block():
    """Consignor/Consignee aur From/To: dropdown chunne par sirf ye hissa dobara chalta hai - jaldi select hota hai."""
    for who, gk in (("consignor", "f_cnor_gst"), ("consignee", "f_cnee_gst")):
        st.selectbox(f"📋 Saved {who.capitalize()} chunein", _pn, index=None, key="pick_" + who,
                     placeholder="Naam type karke dhoondhein, ya neeche naya naam likhein" if _pn else "Abhi koi party saved nahi - neeche naam likhein",
                     on_change=_party_pick_cb, args=(who,))
        n1, n2, n3 = st.columns([2, 1.3, 1])
        n1.text_input(who.capitalize(), key="f_" + who, on_change=_party_gst_cb, args=(who,))
        n2.text_input(f"{who.capitalize()} GSTIN", key=gk, on_change=_gst_upper_cb, args=(gk,), placeholder="ek baar daalein, yaad rahega")
        n3.text_input(f"{who.capitalize()} Mobile", key=f"f_{who}_mob")
        st.text_input(f"{who.capitalize()} Address", key=f"f_{who}_addr")
        g = str(ss.get(gk, "")).strip()
        if g and not GSTIN_RE.match(g):
            st.caption("⚠️ GSTIN sahi nahi lag raha (15 akshar, jaise 23AAACJ7097D1ZX)")
    c1, c2 = st.columns(2)
    _pl = place_names()
    for col_, k, lab in ((c1, "frm", "From"), (c2, "to", "To")):
        col_.selectbox(f"📋 Saved {lab} chunein", _pl, index=None, key="pick_" + k,
                       placeholder="Jagah type karke dhoondhein", on_change=_place_pick_cb, args=(k,))
        col_.text_input(lab, key="f_" + k)
    _okp = all(str(st.session_state.get("f_" + _w) or "").strip() for _w in ("consignor", "consignee"))
    if not st.session_state.get("_pb_full") and st.session_state.get("_pb_okp") != _okp:
        st.session_state["_pb_okp"] = _okp
        st.rerun()   # dono party bhar gaye/khaali hue: poora page taaza (Save button chalu/band)
    st.session_state["_pb_okp"] = _okp

def reset_form():
    for _pick_clear_ in ("consignor", "consignee", "frm", "to"):
        st.session_state["pick_" + _pick_clear_] = None
    st.session_state["edit_lr"] = None
    st.session_state["n_items"] = 1
    for i in range(MAXI):
        for p in ITEMF:
            st.session_state[f"f_{p}_{i}"] = ""
    for k in KEYS:
        st.session_state["f_" + k] = ""
    for k in ("ftype", "mode", "dtype", "payby", "runit", "sign", "qr", "date"):
        st.session_state.pop("f_" + k, None)   # init() wapas shuruaati value rakhega
    st.session_state["f_cnor_gst"] = ""; st.session_state["f_cnee_gst"] = ""; st.session_state["f_po"] = ""
    st.session_state["spoken"] = ""
    st.session_state["last_audio"] = None
    # mic recording aur upload ki hui file bhi hatao: naya key = naya khaali widget
    _g = st.session_state.get("audio_gen", 0)
    for _k in (f"mic_{_g}", f"upl_{_g}"):
        st.session_state.pop(_k, None)
    st.session_state["audio_gen"] = _g + 1

# ---------- BILL / INVOICE (har LR ka ek bill, GST invoice format) ----------
GST_STATES = {"01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory"}
TAX_OPTS = {   # GST: RCM 5% ki table dikhe (total mein nahi judta) | Non GST: tax ka kuch nahi chhapta
    "RCM5": "GST (RCM 5%)",
    "NONE": "Non GST",
}

def tax_mode(v):
    """Purane bill/party mein 5%/12%/18% wala option tha - ab GST matlab RCM 5%."""
    v = str(v or "")
    return "RCM5" if v.startswith(("RCM", "FCM")) else "NONE"
TAX_RATE = {"NONE": 0, "RCM5": 5, "FCM5": 5, "FCM12": 12, "FCM18": 18}

def state_of(gstin, fallback=""):
    """GSTIN ke pehle 2 ank se state code. Na ho to fallback code."""
    g = str(gstin or "").strip()
    code = g[:2] if len(g) >= 2 and g[:2].isdigit() else str(fallback or "")
    return code, GST_STATES.get(code, "")

def inr(x):
    """Indian style: 1,23,456.00"""
    v = round(float(x or 0) + 1e-9, 2)
    neg = v < 0; v = abs(v)
    whole, dec = f"{v:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + "," + tail
    return ("-" if neg else "") + whole + "." + dec

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
def _w99(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))
def _w999(n):
    h, r = divmod(n, 100)
    return ((_ONES[h] + " Hundred" + (" " if r else "")) if h else "") + (_w99(r) if r else "")
def words_in(n):
    n = int(n)
    if n == 0:
        return "Zero"
    out = []
    for div, name in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        q, n = divmod(n, div)
        if q:
            out.append((words_in(q) if q > 99 else _w99(q)) + " " + name)
    if n:
        out.append(_w999(n))
    return " ".join(out)
def amount_words(x):
    v = round(float(x or 0) + 1e-9, 2)
    r, p = int(v), int(round((v - int(v)) * 100))
    return "INR " + words_in(r) + (f" and {words_in(p)} paise" if p else "") + " Only"

def tax_calc(b):
    """(rate, igst?, taxable, half/igst amount, total tax, grand total)"""
    mode = tax_mode(b.get("tax")); rate = TAX_RATE.get(mode, 0)
    taxable = num(b.get("amount"))
    comp = state_of(cfg("GSTIN"), "23")[0] or "23"
    buyer = b.get("buyer_state") or comp
    igst = buyer != comp
    tax = round(taxable * rate / 100, 2)
    grand = taxable + (tax if mode.startswith("FCM") else 0)
    return rate, igst, taxable, tax, grand

def fmt_d(x):
    try:
        return dt.date.fromisoformat(str(x)).strftime("%d-%b-%y")
    except ValueError:
        return str(x or "")

# ---- chhoti key-value jagah (online: Supabase special row, laptop: settings) ----
def kv_get(key):
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + SBT + f"?select=data&lr_no=eq.{key}", headers=sb[1], timeout=20)
        _chk(r)
        rows = r.json()
        return rows[0]["data"] if rows else ""
    with db() as c:
        r = c.execute("select v from settings where k=?", (key,)).fetchone()
    return r[0] if r and r[0] else ""

def kv_set(key, val):
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + SBT + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": key, "data": val, "updated": "2000-01-01T00:00:00Z"})
        _chk(r)
        return
    with db() as c:
        c.execute("insert or replace into settings values(?,?)", (key, val))

PARTY_KEY = "__BILL_PARTIES__"
def bill_parties():
    try:
        return json.loads(kv_get(PARTY_KEY) or "{}")
    except Exception:
        return {}

def bill_party_save(name, addr, gstin, state, tax, mob=None):
    if not str(name).strip():
        return
    p = bill_parties()
    rec = dict(p.get(_pkey(name), {}))
    rec.update({"name": str(name).strip(), "addr": addr, "gstin": str(gstin).strip().upper(), "state": state, "tax": tax})
    if mob is not None:
        rec["mob"] = str(mob).strip()
    p[_pkey(name)] = rec
    kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()

def bill_party_delete(name):
    p = bill_parties()
    if p.pop(_pkey(name), None) is not None:
        kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()

def bill_numbers(skip_lr=None, rows=None):
    out = {}
    try:
        for x in (rows if rows is not None else lr_all()):
            b = x.get("bill") or {}
            if b.get("inv_no") and _norm_no(x["lr_no"]) != _norm_no(skip_lr):
                out[_norm_no(b["inv_no"])] = x["lr_no"]
    except Exception:
        pass
    return out

def next_bill_no():
    pre = cfg("BILL_PREFIX", "INV/")
    try:
        start = int(cfg("BILL_START", "1") or 1)
    except ValueError:
        start = 1
    best = None   # sabse bada (aakhri) bill number - prefix chahe jo ho
    for k in bill_numbers():
        m = re.search(r"(\d+)$", k)
        if m and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), k[:m.start()], len(m.group(1)))
    if best is None or best[0] < start:
        return f"{pre}{start}"
    n, p, w = best   # jaise aakhri 234 tha to 235 (aage ke 0 bhi wahi rahenge: 009 -> 010)
    return f"{p}{str(n + 1).zfill(w)}"

def lr_line(d):
    """Ek LR se bill ki ek line: LR no, description, quantity, rate, amount (saare charges ke saath)."""
    items = d.get("items") or []; u = d.get("runit"); t = lr_totals(d)
    rates = {num(it.get("rate")) for it in items}
    pk = sum(num(it.get("packages")) for it in items)
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(d.get("weight") or ""))
    qty = f"{m.group(0)} {d['wunit']}" if m and d.get("wunit") in ("MT", "KG") else f"{pk:g} Nag" if pk else "1 Fixed"
    if u == "PKG" and pk:
        qty = f"{pk:g} Nag"
    descr = f"{d.get('consignor', '')} {d.get('frm', '')} TO {d.get('consignee', '')} {d.get('to', '')}"
    chg = t["total"] - num(d.get("freight"))
    if chg > 0:
        descr += f" (FREIGHT {num(d.get('freight')):g} + OTHER CHARGES {chg:g})"
    # rate tabhi dikhe jab Quantity x Rate = Amount baithta ho
    rate = next((it["rate"] for it in items if num(it.get("rate"))), "")
    if u not in RATE_UNITS or not rate or (u in ("PKG", "FIXED") and len(rates) > 1) or rate_amount(qty, rate, u) != t["total"]:
        rate, u = "", "FIXED"
    return {"lr_no": str(d.get("lr_no", "")), "descr": re.sub(r"\s+", " ", descr).strip().upper(), "qty": qty, "rate": rate, "runit": u,
            "amount": f"{t['total']:.2f}".rstrip("0").rstrip(".") if t["total"] else ""}

RATE_UNITS = {"PKG": "Per Nag", "KG": "Per KG", "MT": "Per MT", "FIXED": "Fixed"}

def rate_txt(x):
    """Bill par rate: jaise '850.00/MT' ya '2.50/KG'; rate na ho to khaali."""
    r = num(x.get("rate"))
    if not r:
        return ""
    u = str(x.get("runit") or "").upper()
    return inr(r) + (f"/{u}" if u in ("MT", "KG") else "/NAG" if u == "PKG" else "")

def rate_amount(qty, rate, unit):
    """Quantity x Rate (MT/KG badal kar). Fixed ho to rate hi amount. Na bane to None."""
    r = num(rate)
    if not r:
        return None
    unit = str(unit or "").upper()
    if unit == "FIXED":
        return round(r, 2)
    m = re.match(r"\s*([\d,]*\.?\d+)\s*([A-Za-z]*)", str(qty or ""))
    if not m:
        return None
    q = float(m.group(1).replace(",", "")); qu = m.group(2).upper()
    if (unit == "PKG") == (qu in ("MT", "KG")):
        return None   # nag ka rate wajan par (ya ulta) nahi lagta
    if qu == "MT" and unit == "KG":
        q *= 1000
    elif qu == "KG" and unit == "MT":
        q /= 1000
    return round(q * r, 2)

def bill_lines(d, b):
    """Bill ki saari lines (purane ek-LR wale bill ke liye bhi)."""
    ls = [x for x in (b.get("lines") or []) if isinstance(x, dict)]
    if ls:
        return ls
    return [{"lr_no": str(d.get("lr_no", "")), "descr": b.get("descr", ""), "qty": b.get("qty", ""),
             "rate": b.get("rate", ""), "runit": b.get("runit", ""), "amount": b.get("amount", "")}]

def qty_total(lines):
    """Sab line ka unit ek ho to jod (jaise 3 Fixed), warna khaali."""
    tot, unit = 0.0, None
    for ln in lines:
        m = re.match(r"\s*([\d,]*\.?\d+)\s*(.*)$", str(ln.get("qty", "") or ""))
        if not m:
            return ""
        u = m.group(2).strip().upper()
        if unit is None:
            unit = u
        elif u != unit:
            return ""
        tot += float(m.group(1).replace(",", ""))
    if unit is None:
        return ""
    u0 = next((re.match(r"\s*[\d,.]+\s*(.*)$", str(l.get("qty"))).group(1).strip() for l in lines), unit)
    return f"{tot:g} {u0}"

def bill_defaults(d):
    """LR se bill ke shuru ke details."""
    ln = lr_line(d)
    qty, descr = ln["qty"], ln["descr"]
    return {"lines": [ln], "lrs": [str(d.get("lr_no", ""))], "inv_no": next_bill_no(), "inv_date": str(dt.date.today()), "bill_to": "Consignor",
            "buyer": d.get("consignor", ""), "ship_same": True, "shipto": d.get("consignee", ""),
            "dn": d.get("lr_no", ""), "dn_date": str(d.get("date", "")), "disp_doc": d.get("lr_no", ""),
            "through": "BY TRUCK", "dest": d.get("to", ""), "vehicle": d.get("truck", ""),
            "ref": "", "order": "", "other": "", "lading": "", "remarks": "",
            "descr": descr, "hsn": "996791", "qty": qty,
            "amount": ln["amount"], "sign": True}

def _rupee(c, x, y, sz):
    """Rupee ka nishaan (Helvetica mein nahi hota), x,y = baseline ka baayan kona."""
    w = sz * 0.55; t = y + sz * 0.70
    c.setLineWidth(sz * 0.07); c.setStrokeColorRGB(0, 0, 0)
    c.line(x, t, x + w, t); c.line(x, t - sz * 0.22, x + w, t - sz * 0.22)
    p = c.beginPath(); p.moveTo(x, t); p.curveTo(x + w * 0.95, t, x + w * 0.95, t - sz * 0.42, x, t - sz * 0.42)
    c.drawPath(p, stroke=1, fill=0)
    c.line(x, t - sz * 0.42, x + w * 0.8, y)
    return w + sz * 0.25

BANK_FIELDS = [("BANK_HOLDER", "A/c Holder (bank khate ka naam)", ""), ("BANK_NAME", "Bank ka naam (LR aur bill par)", ""),
               ("BANK_AC", "Bank A/c No.", ""), ("BANK_BRANCH", "Bank Branch ka address (sirf bill par)", ""), ("BANK_IFSC", "IFSC Code", "")]

def bank_details():
    return [(lab, cfg(k, dflt).strip()) for (k, _l, dflt), lab in zip(BANK_FIELDS, ("A/c Holder", "Bank Name", "A/c No.", "Branch", "IFSC"))
            if cfg(k, dflt).strip()]

def stamp_parts():
    """Stamp ko do hisson mein kaato (upar naam, neeche Proprietor) - beech mein sign ki jagah."""
    from PIL import Image
    im = Image.open(STAMP).convert("RGBA")
    al, w_ = im.getchannel("A").tobytes(), im.width
    rows = [max(al[y * w_:(y + 1) * w_]) > 60 for y in range(im.height)]
    ys = [y for y, r in enumerate(rows) if r]
    cut = None
    for p, q in zip(ys, ys[1:]):
        if q - p > im.height * 0.08 and (cut is None or q - p > cut[1] - cut[0]):
            cut = (p, q)
    pieces = [im.crop((0, 0, im.width, cut[0] + 3)), im.crop((0, cut[1] - 3, im.width, im.height))] if cut else [im]
    out = []
    for pc in pieces:
        bio = io.BytesIO(); pc.save(bio, "PNG"); bio.seek(0); out.append((bio, pc.height))
    return out, im.width

def make_bill_pdf(d, b):
    """Tax Invoice - halke neele patte (colourful), A4."""
    W, H = 595.0, 842.0
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Invoice {b.get('inv_no', '')}")
    BLUE, BLUE2, LINE = (0.78, 0.91, 0.96), (0.60, 0.82, 0.93), (0.18, 0.33, 0.47)
    NAVY, ORANGE, BLACK = (0.04, 0.22, 0.42), (0.04, 0.24, 0.40), (0, 0, 0)
    B, R = "Helvetica-Bold", "Helvetica"
    X0, X1 = 16.0, 579.0
    XR = 352.0   # daayein khane ki shuruat
    Y = lambda y: H - y

    def T(x, y, s, sz=7.5, f=B, al="l", maxw=None, col=BLACK):
        s = str(s or "")
        if not s:
            return
        while maxw and tw(s, f, sz) > maxw and sz > 4:
            sz -= 0.25
        c.setFillColorRGB(*col); put(c, x, Y(y), s, f, sz, al)
    def KV(x, y, k, v, maxw=200, sz=7.5):
        """'Label: value' - label neela, value kaala."""
        k = k + ":"
        T(x, y, k, sz, B, col=NAVY)
        T(x + tw(k, B, sz) + 4, y, v, sz, B, maxw=max(20, maxw - tw(k, B, sz) - 4))
    def L(x1, y1, x2, y2, w=0.6):
        c.setStrokeColorRGB(*LINE); c.setLineWidth(w); c.line(x1, Y(y1), x2, Y(y2))
    def BAND(y1, y2, col=BLUE, x1=X0, x2=X1):
        c.setFillColorRGB(*col); c.rect(x1, Y(y2), x2 - x1, y2 - y1, stroke=0, fill=1)
    def wrap(s, f, sz, w):
        out = []
        for part in str(s or "").split("\n"):
            out += wrap_any(part, f, sz, w) or [""]
        return out

    COMPANY = cfg("COMPANY_NAME", "Your Transport Company")
    cg = str(cfg("GSTIN")).strip().upper()
    ccode, cstate = state_of(cg, "23")
    rate, igst, taxable, tax, grand = tax_calc(b)
    mode = tax_mode(b.get("tax"))
    blines = bill_lines(d, b)
    lrs = b.get("lrs") or [str(d.get("lr_no", ""))]
    copies = [x.strip().upper() for x in str(cfg("BILL_COPIES", "ORIGINAL FOR RECIPIENT")).split(",") if x.strip()] or [""]

    for COPY in copies:
        c.setFillColorRGB(1, 1, 1); c.rect(0, 0, W, H, stroke=0, fill=1)
        BAND(10, 14)
        if COPY:
            T(X1, 24, f"({COPY})", 7.5, B, "r")
        T(W / 2, 33, "INVOICE", 10, B, "c", col=NAVY)

        # ---------- company patti ----------
        BAND(38, 106)
        if os.path.exists(LOGO):
            try:
                c.drawImage(img(LOGO), X0 + 4, Y(104), 64, 64, preserveAspectRatio=True, anchor="c", mask="auto")
            except Exception:
                pass
        T(W / 2 + 18, 64, COMPANY.upper(), 27, B, "c", maxw=X1 - X0 - 120, col=ORANGE)   # bada naam
        yy = 77
        for ln in wrap(cfg("COMPANY_ADDRESS").upper().replace("\n", ", "), B, 7.5, 420)[:2]:
            T(W / 2 + 18, yy, ln, 7.5, B, "c", maxw=440); yy += 9
        mob = ", ".join(m.strip() for m in str(cfg("MOBILES")).split(",") if m.strip())
        info = "  |  ".join(x for x in (f"Mob: {mob}" if mob else "", cfg("EMAIL"), f"PAN: {cg[2:12]}" if len(cg) == 15 else "") if x)
        if info:
            T(W / 2 + 18, min(yy, 102), info, 7, B, "c", maxw=440)
        BAND(106, 119, BLUE2)
        T(W / 2, 115.5, f"GSTIN/UIN: {cg}" + (f"      State Name: {cstate}, Code: {ccode}" if cstate else ""), 8, B, "c")
        L(X0, 106, X1, 106); L(X0, 119, X1, 119)

        # ---------- Buyer + Invoice ki details ----------
        def party(y0, label, name, addr, gstin, scode, with_gst=True):
            T(X0 + 6, y0, label, 7.5, B, col=NAVY)
            yv = y0 + 10
            T(X0 + 6, yv, str(name or "").upper(), 8, B, maxw=XR - X0 - 16); yv += 9.5
            for ln in wrap(str(addr or "").upper(), B, 7.2, XR - X0 - 16)[:4]:
                T(X0 + 6, yv, ln, 7.2, B); yv += 9
            sname = GST_STATES.get(scode or "", "")
            if sname:
                T(X0 + 6, yv, f"State Name: {sname}   Code: {scode}", 7.2, B); yv += 9
            if gstin and with_gst:
                KV(X0 + 6, yv, "GSTIN/UIN", gstin, 300, 7.2); yv += 9
            return yv
        y0 = 129
        ly = party(y0, "Buyer (Bill to)", b.get("buyer"), b.get("buyer_addr"), b.get("buyer_gstin"), b.get("buyer_state"))
        lr_txt = ", ".join(lrs) if len(lrs) <= 4 else f"{lrs[0]} ... {lrs[-1]} ({len(lrs)} LR)"
        ry = y0
        for k, v in (("Invoice No.", b.get("inv_no")), ("Dated", fmt_d(b.get("inv_date"))), ("LR No.", lr_txt),
                     ("Buyer's Order No.", b.get("order")), ("Reference No. & Date.", b.get("ref"))):
            KV(XR, ry, k, v, X1 - XR - 6); ry += 10
        y1 = max(ly, ry) + 2
        L(X0, y1, X1, y1); L(XR - 8, 119, XR - 8, y1)

        # ---------- Consignee (neeli patti) ----------
        if b.get("ship_same", True):
            sn, sa, sg, ss_ = b.get("buyer"), b.get("buyer_addr"), b.get("buyer_gstin"), b.get("buyer_state")
        else:
            sn, sa, sg, ss_ = b.get("shipto"), b.get("ship_addr"), b.get("ship_gstin"), b.get("ship_state")
        h2 = 10 + 9.5 + 9 * len(wrap(str(sa or "").upper(), B, 7.2, XR - X0 - 16)[:4]) + (9 if GST_STATES.get(ss_ or "") else 0) + 6
        BAND(y1, y1 + h2)
        party(y1 + 10, "Consignee (Ship to)", sn, sa, sg, ss_, with_gst=False)
        if sg:
            KV(XR, y1 + 10, "GSTIN/UIN", sg, X1 - XR - 6)
        y2 = y1 + h2
        L(X0, y2, X1, y2)

        # ---------- Dispatch ----------
        left = (("Delivery Note", b.get("dn")), ("Delivery Note Date", fmt_d(b.get("dn_date"))), ("Dispatch Doc No.", b.get("disp_doc")),
                ("Dispatched through", b.get("through")))
        right = (("Destination", b.get("dest")), ("Motor Vehicle No.", b.get("vehicle")), ("Bill of Lading/LR-RR No.", b.get("lading")),
                 ("Other References", b.get("other")))
        yy = y2 + 10
        for (k1, v1), (k2, v2) in zip(left, right):
            KV(X0 + 6, yy, k1, v1, XR - X0 - 16); KV(XR, yy, k2, v2, X1 - XR - 6); yy += 10
        y3 = yy
        L(X0, y3, X1, y3)

        # ---------- Bill QR ----------
        QS = 92.0 if len(blines) <= 12 else 64.0   # bahut LR hon to QR chhota, items ko jagah
        XB = X0 + 150          # bank details yahan se (QR ke baju mein)
        XQ = X1 - QS - 12      # QR yahan se
        BAND(y3 + 6, y3 + 19, BLUE, X0, X0 + 120)
        T(X0 + 6, y3 + 15.5, "Bill QR", 9, B, col=NAVY)
        for k_, ln in enumerate(wrap("Is QR ko phone se scan karke ye bill dekhein.", R, 7.2, XB - X0 - 14)):
            T(X0 + 6, y3 + 34 + 9 * k_, ln, 7.2, R)
        for k_, ln in enumerate(wrap(f"Scan this QR to view invoice {b.get('inv_no', '')}.", R, 7.2, XB - X0 - 14)):
            T(X0 + 6, y3 + 58 + 9 * k_, ln, 7.2, R)
        bank = bank_details()
        bh = 0
        if bank:
            # bank details alag rang mein highlight: halka peela dabba, orange heading, value gehre laal bold
            HL, HEAD, VAL, BS = (1.0, 0.97, 0.85), (0.72, 0.52, 0.16), (0.04, 0.22, 0.42), 7.8
            bw = XQ - XB - 18
            rows = []
            for k, v in bank:
                if k == "Branch":
                    rows.append(("Branch:", None))
                    rows += [(None, ln) for ln in wrap(v.upper(), B, BS, bw)[:4]]
                else:
                    rows.append((k, v.upper() if k != "Bank Name" else v))
            bh = 30 + 10 * len(rows)
            BAND(y3 + 1, y3 + bh - 2, HL, XB + 1, XQ - 7)
            BAND(y3 + 4, y3 + 19, HEAD, XB + 1, XQ - 7)
            T(XB + 6, y3 + 15, "COMPANY'S BANK DETAILS", 9, B, col=(1, 1, 1))
            yb = y3 + 31
            for k, v in rows:
                if v is None:
                    T(XB + 6, yb, k, BS, B, col=NAVY)
                elif k is None:
                    T(XB + 6, yb, v, BS, B, col=VAL)
                else:
                    T(XB + 6, yb, k + ":", BS, B, col=NAVY)
                    kw = tw(k + ":", B, BS) + 4
                    T(XB + 6 + kw, yb, v, BS + (0.6 if k in ("A/c No.", "IFSC") else 0), B, col=VAL, maxw=bw - kw)
                yb += 10
            L(XB, y3, XB, y3 + max(QS + 8, bh)); L(XQ - 6, y3, XQ - 6, y3 + max(QS + 8, bh))
        try:
            _draw_qr(c, bill_qr_payload(d, b), X1 - QS - 8, y3 + 4, QS, H)
        except Exception:
            pass
        y4 = y3 + max(QS + 8, bh)

        # ---------- neeche se upar: footer, sign, declaration, remarks/bank, tax, words, total ----------
        FOOT = 830.0
        BAND(FOOT - 12, FOOT); T(W / 2, FOOT - 3.5, "This is a Computer Generated Invoice", 8, B, "c", col=NAVY)
        has_stamp = os.path.exists(STAMP)
        s_top = FOOT - 12 - (74 if has_stamp else 60)
        L(X0, s_top, X1, s_top); L(W / 2, s_top, W / 2, FOOT - 12)
        T(X0 + 6, s_top + 11, "Customer's Seal and Signature", 7.5, B, col=NAVY)
        if has_stamp:
            # rubber stamp: upar company ka naam, neeche Proprietor - beech mein jagah banakar sign Proprietor ke upar
            SW_ = 186.0
            try:
                parts, pw = stamp_parts()
                k_ = SW_ / pw
                sx = X1 - SW_ - 8
                (top, th), (bot, bh_) = parts[0], parts[-1]
                c.drawImage(ImageReader(top), sx, Y(s_top + 5 + th * k_), SW_, th * k_, mask="auto")
                c.drawImage(ImageReader(bot), sx, Y(FOOT - 15), SW_, bh_ * k_, mask="auto")
                g_top, g_bot = s_top + 5 + th * k_, FOOT - 15 - bh_ * k_   # sign ki jagah
            except Exception:
                g_top, g_bot = s_top + 20, FOOT - 30
            if b.get("sign", True) and os.path.exists(SIGN):
                try:
                    c.drawImage(ImageReader(SIGN), X1 - 8 - 120, Y(g_bot - 1), 110, g_bot - g_top - 2, preserveAspectRatio=True, anchor="c", mask="auto")
                except Exception:
                    pass
        else:
            T(X1 - 6, s_top + 11, f"for {COMPANY.upper()}", 7.5, B, "r", maxw=W / 2 - 20, col=ORANGE)
            if b.get("sign", True) and os.path.exists(SIGN):
                try:
                    c.drawImage(ImageReader(SIGN), X1 - 160, Y(s_top + 49), 140, 34, preserveAspectRatio=True, anchor="c", mask="auto")
                except Exception:
                    pass
            T(X1 - 6, FOOT - 16, "Authorized Signatory", 7.5, B, "r", col=NAVY)
        d_top = s_top - 24
        T(X0 + 6, d_top + 9, "Declaration", 7.5, B, col=NAVY)
        T(X0 + 6, d_top + 19, "We declare that this invoice shows the actual price of the services described and that all particulars are true and correct.", 7, B, maxw=X1 - X0 - 12)
        bank = []   # bank details ab QR ke baju mein
        rem = re.sub(r"\s+", " ", str(b.get("remarks", "") or "")).strip()
        rb_h = 0
        if bank or rem:
            rl = wrap(rem.upper(), B, 7, X1 - X0 - 20)[:3] if rem else []
            rb_h = 14 + 9 * max(len(bank), len(rl), 1) + 4
            rb_top = d_top - rb_h
            L(X0, d_top, X1, d_top)
            if rem:
                T(X0 + 6, rb_top + 10, "Remarks", 7.5, B, col=NAVY)
                for k_, ln in enumerate(rl):
                    T(X0 + 6, rb_top + 20 + 9 * k_, ln, 7, B)
            if bank:
                T(XR, rb_top + 10, "Company's Bank Details", 7.5, B, col=NAVY)
                for k_, (k, v) in enumerate(bank):
                    KV(XR, rb_top + 20 + 9 * k_, k, v, X1 - XR - 6, 7)
            d_top = rb_top
        L(X0, d_top, X1, d_top)
        # tax analysis
        tx_top = d_top
        if mode != "NONE":
            th = 13 + 22 + 12 + 12 + 13 + (11 if mode.startswith("RCM") else 0)
            tx_top = d_top - th
            yt = tx_top
            BAND(yt, yt + 13); T(W / 2, yt + 9.5, "Tax Analysis", 8, B, "c", col=NAVY); L(X0, yt + 13, X1, yt + 13)
            yh = yt + 13
            if igst:
                cols = [X0, 300, 380, 430, 505, X1]
                heads = [("HSN/SAC", 0, 1), ("Taxable Value", 1, 2), ("IGST", 2, 4), ("Total Tax Amount", 4, 5)]
            else:
                cols = [X0, 250, 320, 355, 415, 450, 510, X1]
                heads = [("HSN/SAC", 0, 1), ("Taxable Value", 1, 2), ("CGST", 2, 4), ("SGST/UTGST", 4, 6), ("Total Tax Amount", 6, 7)]
            BAND(yh, yh + 22, (0.88, 0.95, 0.98))
            for lab, a_, b_ in heads:
                mid = (cols[a_] + cols[b_]) / 2
                if b_ - a_ == 2:
                    T(mid, yh + 9, lab, 7.3, B, "c", col=NAVY); L(cols[a_], yh + 11, cols[b_], yh + 11)
                    T((cols[a_] + cols[a_ + 1]) / 2, yh + 19, "Rate", 6.8, B, "c", col=NAVY)
                    T((cols[a_ + 1] + cols[b_]) / 2, yh + 19, "Amount", 6.8, B, "c", col=NAVY)
                else:
                    T(mid, yh + 14, lab, 7.3, B, "c", col=NAVY)
            half = round(tax / 2, 2); other = round(tax - half, 2)
            r1, r2 = yh + 22, yh + 34
            L(X0, r1, X1, r1); L(X0, r2, X1, r2); L(X0, r2 + 12, X1, r2 + 12)
            for xv in cols[1:-1]:
                L(xv, yh + (11 if xv in (cols[3],) or (not igst and xv == cols[5]) else 0), xv, r2 + 12)
            T(X0 + 6, r1 + 9, b.get("hsn"), 7.3, B)
            vals = ([inr(taxable), f"{rate:g}%", inr(tax), inr(tax)] if igst else
                    [inr(taxable), f"{rate / 2:g}%", inr(half), f"{rate / 2:g}%", inr(other), inr(tax)])
            for k_, v in enumerate(vals):
                T(cols[k_ + 2] - 4, r1 + 9, v, 7.3, B, "r")
            T(cols[1] - 6, r2 + 9, "Total", 7.5, B, "r")
            tvals = ([inr(taxable), "", inr(tax), inr(tax)] if igst else [inr(taxable), "", inr(half), "", inr(other), inr(tax)])
            for k_, v in enumerate(tvals):
                T(cols[k_ + 2] - 4, r2 + 9, v, 7.5, B, "r")
            yw = r2 + 12
            BAND(yw, yw + 13); L(X0, yw + 13, X1, yw + 13)
            KV(X0 + 6, yw + 9.5, "Tax Amount (in words)", amount_words(tax), X1 - X0 - 12, 7.5)
            if mode.startswith("RCM"):
                T(X0 + 6, yw + 22, "Amount of tax subject to Reverse Charge: Yes", 7.3, B, col=NAVY)
            L(X0, tx_top, X1, tx_top)
        # amount in words
        aw_top = tx_top - 14
        BAND(aw_top, tx_top); L(X0, aw_top, X1, aw_top)
        KV(X0 + 6, aw_top + 10, "Amount Chargeable (in words)", amount_words(grand), X1 - X0 - 60, 7.5)
        T(X1 - 6, aw_top + 10, "E. & O.E", 7.3, "Helvetica-BoldOblique", "r")
        tot_b, tot_t = aw_top, aw_top - 24   # Total line oonchi (bada font)

        # ---------- items ----------
        CX = [X0, 38, 84, 336, 384, 436, 500, X1]
        ih = y4 + 22
        BAND(y4, ih); L(X0, y4, X1, y4); L(X0, ih, X1, ih)
        for k_, (lab, a_) in enumerate((("Sl", 0), ("Bilty No.", 1), ("Description of Services", 2), ("HSN/SAC", 3),
                                         ("Quantity", 4), ("Rate", 5), ("Amount", 6))):
            T((CX[a_] + CX[a_ + 1]) / 2, y4 + 14, lab, 7.5, B, "c", col=NAVY)
        avail = tot_t - ih - 10
        pitch = None
        for fs in (8.5, 8, 7.5, 7, 6.5, 6, 5.5):
            lh = fs + 2.5
            wraps = [wrap(str(x.get("descr", "")).upper(), B, fs, CX[3] - CX[2] - 10)[:4] for x in blines]
            need = sum(max(1, len(w)) * lh + 4 for w in wraps)
            if need <= avail:
                break
        if need > avail:
            wraps = [w[:1] for w in wraps]; pitch = avail / max(1, len(blines))
        ly = ih + 6 + fs
        for i_, (x, w) in enumerate(zip(blines, wraps)):
            y_ = ly
            T((CX[0] + CX[1]) / 2, y_, str(i_ + 1), min(fs, 8), B, "c")
            T(CX[1] + 3, y_, x.get("lr_no"), min(fs, 8), B, maxw=CX[2] - CX[1] - 5)
            for ln in (w or [""]):
                T(CX[2] + 5, ly, ln, fs, B); ly += lh
            T((CX[3] + CX[4]) / 2, y_, b.get("hsn"), min(fs, 8), B, "c", maxw=CX[4] - CX[3] - 4)
            T((CX[4] + CX[5]) / 2, y_, x.get("qty"), min(fs, 8), B, "c", maxw=CX[5] - CX[4] - 4)
            T((CX[5] + CX[6]) / 2, y_, rate_txt(x), min(fs, 8), B, "c", maxw=CX[6] - CX[5] - 4)
            T(X1 - 5, y_, inr(num(x.get("amount"))), fs, B, "r", maxw=X1 - CX[6] - 8)
            ly += 4
            if pitch:
                ly = y_ + pitch
        L(X0, tot_t, X1, tot_t)
        for xv in CX[1:-1]:
            L(xv, y4, xv, tot_b)
        T(CX[3] - 6, tot_t + 17.5, "TOTAL", 14, B, "r", col=NAVY)
        T((CX[4] + CX[5]) / 2, tot_t + 16.5, qty_total(blines) if len(blines) > 1 else b.get("qty"), 10, B, "c", maxw=CX[5] - CX[4] - 4)
        gs = inr(grand); gsz = 13.5
        while tw(gs, B, gsz) + gsz + 8 > X1 - CX[6] - 6 and gsz > 6:
            gsz -= 0.5
        gw = tw(gs, B, gsz)
        T(X1 - 5, tot_t + 17, gs, gsz, B, "r")
        _rupee(c, X1 - 5 - gw - gsz, Y(tot_t + 17), gsz - 1)

        # bahar ka border
        c.setStrokeColorRGB(*LINE); c.setLineWidth(1.0); c.rect(X0, Y(FOOT), X1 - X0, FOOT - 38)
        c.showPage()
    c.save()
    return fit_a4(buf.getvalue(), landscape=False)   # A4 page par, kinaron se andar

# ---- Bill ka QR: scan karne par yahi bill khulta hai (LR wale QR jaisa) ----
_BF = ["inv_no", "inv_date", "buyer", "buyer_addr", "buyer_gstin", "buyer_state", "ship_same", "shipto", "ship_addr",
       "ship_gstin", "ship_state", "dn", "dn_date", "disp_doc", "through", "dest", "vehicle", "ref", "order", "other",
       "lading", "descr", "hsn", "qty", "amount", "tax", "sign", "rate", "runit"]

def bill_token(d, b, addr_max=None):
    vals = []
    for k in _BF:
        v = b.get(k, "")
        if k in ("ship_same", "sign"):
            v = "1" if v in (True, "1", None) or (k == "ship_same" and v == "") else "0"
        v = _clean(v)
        if addr_max and k in ("buyer_addr", "ship_addr"):
            v = v[:addr_max]
        vals.append(v)
    ls = b.get("lines") or []
    if len(ls) > 1:   # kai LR wala bill: lines bhi (description chhoti)
        vals.append("\x1e".join("\x1d".join(_clean(x.get(k, ""))[:70 if k == "descr" else 40] for k in ("lr_no", "descr", "qty", "amount", "rate", "runit")) for x in ls))
    raw = ("\x1f".join([_clean(d.get("lr_no", ""))] + vals)).encode("utf-8")
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(raw) + co.flush()
    sig = hmac.new(_qr_secret() + b"/bill", comp, hashlib.sha256).digest()[:6]
    return base64.urlsafe_b64encode(sig + comp).decode().rstrip("=")

def bill_from_token(tok):
    raw = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
    sig, comp = raw[:6], raw[6:]
    if not hmac.compare_digest(sig, hmac.new(_qr_secret() + b"/bill", comp, hashlib.sha256).digest()[:6]):
        raise ValueError("signature galat")
    p = zlib.decompressobj(-15).decompress(comp, 20000).decode("utf-8").split("\x1f")
    d = {"lr_no": p[0]}
    b = {k: (p[i + 1] if i + 1 < len(p) else "") for i, k in enumerate(_BF)}
    b["ship_same"] = b["ship_same"] != "0"; b["sign"] = b["sign"] != "0"
    if len(p) > len(_BF) + 1 and p[len(_BF) + 1]:
        b["lines"] = [dict(zip(("lr_no", "descr", "qty", "amount", "rate", "runit"), x.split("\x1d"))) for x in p[len(_BF) + 1].split("\x1e")]
    return d, b

def bill_qr_payload(d, b):
    """APP_URL ho to bill kholne ka link, warna bill ki details ka text."""
    base = str(cfg("APP_URL")).strip().rstrip("/")
    if len(b.get("lrs") or []) > 12:   # bahut LR: chhota QR, isliye link ki jagah chhota text
        base = ""
    if base:
        if not base.startswith("http"):
            base = "https://" + base
        url = base + "/?bill=" + bill_token(d, b)
        if len(url) > 420:   # QR chhota aur aasaani se scan hone layak rahe
            url = base + "/?bill=" + bill_token(d, b, addr_max=60)
        if len(url) > 560:   # bahut saari LR: link ki jagah details ka text (QR saaf scan ho)
            base = ""
        if base:
            return url
    rate, igst, taxable, tax, grand = tax_calc(b)
    rows = [("Invoice", b.get("inv_no")), ("Date", fmt_d(b.get("inv_date"))), ("Party", b.get("buyer")),
            ("GSTIN", b.get("buyer_gstin")),
            ("LR", (lambda l: ", ".join(l) if len(l) <= 5 else f"{l[0]} ... {l[-1]} ({len(l)} LR)")(b.get("lrs") or [d.get("lr_no", "")])),
            ("Truck", b.get("vehicle") if len(b.get("lrs") or []) <= 5 else ""),
            ("Amount", "Rs " + inr(grand)), ("From", cfg("COMPANY_NAME"))]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)

def _draw_qr(c, text, x, ytop, size, H):
    mat = qr_matrix(text); n = len(mat); cq = size / n
    c.setFillColorRGB(1, 1, 1); c.rect(x - 2, H - ytop - size - 2, size + 4, size + 4, stroke=0, fill=1)   # safed patti taaki scan ho
    c.setFillColorRGB(0, 0, 0)
    for r_, row_ in enumerate(mat):
        for k_, v_ in enumerate(row_):
            if v_:
                c.rect(x + k_ * cq, H - (ytop + (r_ + 1) * cq), cq + 0.1, cq + 0.1, stroke=0, fill=1)

def bill_pdf_name(d, b):
    s = re.sub(r"[^A-Za-z0-9 ._-]+", " ", f"Bill {b.get('inv_no', '')} {b.get('buyer', '')} LR {d.get('lr_no', '')}")
    return re.sub(r"\s+", "_", s.strip())[:120] + ".pdf"

def save_bill_print_cb(d, b):
    if save_bill(d, b):
        st.session_state["do_print_bill"] = True

def save_bill(d, b, auto=False):
    """Bill ko usi LR ke saath save karta hai, aur party ke details yaad rakhta hai."""
    ss = st.session_state
    if not str(b.get("inv_no", "")).strip():
        ss["bmsg"] = ("error", "Invoice No zaroori hai."); return False
    if not str(b.get("buyer", "")).strip():
        ss["bmsg"] = ("error", "Buyer (Bill to) ka naam zaroori hai."); return False
    used = bill_numbers(skip_lr=d["lr_no"])
    if _norm_no(b["inv_no"]) in used:
        ss["bmsg"] = ("error", f"Invoice No {b['inv_no']} pehle se LR {used[_norm_no(b['inv_no'])]} ke bill mein hai. Bill save nahi hua.")
        return False
    try:
        lrs = [x for x in (b.get("lrs") or [d["lr_no"]]) if x]
        prev = ((lr_get(d["lr_no"]) or {}).get("bill") or {}).get("lrs") or []
        for o in lrs[1:]:   # pakka karo ki ye LR kisi aur bill mein na ho
            od = lr_get(o) or {}
            bi = od.get("billed_in") or {}
            if od.get("bill") or (bi and _norm_no(bi.get("lr")) != _norm_no(d["lr_no"])):
                ss["bmsg"] = ("error", f"LR {o} pehle se doosre bill ({(od.get('bill') or bi).get('inv_no')}) mein hai. Bill save nahi hua.")
                return False
        nd = dict(d); nd["bill"] = b; nd["billed_in"] = None
        lr_save(nd)
        for o in lrs[1:]:
            od = lr_get(o)
            if od:
                od = dict(od); od["billed_in"] = {"inv_no": b["inv_no"], "lr": d["lr_no"]}; lr_save(od)
        for o in prev:   # bill se hatai gayi LR ka link hatao
            if o not in lrs and _norm_no(o) != _norm_no(d["lr_no"]):
                od = lr_get(o)
                if od and od.get("billed_in"):
                    od = dict(od); od["billed_in"] = None; lr_save(od)
        bill_party_save(b["buyer"], b.get("buyer_addr", ""), b.get("buyer_gstin", ""), b.get("buyer_state", ""), b.get("tax", "NONE"))
        if not b.get("ship_same", True):
            old = bill_parties().get(_pkey(b.get("shipto", "")), {})
            bill_party_save(b.get("shipto", ""), b.get("ship_addr", ""), b.get("ship_gstin", ""), b.get("ship_state", ""), old.get("tax", "NONE"))
        ss["bmsg"] = ("success", f"Bill {b['inv_no']} (LR {', '.join(lrs)}) save ho gaya.")
        return True
    except Exception as e:
        ss["bmsg"] = ("error", f"Bill save nahi hua: {e}")
        return False

def open_bill_cb(lr_no):
    bi = (lr_get(lr_no) or {}).get("billed_in") or {}
    if bi.get("lr"):
        lr_no = bi["lr"]   # ye LR kisi aur LR ke bill mein hai - wahi bill kholo
    st.session_state["bill_lr"] = lr_no
    st.session_state["b_for"] = None
    st.session_state["page"] = "🧾 Bill"

def bill_from_form_cb(d):
    """Naya LR page se: LR save karke uska bill kholo."""
    ss = st.session_state
    if not (_norm_no(d.get("lr_no")) in lr_numbers() and ss.get("edit_lr") == d.get("lr_no")):
        if not save_current(d):
            return
    open_bill_cb(d["lr_no"])

def _fill_party(prefix):
    """Party ka naam badla to uske yaad rakhe hue address/GSTIN/tax bhar do."""
    ss = st.session_state
    nm = _pkey(ss.get(f"b_{prefix}", ""))
    p = bill_parties().get(nm)
    if p:
        if p.get("name"):
            ss[f"b_{prefix}" if prefix == "buyer" else "b_shipto"] = p["name"]   # Parties list wala sahi naam
        ss[f"b_{prefix}_addr"] = p.get("addr", ""); ss[f"b_{prefix}_gstin"] = p.get("gstin", "")
        if p.get("state") in GST_STATES:
            ss[f"b_{prefix}_state"] = p["state"]
        if prefix == "buyer" and p.get("tax"):
            ss["b_tax"] = tax_mode(p["tax"])

def _lr_gst_into(prefix, gstin):
    """LR mein bhara GSTIN bill mein lagao (state bhi usi se)."""
    g = str(gstin or "").strip().upper()
    if g:
        ss = st.session_state
        ss[f"b_{prefix}_gstin"] = g
        code = state_of(g)[0]
        if code in GST_STATES:
            ss[f"b_{prefix}_state"] = code

def _bill_to_cb(d):
    ss = st.session_state
    ch = ss.get("b_bill_to")
    if ch == "Consignor":
        ss["b_buyer"] = d.get("consignor", "")
    elif ch == "Consignee":
        ss["b_buyer"] = d.get("consignee", "")
    _fill_party("buyer")
    if ch in ("Consignor", "Consignee"):
        _lr_gst_into("buyer", d.get(ch.lower() + "_gst"))

def _set_line_state(x):
    ss = st.session_state; k = str(x.get("lr_no", ""))
    ss[f"bl_d_{k}"] = str(x.get("descr", "") or ""); ss[f"bl_q_{k}"] = str(x.get("qty", "") or "")
    ss[f"bl_a_{k}"] = str(x.get("amount", "") or "")
    ss[f"bl_r_{k}"] = str(x.get("rate", "") or "")
    u = str(x.get("runit") or "").upper()
    if u not in RATE_UNITS:
        m = re.search(r"(MT|KG)\b", str(x.get("qty", "")).upper())
        u = m.group(1) if m else "FIXED"
    ss[f"bl_u_{k}"] = u

def _rate_cb(k):
    """Rate / unit / quantity badla to Amount apne aap: Quantity x Rate."""
    ss = st.session_state
    a = rate_amount(ss.get(f"bl_q_{k}"), ss.get(f"bl_r_{k}"), ss.get(f"bl_u_{k}"))
    if a is not None:
        ss[f"bl_a_{k}"] = f"{a:.2f}".rstrip("0").rstrip(".")

def _more_cb(d, byno):
    """Bill mein LR jodi/hatayi: nayi LR ki line bharo, dispatch details sab LR se."""
    ss = st.session_state
    lrs = [d["lr_no"]] + [x for x in ss.get("b_more", []) if x in byno]
    for k in lrs:
        if f"bl_d_{k}" not in ss:
            _set_line_state(lr_line(byno[k]))
    uniq = lambda vals: ", ".join(dict.fromkeys(v for v in vals if v))
    ss["b_dn"] = ss["b_disp_doc"] = ", ".join(lrs)
    ss["b_vehicle"] = uniq(t for k in lrs for t in lr_trucks(byno[k].get("truck")))
    ss["b_dest"] = uniq(byno[k].get("to", "") for k in lrs)

def _load_bill_state(d):
    ss = st.session_state
    for k_ in [k_ for k_ in list(ss.keys()) if str(k_).startswith(("bl_d_", "bl_q_", "bl_a_", "bl_r_", "bl_u_", "bl_show_"))]:
        del ss[k_]   # pichhle bill ki lines saaf
    b = dict(bill_defaults(d)); b.update(d.get("bill") or {})
    comp = state_of(cfg("GSTIN"), "23")[0] or "23"
    for k in ("inv_no", "bill_to", "buyer", "shipto", "dn", "disp_doc", "through", "dest", "vehicle",
              "ref", "order", "other", "lading", "descr", "hsn", "qty", "amount", "remarks"):
        ss["b_" + k] = str(b.get(k, "") or "")
    for k, dflt in (("inv_date", dt.date.today()), ("dn_date", None)):
        try:
            ss["b_" + k] = dt.date.fromisoformat(str(b.get(k)))
        except ValueError:
            ss["b_" + k] = dflt or dt.date.today()
    ss["b_ship_same"] = bool(b.get("ship_same", True)); ss["b_sign"] = bool(b.get("sign", True))
    if ss["b_bill_to"] not in ("Consignor", "Consignee", "Doosri party"):
        ss["b_bill_to"] = "Consignor"
    for pre in ("buyer", "ship"):
        src = "buyer" if pre == "buyer" else "ship"
        ss[f"b_{pre}_addr"] = str(b.get(f"{src}_addr", "") or "")
        ss[f"b_{pre}_gstin"] = str(b.get(f"{src}_gstin", "") or "")
        ss[f"b_{pre}_state"] = b.get(f"{src}_state") if b.get(f"{src}_state") in GST_STATES else comp
    ss["b_tax"] = tax_mode(b.get("tax"))
    ls = bill_lines(d, b)
    ss["b_more"] = [str(x.get("lr_no")) for x in ls[1:] if x.get("lr_no")]
    for x in ls:
        _set_line_state(x)
    if not d.get("bill"):   # naya bill: party master se details, GSTIN LR se
        _fill_party("buyer")
        if ss["b_bill_to"] in ("Consignor", "Consignee"):
            _lr_gst_into("buyer", d.get(ss["b_bill_to"].lower() + "_gst"))
        p = bill_parties().get(_pkey(ss["b_shipto"]))
        if p:
            ss["b_ship_addr"] = p.get("addr", ""); ss["b_ship_gstin"] = p.get("gstin", "")
            if p.get("state") in GST_STATES:
                ss["b_ship_state"] = p["state"]
        _lr_gst_into("ship", d.get("consignee_gst"))
    ss["b_for"] = d["lr_no"]

def _gst_state_cb(prefix):
    ss = st.session_state
    g = str(ss.get(f"b_{prefix}_gstin", "")).strip().upper()
    ss[f"b_{prefix}_gstin"] = g
    code = state_of(g)[0]
    if code in GST_STATES:
        ss[f"b_{prefix}_state"] = code

def bill_page():
    ss = st.session_state
    try:
        rows = lr_all()
    except Exception as e:
        st.error(f"Saved LR nahi mil paye: {e}"); return
    if not rows:
        st.info("Pehle LR save karein, phir uska bill yahan banega."); return
    nos = [r["lr_no"] for r in rows]
    want = ss.get("bill_lr")
    if want in nos:
        ss["b_pick"] = want; ss["bill_lr"] = None
    if ss.get("b_pick") not in nos:
        ss["b_pick"] = nos[0]
    byno = {r["lr_no"]: r for r in rows}
    st.selectbox("Kis LR ka bill?", nos, key="b_pick",
                 format_func=lambda n: f"{n} | {byno[n]['consignor']} → {byno[n]['consignee']} | Rs {lr_totals(byno[n])['total']:g}"
                                       + ("  ✅ Bill: " + str(byno[n]['bill'].get('inv_no')) if byno[n].get('bill') else "")
                                       + ("  🔗 Bill: " + str(byno[n]['billed_in'].get('inv_no')) if byno[n].get('billed_in') else ""))
    d = byno[ss["b_pick"]]
    bi = d.get("billed_in") or {}
    if bi.get("lr") in byno:
        st.info(f"LR {d['lr_no']} pehle se bill {bi.get('inv_no')} mein hai (LR {bi['lr']} ke saath).")
        st.button(f"🧾 Bill {bi.get('inv_no')} kholein", type="primary", on_click=open_bill_cb, args=(bi["lr"],))
        return
    if ss.get("b_for") != d["lr_no"]:
        _load_bill_state(d)
    if d.get("bill"):
        st.caption(f"Is LR ka bill {d['bill'].get('inv_no')} pehle se bana hai - badlaav karke dobara save/download kar sakte hain.")
    # kai LR ka ek bill: wahi LR jinka apna bill nahi hai aur jo kisi aur bill mein nahi judi
    def _free(r):
        if r["lr_no"] == d["lr_no"] or r.get("bill"):
            return False
        bi_ = r.get("billed_in") or {}
        return not bi_ or _norm_no(bi_.get("lr")) == _norm_no(d["lr_no"])
    free = [r["lr_no"] for r in rows if _free(r)]
    ss["b_more"] = [x for x in ss.get("b_more", []) if x in free]
    st.multiselect("➕ Is bill mein aur LR jodein (ek se zyada LR ka ek bill)", free, key="b_more", on_change=_more_cb, args=(d, byno),
                   format_func=lambda n: f"{n} | {fmt_d(byno[n]['date'])} | {byno[n]['consignor']} → {byno[n]['consignee']} | Rs {lr_totals(byno[n])['total']:g}")
    lrs = [d["lr_no"]] + list(ss.get("b_more", []))
    for k in lrs:
        if f"bl_d_{k}" not in ss:
            _set_line_state(lr_line(byno[k]))

    c1, c2 = st.columns(2)
    c1.text_input("Invoice No.", key="b_inv_no")
    c2.date_input("Bill Date", key="b_inv_date", format="DD-MM-YYYY")
    used = bill_numbers(skip_lr=d["lr_no"], rows=rows)
    if _norm_no(ss["b_inv_no"]) in used:
        st.warning(f"⚠️ Invoice No {ss['b_inv_no']} pehle se LR {used[_norm_no(ss['b_inv_no'])]} ke bill mein hai! Doosra number daalein.")

    st.markdown("**Buyer (Bill to)**")
    st.radio("Bill kiske naam?", ["Consignor", "Consignee", "Doosri party"], key="b_bill_to", horizontal=True,
             on_change=_bill_to_cb, args=(d,))
    st.text_input("Party ka naam", key="b_buyer", on_change=_fill_party, args=("buyer",))
    st.text_area("Address", key="b_buyer_addr", height=80, placeholder="Address (har line alag)")
    g1, g2 = st.columns(2)
    g1.text_input("GSTIN", key="b_buyer_gstin", on_change=_gst_state_cb, args=("buyer",))
    g2.selectbox("State", list(GST_STATES), key="b_buyer_state", format_func=lambda k: f"{GST_STATES[k]} ({k})")

    st.checkbox("Consignee (Ship to) bhi yahi party hai", key="b_ship_same")
    if not ss["b_ship_same"]:
        st.markdown("**Consignee (Ship to)**")
        st.text_input("Ship to - naam", key="b_shipto", on_change=_fill_party, args=("ship",))
        st.text_area("Ship to - address", key="b_ship_addr", height=80)
        s1, s2 = st.columns(2)
        s1.text_input("Ship to - GSTIN", key="b_ship_gstin", on_change=_gst_state_cb, args=("ship",))
        s2.selectbox("Ship to - State", list(GST_STATES), key="b_ship_state", format_func=lambda k: f"{GST_STATES[k]} ({k})")

    st.markdown(f"**Bill ki lines** ({len(lrs)} LR)")
    for i, k in enumerate(lrs):
        if f"bl_u_{k}" not in ss:
            ss[f"bl_u_{k}"] = "FIXED"
        l0, l2, l4, l5, l3 = st.columns([1.1, 1.2, 1.1, 1.1, 1.3])
        l0.text_input("LR No.", value=k, disabled=True, key=f"bl_show_{k}")
        l2.text_input("Quantity", key=f"bl_q_{k}", on_change=_rate_cb, args=(k,))
        l4.text_input("Rate Rs.", key=f"bl_r_{k}", on_change=_rate_cb, args=(k,), placeholder="jaise 850",
                      help="Rate daalte hi Amount apne aap ban jaata hai (Quantity x Rate). Amount haath se bhi badal sakte hain.")
        l5.selectbox("Rate kis par", list(RATE_UNITS), key=f"bl_u_{k}", format_func=RATE_UNITS.get, on_change=_rate_cb, args=(k,))
        l3.text_input("Amount Rs.", key=f"bl_a_{k}")
        st.text_area(f"Description (LR {k})", key=f"bl_d_{k}", height=72)
    st.text_input("HSN/SAC", key="b_hsn")
    st.text_input("Remarks (bill par chhapega, na ho to khaali)", key="b_remarks")
    st.radio("GST", list(TAX_OPTS), key="b_tax", format_func=lambda k: TAX_OPTS[k], horizontal=True,
             help="GST: bill par RCM 5% ki tax table chhapegi (total mein nahi judta). Non GST: tax ka kuch nahi chhapega.")

    with st.expander("Dispatch details (LR se apne aap bhare hain)"):
        e1, e2 = st.columns(2)
        e1.text_input("Delivery Note", key="b_dn"); e2.date_input("Delivery Note Date", key="b_dn_date", format="DD-MM-YYYY")
        e1.text_input("Dispatch Doc No.", key="b_disp_doc"); e2.text_input("Dispatched through", key="b_through")
        e1.text_input("Destination", key="b_dest"); e2.text_input("Motor Vehicle No.", key="b_vehicle")
        e1.text_input("Reference No. & Date", key="b_ref"); e2.text_input("Other References", key="b_other")
        e1.text_input("Buyer's Order No.", key="b_order"); e2.text_input("Bill of Lading/LR-RR No.", key="b_lading")
    st.checkbox("✍️ Digital signature lagayein", key="b_sign")

    b = {k: ss["b_" + k] for k in ("inv_no", "bill_to", "buyer", "buyer_addr", "buyer_gstin", "buyer_state", "ship_same",
                                    "shipto", "ship_addr", "ship_gstin", "ship_state", "dn", "disp_doc", "through", "dest",
                                    "vehicle", "ref", "order", "other", "lading", "hsn", "tax", "sign", "remarks")}
    b["lines"] = [{"lr_no": k, "descr": re.sub(r"\s*\n\s*", " ", str(ss.get(f"bl_d_{k}", ""))).strip(), "qty": str(ss.get(f"bl_q_{k}", "")).strip(),
                   "rate": str(ss.get(f"bl_r_{k}", "")).strip(), "runit": ss.get(f"bl_u_{k}", "FIXED"),
                   "amount": str(ss.get(f"bl_a_{k}", "")).strip()} for k in lrs]
    b["rate"], b["runit"] = b["lines"][0]["rate"], b["lines"][0]["runit"]
    b["lrs"] = lrs
    b["descr"] = b["lines"][0]["descr"]
    b["qty"] = b["lines"][0]["qty"] if len(lrs) == 1 else qty_total(b["lines"])
    tot_ = round(sum(num(x["amount"]) for x in b["lines"]), 2)
    b["amount"] = f"{tot_:g}" if tot_ else ""
    b["inv_no"] = str(b["inv_no"]).strip()
    b["inv_date"] = str(ss["b_inv_date"]); b["dn_date"] = str(ss["b_dn_date"])
    rate, igst, taxable, tax, grand = tax_calc(b)
    msg = f"**Taxable: Rs {inr(taxable)}**"
    if b["tax"] != "NONE":
        msg += f"  |  {'IGST' if igst else 'CGST+SGST'} {rate:g}%: Rs {inr(tax)}" + ("  (RCM - total mein nahi juda)" if b["tax"].startswith("RCM") else "")
    st.write(msg + f"  |  **Bill Total: Rs {inr(grand)}**")

    pdf = make_bill_pdf(d, b)
    k1, k2 = st.columns(2)
    k1.button("💾 Save + 🧾 Bill PDF", use_container_width=True, type="primary", key='dfr2337', on_click=_defer_cb, args=('dfr2337',))
    _run_defer('dfr2337', save_bill, (d, b, True), dl=(pdf, bill_pdf_name(d, b)))
    k2.button("💾 Save + 🖨️ Print", use_container_width=True, key='dfr2339', on_click=_defer_cb, args=('dfr2339',))
    _run_defer('dfr2339', save_bill_print_cb, (d, b))
    if ss.pop("do_print_bill", False):
        st.caption("Bill save ho gaya. Print window na khule (mobile par) to ye button dabayein:")
        print_button(pdf, "🖨️ Bill Print karein", "pbill", auto=True)
    if "bmsg" in ss:
        kind, txt = ss.pop("bmsg")
        getattr(st, kind)(txt)
    with st.expander("👁️ Bill ka preview"):
        try:
            st.image(pdf_to_png(pdf), use_container_width=True)
        except Exception as e:
            st.caption(f"Preview nahi bana: {e}")



# ---------- PARTIES: naam, GSTIN, address ek baar - LR aur Bill dono mein apne aap ----------
def _pt_load_cb():
    ss = st.session_state
    k = ss.get("pt_pick")
    p = bill_parties().get(k) if k and k != "__new__" else None
    ss["pt_name"] = (p or {}).get("name", ""); ss["pt_gstin"] = (p or {}).get("gstin", "")
    ss["pt_addr"] = (p or {}).get("addr", ""); ss["pt_tax"] = tax_mode((p or {}).get("tax")); ss["pt_mob"] = (p or {}).get("mob", "")

def _pt_save_cb():
    ss = st.session_state
    nm = str(ss.get("pt_name", "")).strip()
    g = re.sub(r"\s+", "", str(ss.get("pt_gstin", ""))).upper()
    if not nm:
        ss["ptmsg"] = ("error", "Party ka naam zaroori hai."); return
    if g and not GSTIN_RE.match(g):
        ss["ptmsg"] = ("error", f"GSTIN {g} sahi nahi lag raha (15 akshar, jaise 23AAACJ7097D1ZQ)."); return
    old = ss.get("pt_pick")
    try:
        if old and old not in ("__new__", _pkey(nm)):   # naam badla
            bill_party_delete(old)
        code = state_of(g)[0]
        prev = bill_parties().get(_pkey(nm), {})
        bill_party_save(nm, str(ss.get("pt_addr", "")).strip(), g, code if code in GST_STATES else prev.get("state", ""), ss.get("pt_tax", "NONE"), ss.get("pt_mob", ""))
        ss["ptmsg"] = ("success", f"Party '{nm}' save ho gayi. Ab LR aur Bill mein iska GSTIN/address apne aap aayega.")
        ss["pt_pick"] = _pkey(nm)
    except Exception as e:
        ss["ptmsg"] = ("error", f"Save nahi hua: {e}")

def _pt_del_cb():
    ss = st.session_state
    k = ss.get("pt_pick")
    if k and k != "__new__":
        try:
            bill_party_delete(k); ss["ptmsg"] = ("success", "Party hata di.")
            ss["pt_pick"] = "__new__"; _pt_load_cb()
        except Exception as e:
            ss["ptmsg"] = ("error", f"Nahi hati: {e}")

def parties_page():
    import pandas as pd
    ss = st.session_state
    st.subheader("🏢 Parties (Consignor / Consignee / Bill wali party)")
    st.caption("Party ka naam, GSTIN aur address yahan ek baar daalein. LR form mein naam chunte hi GSTIN, mobile, address, aur Bill mein address + GSTIN apne aap aa jaayega. "
               "LR ya Bill save karne par bhi party yahan apne aap jud jaati hai.")
    try:
        parties = bill_parties()
    except Exception as e:
        st.error(f"Parties nahi mil payi: {e}"); return
    keys = sorted(parties, key=lambda k: parties[k].get("name", k))
    q = st.text_input("🔍 Party dhoondhein", key="pt_q").strip().lower()
    shown = [k for k in keys if not q or q in (parties[k].get("name", "") + " " + parties[k].get("gstin", "")).lower()]
    if shown:
        st.dataframe(pd.DataFrame([{"Party": parties[k].get("name", k), "GSTIN": parties[k].get("gstin", ""),
                                    "Mobile": parties[k].get("mob", ""), "State": GST_STATES.get(parties[k].get("state", ""), ""),
                                    "Address": str(parties[k].get("addr", "")).replace("\n", ", "),
                                    "Bill GST": TAX_OPTS.get(tax_mode(parties[k].get("tax")), "")} for k in shown]),
                     hide_index=True, use_container_width=True)
    st.write(f"**{len(keys)} party**")
    opts = ["__new__"] + keys
    if ss.get("pt_pick") not in opts:
        ss["pt_pick"] = "__new__"; _pt_load_cb()
    for k_ in ("pt_name", "pt_gstin", "pt_addr", "pt_mob"):
        ss.setdefault(k_, "")
    ss.setdefault("pt_tax", "NONE")
    st.selectbox("Nayi party jodein ya purani badlein", opts, key="pt_pick", on_change=_pt_load_cb,
                 format_func=lambda k: "➕ Nayi party" if k == "__new__" else f"✏️ {parties[k].get('name', k)}")
    with st.form("pt_form"):
        a, b = st.columns(2)
        a.text_input("Party ka naam", key="pt_name")
        b.text_input("GSTIN", key="pt_gstin", placeholder="na ho to khaali")
        st.text_input("Mobile", key="pt_mob")
        st.text_area("Address (LR aur bill par chhapega)", key="pt_addr", height=80)
        st.radio("Bill mein GST", list(TAX_OPTS), key="pt_tax", format_func=lambda k: TAX_OPTS[k], horizontal=True)
        st.form_submit_button("💾 Party save karein", type="primary", use_container_width=True, on_click=_pt_save_cb)
    if ss.get("pt_pick") not in (None, "__new__"):
        st.button("🗑️ Ye party hatayein", on_click=_pt_del_cb)
    if "ptmsg" in ss:
        kind, txt = ss.pop("ptmsg"); getattr(st, kind)(txt)

# ---------- LR REGISTER (form se entry + software ki LR -> professional Excel) ----------
REG_KEY = "__LR_REGISTER__"

def reg_manual():
    try:
        return json.loads(kv_get(REG_KEY) or "[]")
    except Exception:
        return []

def reg_manual_save(rows):
    kv_set(REG_KEY, json.dumps(rows, ensure_ascii=False))

def reg_rows(include_saved=True):
    """Register ki saari lines: haath se jodi hui + software mein bani LR (ek LR do baar nahi)."""
    out, seen = [], set()
    if include_saved:
        try:
            for x in lr_all():
                out.append({"date": str(x.get("date", "")), "lr_no": x["lr_no"], "consignor": x.get("consignor", ""),
                            "consignee": x.get("consignee", ""), "frm": x.get("frm", ""), "to": x.get("to", ""),
                            "truck": x.get("truck", ""), "src": "Software"})
                seen.add(_norm_no(x["lr_no"]))
        except Exception:
            pass
    for i, m in enumerate(reg_manual()):
        if _norm_no(m.get("lr_no")) in seen:
            continue
        out.append(dict(m, src="Form", idx=i)); seen.add(_norm_no(m.get("lr_no")))
    def k(r):
        try:
            return (dt.date.fromisoformat(r["date"]), r["lr_no"])
        except ValueError:
            return (dt.date.max, r["lr_no"])
    return sorted(out, key=k)

def _xl_wrap_row(ws, r, cols_widths, base=18):
    """Lambe naam (jaise ek se zyada Consignor) agli line mein aa jaayein: wrap + row ki oonchai badhao."""
    import textwrap
    from openpyxl.styles import Alignment
    lines = 1
    for col, w in cols_widths:
        c = ws.cell(r, col)
        txt = str(c.value or "")
        if not txt:
            continue
        c.alignment = Alignment(horizontal=c.alignment.horizontal, vertical="center", wrap_text=True, indent=c.alignment.indent)
        cpl = max(4, int(w * 1.05) - 2)   # Arial 10 mein lagbhag itne akshar ek line mein
        n = sum(max(1, len(textwrap.wrap(part, cpl))) for part in txt.split("\n"))
        lines = max(lines, n)
    ws.row_dimensions[r].height = max(base, 13.5 * lines + 4)

def reg_xlsx(rows, period=""):
    """LR Register ki professional Excel (company naam, address, GSTIN ke saath)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    ORANGE, BLUE, BAND = "1F6F8B", "0B3C5D", "F7F9FC"
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    wb = Workbook(); ws = wb.active; ws.title = "LR Register"
    HEADS = ["SN", "Date", "LR Number", "Name of Consignor", "Name of Consignee", "From", "To", "Truck Number"]
    KEYS_ = [None, "date", "lr_no", "consignor", "consignee", "frm", "to", "truck"]
    COLS = "ABCDEFGH"; LC = COLS[len(HEADS) - 1]; CENTER = (1, 2, 3, 8)
    for col, w in zip(COLS, (6, 12, 12, 32, 32, 16, 16, 15)):
        ws.column_dimensions[col].width = w
    def band(row, text, size, color, bold=True, fill=None, h=None):
        ws.merge_cells(f"A{row}:{LC}{row}"); c = ws[f"A{row}"]; c.value = text
        c.font = F(size=size, bold=bold, color=color); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if fill:
            for col in COLS:
                ws[f"{col}{row}"].fill = PatternFill("solid", fgColor=fill)
        if h:
            ws.row_dimensions[row].height = h
    band(1, cfg("COMPANY_NAME", "Transport Company").upper(), 18, ORANGE, h=30)
    band(2, cfg("COMPANY_ADDRESS").replace("\n", ", "), 10, "333333", bold=False, h=16)
    info = [x for x in (f"GSTIN: {cfg('GSTIN')}" if cfg("GSTIN") else "", f"Mob: {cfg('MOBILES')}" if cfg("MOBILES") else "", cfg("EMAIL")) if x]
    band(3, "     |     ".join(info), 9.5, "333333", bold=False, h=16)
    band(4, "LR REGISTER" + (f"   ({period})" if period else ""), 13, "FFFFFF", fill=BLUE, h=24)
    ws.row_dimensions[5].height = 6
    HDR, FIRST = 6, 7
    for i, h in enumerate(HEADS):
        c = ws.cell(HDR, i + 1, h)
        c.font = F(size=10.5, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=ORANGE)
        c.alignment = Alignment(horizontal="center", vertical="center"); c.border = box
    ws.row_dimensions[HDR].height = 22
    extra = 50   # aage haath se likhne ke liye khaali lines
    LAST = FIRST + len(rows) + extra - 1
    for n in range(len(rows) + extra):
        r = FIRST + n
        if n < len(rows):
            x = rows[n]
            ws.cell(r, 1, n + 1)
            try:
                ws.cell(r, 2, dt.date.fromisoformat(str(x.get("date"))))
            except ValueError:
                ws.cell(r, 2, str(x.get("date") or ""))
            for col in range(3, len(HEADS) + 1):
                ws.cell(r, col, str(x.get(KEYS_[col - 1]) or ""))
        else:
            ws.cell(r, 1, f'=IF(C{r}="","",MAX($A${FIRST}:A{r - 1})+1)')
        for col in range(1, len(HEADS) + 1):
            c = ws.cell(r, col); c.border = box; c.font = F(size=10)
            c.alignment = Alignment(horizontal="center" if col in CENTER else "left", vertical="center", indent=0 if col in CENTER else 1)
            if n % 2:
                c.fill = PatternFill("solid", fgColor=BAND)
            if col >= 3:
                c.number_format = "@"
        ws.cell(r, 2).number_format = "dd-mm-yyyy"
        ws.row_dimensions[r].height = 18
        if n < len(rows):
            _xl_wrap_row(ws, r, [(4, 32), (5, 32), (6, 16), (7, 16), (8, 15)])
    dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=True, showErrorMessage=True,
                        errorTitle="Date galat hai", error="Date dd-mm-yyyy mein likhein, jaise 10-12-2026")
    ws.add_data_validation(dv); dv.add(f"B{FIRST}:B{LAST}")
    ws.freeze_panes = f"A{FIRST}"; ws.auto_filter.ref = f"A{HDR}:{LC}{LAST}"
    ws.print_title_rows = f"{HDR}:{HDR}"; ws.print_area = f"A1:{LC}{LAST}"
    ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4; ws.page_margins.top = 0.5; ws.page_margins.bottom = 0.6
    ws.oddFooter.center.text = "Page &P of &N"; ws.oddFooter.right.text = cfg("COMPANY_NAME"); ws.oddFooter.right.size = 8
    ws.sheet_view.showGridLines = False
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def _reg_add_cb():
    ss = st.session_state
    no = str(ss.get("rg_lr", "")).strip()
    if not no:
        ss["rgmsg"] = ("error", "LR Number zaroori hai."); return
    if not (str(ss.get("rg_cnor", "")).strip() or str(ss.get("rg_cnee", "")).strip()):
        ss["rgmsg"] = ("error", "Consignor ya Consignee ka naam daalein."); return
    if any(_norm_no(r["lr_no"]) == _norm_no(no) for r in reg_rows(True)):
        ss["rgmsg"] = ("error", f"LR {no} pehle se register mein hai. Dobara nahi joda."); return
    rows = reg_manual()
    rows.append({"date": str(ss["rg_date"]), "lr_no": no, "consignor": str(ss.get("rg_cnor", "")).strip(),
                 "consignee": str(ss.get("rg_cnee", "")).strip(), "frm": str(ss.get("rg_frm", "")).strip(),
                 "to": str(ss.get("rg_place_to", "")).strip(), "truck": str(ss.get("rg_truck", "")).strip().upper()})
    try:
        reg_manual_save(rows)
        ss["rgmsg"] = ("success", f"LR {no} register mein jud gayi.")
        for k in ("rg_lr", "rg_cnor", "rg_cnee", "rg_frm", "rg_place_to", "rg_truck"):
            ss[k] = ""
    except Exception as e:
        ss["rgmsg"] = ("error", f"Save nahi hua: {e}")

def _reg_del_cb(idx):
    rows = reg_manual()
    if 0 <= idx < len(rows):
        gone = rows.pop(idx)
        reg_manual_save(rows)
        st.session_state["rgmsg"] = ("success", f"LR {gone.get('lr_no')} register se hata di.")

def register_page():
    ss = st.session_state
    st.subheader("📒 LR Register")
    st.caption("Software mein bani LR apne aap register mein aati hain. Bahar (haath se) bani LR neeche form se jodein.")
    ss.setdefault("rg_date", dt.date.today())
    with st.form("rg_form"):
        a, b = st.columns(2)
        a.date_input("Date", key="rg_date", format="DD-MM-YYYY")
        b.text_input("LR Number", key="rg_lr")
        a.text_input("Name of Consignor", key="rg_cnor")
        b.text_input("Name of Consignee", key="rg_cnee")
        a.text_input("From", key="rg_frm")
        b.text_input("To", key="rg_place_to")
        a.text_input("Truck Number", key="rg_truck")
        st.form_submit_button("➕ Register mein jodein", type="primary", use_container_width=True, on_click=_reg_add_cb)
    if "rgmsg" in ss:
        kind, txt = ss.pop("rgmsg"); getattr(st, kind)(txt)

    rows_all = reg_rows(st.checkbox("Software mein bani LR bhi register mein dikhayein", value=True, key="rg_inc"))
    dates = []
    for r in rows_all:
        try:
            dates.append(dt.date.fromisoformat(r["date"]))
        except ValueError:
            pass
    f1, f2 = st.columns(2)
    d_from = f1.date_input("Kab se", value=min(dates) if dates else dt.date.today(), format="DD-MM-YYYY", key="rg_from")
    d_to = f2.date_input("Kab tak", value=max(dates + [dt.date.today()]), format="DD-MM-YYYY", key="rg_to")
    def inrange(r):
        try:
            return d_from <= dt.date.fromisoformat(r["date"]) <= d_to
        except ValueError:
            return True
    rows = [r for r in rows_all if inrange(r)]
    st.write(f"**{len(rows)} LR**  ({d_from.strftime('%d-%m-%Y')} se {d_to.strftime('%d-%m-%Y')})")
    if rows:
        import pandas as pd
        st.dataframe(pd.DataFrame([{"SN": i + 1, "Date": fmt_d(r["date"]), "LR Number": r["lr_no"], "Name of Consignor": r["consignor"],
                                    "Name of Consignee": r["consignee"], "From": r.get("frm", ""), "To": r.get("to", ""),
                                    "Truck Number": r["truck"], "Kahan se": r["src"]}
                                   for i, r in enumerate(rows)]), hide_index=True, use_container_width=True)
    period = f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}" if rows else ""
    st.download_button("📥 Excel Register download karein", reg_xlsx(rows, period),
                       file_name=f"LR_Register_{d_from.strftime('%d-%m-%Y')}_to_{d_to.strftime('%d-%m-%Y')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       type="primary", use_container_width=True)
    manual = [r for r in rows if r["src"] == "Form"]
    if manual:
        with st.expander("🗑️ Form se jodi galat entry hatayein"):
            pick = st.selectbox("Kaunsi entry?", manual, format_func=lambda r: f"{r['lr_no']} | {fmt_d(r['date'])} | {r['consignor']} → {r['consignee']}", key="rg_del")
            st.button("Hatayein", on_click=_reg_del_cb, args=(pick["idx"],))

def _bill_table(df):
    """Saved Bills list: line par click karke bill chunein."""
    st.caption("👇 List mein kisi bhi bill ki line par click karein, neeche uske Edit / PDF / Print button aa jayenge.")
    try:
        ev = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun",
                          selection_mode="single-row", key="sb_table")
        return list(ev.selection.rows) if ev is not None else []
    except TypeError:
        st.dataframe(df, hide_index=True, use_container_width=True)
        return []


def _bill_pick_ui(shown, sel):
    """List click ya Bill number se ek bill chunein; kuch na chuna ho to None."""
    j1, _j2 = st.columns([3, 1])
    jn = j1.text_input("Ya Bill number likhein", key="sb_jump", placeholder="Bill number").strip().upper()
    if jn:
        hit = [i for i, r in enumerate(shown) if str((r.get("bill") or {}).get("inv_no", "")).strip().upper() == jn]
        if not hit:
            j1.caption("Ye Bill number list mein nahi mila.")
            return None
        pick = hit[0]
    elif sel and sel[0] < len(shown):
        pick = sel[0]
    else:
        st.info("Upar list mein bill par click karein (ya Bill number likhein).")
        return None
    r_ = shown[pick]; b_ = r_.get("bill") or {}
    st.markdown(f"**Chuna gaya Bill: {b_.get('inv_no', '')}** | {b_.get('buyer', '')} | LR {r_.get('lr_no', '')}")
    return pick


def saved_bills_page():
    ss = st.session_state
    st.subheader("🗂️ Saved Bills")
    try:
        rows = [r for r in lr_all() if (r.get("bill") or {}).get("inv_no")]
    except Exception as e:
        st.error(f"Bills nahi mil paye: {e}"); return
    if not rows:
        st.info("Abhi koi bill save nahi hua. LR ka bill '🧾 Bill' section se banayein."); return
    def bdate(r):
        try:
            return dt.date.fromisoformat(str(r["bill"].get("inv_date")))
        except ValueError:
            return None
    q = st.text_input("🔍 Dhoondhein (Invoice No / Party / GSTIN / LR No / Truck)", key="sb_q").strip().lower()
    ds = [x for x in (bdate(r) for r in rows) if x]
    f1, f2 = st.columns(2)
    d_from = f1.date_input("Kab se", value=min(ds) if ds else dt.date.today(), format="DD-MM-YYYY", key="sb_from")
    d_to = f2.date_input("Kab tak", value=max(ds + [dt.date.today()]), format="DD-MM-YYYY", key="sb_to")
    def keep(r):
        b = r["bill"]; dd = bdate(r)
        if dd and not (d_from <= dd <= d_to):
            return False
        hay = " ".join(str(x) for x in (b.get("inv_no"), b.get("buyer"), b.get("buyer_gstin"), r["lr_no"], " ".join(b.get("lrs") or []), b.get("vehicle"), r.get("truck"))).lower()
        return q in hay if q else True
    shown = sorted([r for r in rows if keep(r)], key=lambda r: (bdate(r) or dt.date.min, str(r["bill"].get("inv_no"))), reverse=True)
    tot_t = tot_g = 0.0
    table = []
    for r in shown:
        b = r["bill"]; rate, igst, taxable, tax, grand = tax_calc(b)
        tot_t += taxable; tot_g += grand
        table.append({"Invoice No": b.get("inv_no"), "Date": fmt_d(b.get("inv_date")), "LR No": ", ".join(b.get("lrs") or [r["lr_no"]]),
                      "Party (Bill to)": b.get("buyer"), "GSTIN": b.get("buyer_gstin", ""),
                      "GST": TAX_OPTS.get(tax_mode(b.get("tax")), ""), "Amount": inr(taxable),
                      "Tax (RCM)": inr(tax) if tax else "", "Bill Total": inr(grand)})
    st.write(f"**{len(shown)} bill**  |  Amount: Rs {inr(tot_t)}  |  Bill Total: Rs {inr(tot_g)}")
    if not shown:
        st.info("In filters mein koi bill nahi mila."); return
    import pandas as pd
    _sel = _bill_table(pd.DataFrame(table))
    idx = _bill_pick_ui(shown, _sel)
    if idx is None:
        return
    r = shown[idx]; b = r["bill"]
    try:
        pdf = make_bill_pdf(r, b)
    except Exception as e:
        st.error(f"Bill PDF nahi bani: {e}"); return
    c1, c2 = st.columns(2)
    c1.button("✏️ Bill kholein / badlein", type="primary", use_container_width=True, on_click=open_bill_cb, args=(r["lr_no"],))
    c2.download_button("📄 Bill PDF download", pdf, file_name=bill_pdf_name(r, b), mime="application/pdf", use_container_width=True)
    p1, p2 = st.columns(2)
    with p1:
        print_button(pdf, f"🖨️ Bill {b.get('inv_no', '')} Print", "sbp")
    with p2:
        try:
            print_button(make_pdf(r), f"🖨️ LR {r['lr_no']} Print", "sbl")
        except Exception:
            pass
    with st.expander("👁️ Bill ka preview"):
        try:
            st.image(pdf_to_png(pdf), use_container_width=True)
        except Exception as e:
            st.caption(f"Preview nahi bana: {e}")

# ---------- REPORTS: din-wise / mahine-wise LR report (screen + Excel) ----------
def _lr_date(r):
    try:
        return dt.date.fromisoformat(str(r.get("date")))
    except ValueError:
        return None

def report_data(d_from, d_to):
    rows = []
    for r in lr_all():
        dd = _lr_date(r)
        if dd and d_from <= dd <= d_to:
            rows.append(r)
    return sorted(rows, key=lambda r: (_lr_date(r), str(r["lr_no"])))

def _months(d_from, d_to):
    out, y, m = [], d_from.year, d_from.month
    while (y, m) <= (d_to.year, d_to.month):
        out.append(dt.date(y, m, 1)); m += 1
        if m == 13:
            y, m = y + 1, 1
    return out

def report_xlsx(rows, d_from, d_to):
    """3 sheet: Day-wise, Month-wise (dono formulas se LR Details par), aur LR Details."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    ORANGE, BLUE, BAND, TOT = "1F6F8B", "0B3C5D", "F7F9FC", "FFF3E0"
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    MONEY = '#,##0.00;-#,##0.00;"-"'; CNT = '0;-0;"-"'
    period = f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}"
    wb = Workbook()

    def header(ws, title, ncol, widths):
        cols = [chr(65 + i) for i in range(ncol)]; lc = cols[-1]
        for col, w in zip(cols, widths):
            ws.column_dimensions[col].width = w
        def band(row, text, size, color, bold=True, fill=None, h=None):
            ws.merge_cells(f"A{row}:{lc}{row}"); c = ws[f"A{row}"]; c.value = text
            c.font = F(size=size, bold=bold, color=color); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if fill:
                for col in cols:
                    ws[f"{col}{row}"].fill = PatternFill("solid", fgColor=fill)
            if h:
                ws.row_dimensions[row].height = h
        band(1, cfg("COMPANY_NAME", "Transport Company").upper(), 16, ORANGE, h=26)
        band(2, cfg("COMPANY_ADDRESS").replace("\n", ", "), 9.5, "333333", bold=False, h=15)
        info = [x for x in (f"GSTIN: {cfg('GSTIN')}" if cfg("GSTIN") else "", f"Mob: {cfg('MOBILES')}" if cfg("MOBILES") else "") if x]
        band(3, "     |     ".join(info), 9, "333333", bold=False, h=15)
        band(4, f"{title}   ({period})", 12.5, "FFFFFF", fill=BLUE, h=22)
        ws.row_dimensions[5].height = 6
        ws.sheet_view.showGridLines = False
        ws.page_setup.paperSize = ws.PAPERSIZE_A4; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True; ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.oddFooter.center.text = "Page &P of &N"; ws.oddFooter.right.text = cfg("COMPANY_NAME"); ws.oddFooter.right.size = 8
        return cols

    def head_row(ws, heads, r=6):
        for i, h in enumerate(heads):
            c = ws.cell(r, i + 1, h); c.font = F(size=10, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=ORANGE); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = box
        ws.row_dimensions[r].height = 30

    def style_row(ws, r, n, ncol, center=(), fmt=None, total=False):
        for col in range(1, ncol + 1):
            c = ws.cell(r, col); c.border = box; c.font = F(size=10, bold=total)
            c.alignment = Alignment(horizontal="center" if col in center else ("right" if fmt and col in fmt else "left"), vertical="center", indent=0 if (col in center or (fmt and col in fmt)) else 1)
            if total:
                c.fill = PatternFill("solid", fgColor=TOT)
            elif n % 2:
                c.fill = PatternFill("solid", fgColor=BAND)
            if fmt and col in fmt:
                c.number_format = fmt[col]

    # ---- LR Details (pehle bana lete hain, baaki sheet isse formulas lete hain) ----
    det = wb.active; det.title = "LR Details"
    wd = header(det, "LR DETAILS", 13, (6, 11, 11, 26, 26, 13, 13, 13, 11, 10, 13, 13, 13))
    head_row(det, ["SN", "Date", "LR Number", "Consignor", "Consignee", "From", "To", "Truck No.", "Weight", "Freight Type",
                   "Freight (Rs)", "Advance (Rs)", "Balance (Rs)"])
    FIRST = 7
    for n, r in enumerate(rows):
        i = FIRST + n
        vals = [n + 1, _lr_date(r), str(r["lr_no"]), r.get("consignor", ""), r.get("consignee", ""), r.get("frm", ""), r.get("to", ""),
                r.get("truck", ""), wtxt(r), r.get("ftype", ""), lr_totals(r)["total"], num(r.get("advance"))]
        for col, v in enumerate(vals, 1):
            det.cell(i, col, v)
        det.cell(i, 13, f"=K{i}-L{i}")
        style_row(det, i, n, 13, center=(1, 2, 3, 8, 10), fmt={11: MONEY, 12: MONEY, 13: MONEY})
        det.cell(i, 2).number_format = "dd-mm-yyyy"
        _xl_wrap_row(det, i, [(4, 26), (5, 26), (6, 13), (7, 13), (8, 13), (9, 11)])
    last = FIRST + max(len(rows), 1) - 1
    tr = last + 1
    det.cell(tr, 1, "Total"); det.merge_cells(f"A{tr}:J{tr}")
    for col, L in ((11, "K"), (12, "L"), (13, "M")):
        det.cell(tr, col, f"=SUM({L}{FIRST}:{L}{last})")
    style_row(det, tr, 0, 13, center=(1,), fmt={11: MONEY, 12: MONEY, 13: MONEY}, total=True)
    det.freeze_panes = f"A{FIRST}"; det.auto_filter.ref = f"A6:M{last}"; det.print_title_rows = "6:6"
    det.page_setup.orientation = "landscape"
    RNG = lambda col: f"'LR Details'!${col}${FIRST}:${col}${last}"

    # ---- Day-wise ----
    dw = wb.create_sheet("Day-wise", 0)
    header(dw, "DAY-WISE LR REPORT", 7, (6, 13, 12, 10, 16, 16, 16))
    head_row(dw, ["SN", "Date", "Day", "No. of LR", "Freight (Rs)", "Advance (Rs)", "Balance (Rs)"])
    days = [d_from + dt.timedelta(days=k) for k in range((d_to - d_from).days + 1)]
    for n, day in enumerate(days):
        i = FIRST + n
        dw.cell(i, 1, n + 1); dw.cell(i, 2, day); dw.cell(i, 3, day.strftime("%A"))
        dw.cell(i, 4, f"=COUNTIFS({RNG('B')},B{i})")
        dw.cell(i, 5, f"=SUMIFS({RNG('K')},{RNG('B')},B{i})")
        dw.cell(i, 6, f"=SUMIFS({RNG('L')},{RNG('B')},B{i})")
        dw.cell(i, 7, f"=E{i}-F{i}")
        style_row(dw, i, n, 7, center=(1, 2, 3, 4), fmt={4: CNT, 5: MONEY, 6: MONEY, 7: MONEY})
        dw.cell(i, 2).number_format = "dd-mm-yyyy"
    dl = FIRST + len(days) - 1; t = dl + 1
    dw.cell(t, 1, "Total"); dw.merge_cells(f"A{t}:C{t}")
    for col, L in ((4, "D"), (5, "E"), (6, "F"), (7, "G")):
        dw.cell(t, col, f"=SUM({L}{FIRST}:{L}{dl})")
    style_row(dw, t, 0, 7, center=(1, 4), fmt={4: CNT, 5: MONEY, 6: MONEY, 7: MONEY}, total=True)
    dw.freeze_panes = f"A{FIRST}"; dw.print_title_rows = "6:6"; dw.page_setup.orientation = "portrait"

    # ---- Month-wise ----
    mw = wb.create_sheet("Month-wise", 1)
    header(mw, "MONTH-WISE LR REPORT", 6, (6, 16, 10, 17, 17, 17))
    head_row(mw, ["SN", "Month", "No. of LR", "Freight (Rs)", "Advance (Rs)", "Balance (Rs)"])
    months = _months(d_from, d_to)
    for n, m1 in enumerate(months):
        i = FIRST + n
        nxt = dt.date(m1.year + (m1.month == 12), m1.month % 12 + 1, 1)
        lo, hi = max(m1, d_from), min(nxt - dt.timedelta(days=1), d_to)
        mw.cell(i, 1, n + 1); mw.cell(i, 2, m1.strftime("%B %Y"))
        cond = f'{RNG("B")},">="&DATE({lo.year},{lo.month},{lo.day}),{RNG("B")},"<="&DATE({hi.year},{hi.month},{hi.day})'
        mw.cell(i, 3, f"=COUNTIFS({cond})")
        mw.cell(i, 4, f"=SUMIFS({RNG('K')},{cond})")
        mw.cell(i, 5, f"=SUMIFS({RNG('L')},{cond})")
        mw.cell(i, 6, f"=D{i}-E{i}")
        style_row(mw, i, n, 6, center=(1, 2, 3), fmt={3: CNT, 4: MONEY, 5: MONEY, 6: MONEY})
    ml = FIRST + len(months) - 1; t = ml + 1
    mw.cell(t, 1, "Total"); mw.merge_cells(f"A{t}:B{t}")
    for col, L in ((3, "C"), (4, "D"), (5, "E"), (6, "F")):
        mw.cell(t, col, f"=SUM({L}{FIRST}:{L}{ml})")
    style_row(mw, t, 0, 6, center=(1, 3), fmt={3: CNT, 4: MONEY, 5: MONEY, 6: MONEY}, total=True)
    mw.freeze_panes = f"A{FIRST}"; mw.page_setup.orientation = "portrait"
    wb.active = 0
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def reports_page():
    import pandas as pd
    st.subheader("📊 LR Reports")
    today = dt.date.today()
    fy0 = today.year if today.month >= 4 else today.year - 1
    mode = st.radio("Kis samay ki report?", ["Is mahina", "Mahina chunein", "Financial year", "Apni dates"], horizontal=True, key="rp_mode")
    if mode == "Is mahina":
        d_from, d_to = today.replace(day=1), today
    elif mode == "Mahina chunein":
        opts = []
        y, m = today.year, today.month
        for _ in range(24):
            opts.append(dt.date(y, m, 1)); m -= 1
            if m == 0:
                y, m = y - 1, 12
        m1 = st.selectbox("Mahina", opts, format_func=lambda x: x.strftime("%B %Y"), key="rp_month")
        nxt = dt.date(m1.year + (m1.month == 12), m1.month % 12 + 1, 1)
        d_from, d_to = m1, min(nxt - dt.timedelta(days=1), today) if m1 <= today else nxt - dt.timedelta(days=1)
    elif mode == "Financial year":
        fy = st.selectbox("Financial year", [fy0 - k for k in range(5)], format_func=lambda y: f"{y}-{str(y + 1)[2:]} (Apr {y} - Mar {y + 1})", key="rp_fy")
        d_from, d_to = dt.date(fy, 4, 1), min(dt.date(fy + 1, 3, 31), today)
    else:
        c1, c2 = st.columns(2)
        d_from = c1.date_input("Kab se", value=today.replace(day=1), format="DD-MM-YYYY", key="rp_from")
        d_to = c2.date_input("Kab tak", value=today, format="DD-MM-YYYY", key="rp_to")
        if d_to < d_from:
            st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return
    try:
        rows = report_data(d_from, d_to)
    except Exception as e:
        st.error(f"LR nahi mil paye: {e}"); return
    fr = sum(lr_totals(r)["total"] for r in rows); adv = sum(num(r.get("advance")) for r in rows)
    st.caption(f"{d_from.strftime('%d-%m-%Y')} se {d_to.strftime('%d-%m-%Y')}")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Kul LR", len(rows)); k2.metric("Freight", f"₹ {inr(fr)}"); k3.metric("Advance", f"₹ {inr(adv)}"); k4.metric("Balance", f"₹ {inr(fr - adv)}")
    if not rows:
        st.info("Is samay mein koi LR nahi bani.")
    t1, t2, t3 = st.tabs(["📅 Day-wise", "🗓️ Month-wise", "📄 LR list"])
    with t1:
        by = {}
        for r in rows:
            g = by.setdefault(_lr_date(r), [0, 0.0, 0.0]); g[0] += 1; g[1] += lr_totals(r)["total"]; g[2] += num(r.get("advance"))
        st.dataframe(pd.DataFrame([{"Date": dd.strftime("%d-%m-%Y"), "Day": dd.strftime("%A"), "No. of LR": v[0],
                                    "Freight": inr(v[1]), "Advance": inr(v[2]), "Balance": inr(v[1] - v[2])}
                                   for dd, v in sorted(by.items())]), hide_index=True, use_container_width=True)
        st.caption("Screen par sirf LR wale din. Excel mein poore samay ka har din aata hai.")
    with t2:
        bm = {}
        for r in rows:
            k = _lr_date(r).replace(day=1); g = bm.setdefault(k, [0, 0.0, 0.0]); g[0] += 1; g[1] += lr_totals(r)["total"]; g[2] += num(r.get("advance"))
        st.dataframe(pd.DataFrame([{"Month": k.strftime("%B %Y"), "No. of LR": v[0], "Freight": inr(v[1]), "Advance": inr(v[2]),
                                    "Balance": inr(v[1] - v[2])} for k, v in sorted(bm.items())]), hide_index=True, use_container_width=True)
    with t3:
        st.dataframe(pd.DataFrame([{"Date": _lr_date(r).strftime("%d-%m-%Y"), "LR No": r["lr_no"], "Consignor": r.get("consignor", ""),
                                    "Consignee": r.get("consignee", ""), "From": r.get("frm", ""), "To": r.get("to", ""),
                                    "Truck": r.get("truck", ""), "Freight": inr(lr_totals(r)["total"])} for r in rows]),
                     hide_index=True, use_container_width=True)
    st.download_button("📥 Excel Report download karein (Day-wise + Month-wise + LR Details)", report_xlsx(rows, d_from, d_to),
                       file_name=f"LR_Report_{d_from.strftime('%d-%m-%Y')}_to_{d_to.strftime('%d-%m-%Y')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", use_container_width=True)

# ---------- TRUCK REPORT: truck number se us truck mein loaded saari LR ka material ----------
def truck_key(x):
    """'mp 20-ga 1234' aur 'MP20GA1234' ek hi truck hain."""
    return re.sub(r"[^0-9A-Z]", "", str(x or "").upper())

def lr_trucks(x):
    """Ek LR mein comma/slash se kai truck likhe hon to sab."""
    return list(dict.fromkeys(k for k in (truck_key(t) for t in re.split(r"[,/;]", str(x or ""))) if k))

def item_text(it):
    return " ".join(x for x in (str(it.get("packages") or ""), str(it.get("packing") or ""), str(it.get("descr") or "")) if x).strip()

def goods_text(d):
    return "; ".join(t for t in (item_text(it) for it in (d.get("items") or [])) if t)

def weight_kg(d):
    """KG mein wajan; Fixed / khaali ho to 0."""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(d.get("weight") or ""))
    if not m or d.get("wunit") not in ("KG", "MT"):
        return 0.0
    return num(m.group(0)) * (1000 if d["wunit"] == "MT" else 1)

def truck_material(rows):
    """Material-wise jod: BUCKET 28, DRUM 1 ..."""
    out = {}
    for r in rows:
        for it in r.get("items") or []:
            ds = re.sub(r"\s+", " ", str(it.get("descr") or it.get("packing") or "")).strip().upper() or "(naam nahi likha)"
            g = out.setdefault(ds, [0.0, set()]); g[0] += num(it.get("packages")); g[1].add(r["lr_no"])
    return sorted(((k, v[0], len(v[1])) for k, v in out.items()), key=lambda x: (-x[1], x[0]))

def truck_sum(rows):
    t = {"n": len(rows), "pkg": 0.0, "kg": 0.0, "total": 0.0, "adv": 0.0, "bal": 0.0, "topay": 0.0}
    for r in rows:
        a = lr_totals(r)
        t["pkg"] += sum(num(it.get("packages")) for it in r.get("items") or []); t["kg"] += weight_kg(r)
        t["total"] += a["total"]; t["adv"] += a["adv"]; t["bal"] += a["bal"]
        if r.get("ftype") == "To Pay":
            t["topay"] += a["bal"]
    return t

def truck_pdf(truck, rows, period):
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Spacer
    from reportlab.lib import colors
    NAVY, BAND, LINE = colors.HexColor("#0B3C5D"), colors.HexColor("#F3F7FA"), colors.HexColor("#8A97A3")
    P = lambda s, sz=7.6, bold=False, al=0, col="#111111": TextCell(s, sz, bold, al, col)
    W = 842 - 44
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=22, rightMargin=22, topMargin=20, bottomMargin=26, title=f"Truck {truck} Report")
    t = truck_sum(rows)
    from reportlab.platypus import Image as RLImage
    lg = RLImage(LOGO, 46, 46, kind="proportional") if os.path.exists(LOGO) else ""
    info = "  |  ".join(x for x in (f"GSTIN: {cfg('GSTIN')}" if cfg("GSTIN") else "", f"Mob: {cfg('MOBILES')}" if cfg("MOBILES") else "", cfg("EMAIL")) if x)
    head = Table([[lg, [P(cfg("COMPANY_NAME").upper(), 17, True, 1, "#0B3C5D"), Spacer(1, 5), P(cfg("COMPANY_ADDRESS"), 8, False, 1), P(info, 8, False, 1)], ""]], colWidths=[56, W - 112, 56])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    bar = Table([[P("TRUCK LOADING REPORT", 11, True, 0, "#FFFFFF"), P(f"Truck No: {truck}", 12, True, 1, "#FFFFFF"), P(f"Date: {period}", 9.5, True, 2, "#FFFFFF")]], colWidths=[W * .32, W * .34, W * .34])
    bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    heads = ["SN", "LR No.", "Date", "Consignor", "Consignee", "From", "To", "Material (Nag / Packing / Saaman)", "Nag", "Weight", "Payment", "Freight", "Advance", "Balance"]
    ws = [22, 40, 51, 95, 95, 56, 62, 119, 30, 48, 46, 46, 44, 44]
    al = [1, 1, 1, 0, 0, 0, 0, 0, 2, 2, 1, 2, 2, 2]
    data = [[P(h, 7.4, True, 1, "#FFFFFF") for h in heads]]
    for i, r in enumerate(rows, 1):
        a = lr_totals(r)
        dd = _lr_date(r)
        v = [i, r["lr_no"], dd.strftime("%d-%m-%Y") if dd else r.get("date"), r.get("consignor"), r.get("consignee"), r.get("frm"), r.get("to"), goods_text(r),
             items_summary(r.get("items") or [])[0], wtxt(r), r.get("ftype"), g0(a["total"]), g0(a["adv"]), g0(a["bal"])]
        data.append([P(x, 7.4, k == 1, al[k]) for k, x in enumerate(v)])
    data.append([P("TOTAL", 8, True, 2)] + [""] * 7 + [P(f"{t['pkg']:g}", 8, True, 2), P(f"{t['kg']:g} KG" if t["kg"] else "", 7.2, True, 2), "",
                 P(g0(t["total"]), 7.6, True, 2), P(g0(t["adv"]), 7.6, True, 2), P(g0(t["bal"]), 7.6, True, 2)])
    tb = Table(data, colWidths=ws, repeatRows=1)
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F6F8B")), ("GRID", (0, 0), (-1, -1), .4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, BAND]), ("SPAN", (0, -1), (7, -1)), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FFF3D6")),
                            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    mt = [[P(h, 7.6, True, 1, "#FFFFFF") for h in ("Material", "Kul Nag", "Kitni LR mein")]] + [[P(a, 7.6), P(f"{b:g}", 7.6, True, 2), P(n, 7.6, False, 1)] for a, b, n in truck_material(rows)]
    mtb = Table(mt, colWidths=[230, 60, 70], repeatRows=1, hAlign="LEFT")
    mtb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), .4, LINE), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BAND]),
                             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    summ = P(f"Kul LR: {t['n']}   |   Kul Nag: {t['pkg']:g}   |   Kul Freight: ₹ {inr(t['total'])}   |   To Pay vasooli: ₹ {inr(t['topay'])}", 9.5, True)
    sign = Table([[P("Driver ke sign", 8), P("Loading karne wale ke sign", 8, False, 1), P("For " + cfg("COMPANY_NAME"), 8, True, 2)]], colWidths=[W / 3] * 3)
    def foot(cv, dc):
        cv.setFont("DV", 7); cv.setFillColorRGB(.35, .35, .35); cv.drawCentredString(421, 12, f"Page {dc.page}")
    from reportlab.platypus import KeepTogether
    doc.build([head, bar, Spacer(1, 7), summ, Spacer(1, 7), tb, Spacer(1, 12), mtb, KeepTogether([Spacer(1, 38), sign])], onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()

def truck_xlsx(truck, rows, period):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k); MONEY = '#,##0.00;-#,##0.00;"-"'
    wb = Workbook(); ws = wb.active; ws.title = "Truck Report"
    heads = ["SN", "LR No.", "Date", "Consignor", "Consignee", "From", "To", "Material", "Nag", "Weight", "Payment", "Freight (Rs)", "Advance (Rs)", "Balance (Rs)"]
    wd = (6, 12, 12, 26, 26, 15, 15, 36, 9, 12, 11, 13, 13, 13)
    for i, w in enumerate(wd):
        ws.column_dimensions[chr(65 + i)].width = w
    for row, text, sz, col, fill, h in ((1, cfg("COMPANY_NAME").upper(), 17, "0B3C5D", None, 28), (2, cfg("COMPANY_ADDRESS"), 10, "333333", None, 16),
                                        (3, f"TRUCK LOADING REPORT   |   Truck No: {truck}   |   {period}", 12.5, "FFFFFF", "0B3C5D", 24)):
        ws.merge_cells(f"A{row}:N{row}"); c = ws[f"A{row}"]; c.value = text; c.font = F(size=sz, bold=row != 2, color=col)
        c.alignment = Alignment(horizontal="center", vertical="center"); ws.row_dimensions[row].height = h
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
    for i, h in enumerate(heads, 1):
        c = ws.cell(5, i, h); c.font = F(size=10, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1F6F8B"); c.border = box
        c.alignment = Alignment(horizontal="center", vertical="center")
    for n, r in enumerate(rows):
        i = 6 + n; a = lr_totals(r)
        pk = sum(num(it.get("packages")) for it in r.get("items") or [])
        for col, v in enumerate([n + 1, str(r["lr_no"]), _lr_date(r), r.get("consignor"), r.get("consignee"), r.get("frm"), r.get("to"), goods_text(r), pk, wtxt(r),
                                 r.get("ftype"), a["total"], a["adv"], f"=L{i}-M{i}"], 1):
            c = ws.cell(i, col, v); c.border = box; c.font = F(size=10)
            if isinstance(v, str) and v.startswith("=") and col != 14:
                c.data_type = "s"
            c.alignment = Alignment(horizontal="center" if col in (1, 2, 3, 10, 11) else "right" if col in (9, 12, 13, 14) else "left", vertical="center")
            if col >= 12:
                c.number_format = MONEY
        ws.cell(i, 3).number_format = "dd-mm-yyyy"
        _xl_wrap_row(ws, i, [(4, 26), (5, 26), (6, 15), (7, 15), (8, 36)])
    last = 5 + max(1, len(rows)); t = last + 1
    ws.cell(t, 1, "Total"); ws.merge_cells(f"A{t}:H{t}")
    for col in (9, 12, 13, 14):
        L_ = chr(64 + col); ws.cell(t, col, f"=SUM({L_}6:{L_}{last})")
    for col in range(1, 15):
        c = ws.cell(t, col); c.font = F(size=10.5, bold=True); c.fill = PatternFill("solid", fgColor="FFF3D6"); c.border = box
        c.alignment = Alignment(horizontal="right")
        if col >= 12:
            c.number_format = MONEY
    r0 = t + 3
    for k, h in enumerate(("Material-wise jod", "Kul Nag", "Kitni LR mein")):
        c = ws.cell(r0, 4 + k, h); c.font = F(size=10, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="0B3C5D"); c.border = box
    for n, (a, b, cnt) in enumerate(truck_material(rows), 1):
        for k, v in enumerate((a, b, cnt)):
            c = ws.cell(r0 + n, 4 + k, v); c.border = box; c.font = F(size=10)
            if k == 0:
                c.data_type = "s"
    ws.freeze_panes = "A6"; ws.sheet_view.showGridLines = False; ws.print_title_rows = "5:5"
    ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def _assign_truck_cb(byno):
    ss = st.session_state
    trk = truck_key(ss.get("tk_new")); pick = ss.get("tk_lrs") or []
    if not trk or not pick:
        ss["tkmsg"] = ("error", "LR chunein aur truck number likhein."); return
    done = 0
    try:
        for n in pick:
            r = lr_get(n)
            if r:
                lr_save(dict(r, truck=trk)); done += 1
        ss["tkmsg"] = ("success", f"{done} LR truck {trk} mein daal di gayi.")
        ss["tk_lrs"] = []; ss["tk_new"] = ""; ss["tk_pick"] = trk
    except Exception as e:
        ss["tkmsg"] = ("error", f"{done} LR ke baad ruk gaya: {e}")

def truck_page():
    ss = st.session_state
    st.subheader("🚛 Truck Report")
    st.caption("Truck number chunein - us truck mein jitni bhi LR ka maal load hai, sab ek saath dikhega.")
    try:
        allr = lr_all()
    except Exception as e:
        st.error(f"LR nahi mil paye: {e}"); return
    byt = {}
    for r in allr:
        for t in lr_trucks(r.get("truck")):
            byt.setdefault(t, []).append(r)
    if "tkmsg" in ss:
        kind, txt = ss.pop("tkmsg"); getattr(st, kind)(txt)
    byno = {r["lr_no"]: r for r in allr}
    with st.expander("➕ LR ko truck mein daalein / truck number badlein", expanded=not byt):
        st.caption("LR pehle ban gayi aur truck baad mein tay hua? Yahan ek saath kai LR chunkar truck number lagayein.")
        only = st.checkbox("Sirf bina truck number wali LR dikhayein", value=True, key="tk_only")
        opts = [n for n, r in byno.items() if not only or not lr_trucks(r.get("truck"))]
        ss["tk_lrs"] = [x for x in ss.get("tk_lrs", []) if x in opts]
        st.multiselect("LR chunein", opts, key="tk_lrs", placeholder="LR number / party likhkar dhoondhein" if opts else "Koi LR nahi",
                       format_func=lambda n: f"{n} | {fmt_d(byno[n].get('date'))} | {byno[n]['consignee']} | {byno[n]['to']}" + (f" | {byno[n]['truck']}" if byno[n].get("truck") else ""))
        st.text_input("Truck No.", key="tk_new", placeholder="jaise MP20GA1234")
        st.button("🚛 In LR par ye truck lagayein", on_click=_assign_truck_cb, args=(byno,), use_container_width=True)
    if not byt:
        st.info("Abhi kisi LR mein truck number nahi hai. LR form mein Truck No. bharein, ya upar se LR ko truck mein daalein."); return
    last = lambda t: max((_lr_date(r) or dt.date.min) for r in byt[t])
    trucks = sorted(byt, key=lambda t: (last(t), t), reverse=True)
    if ss.get("tk_pick") not in trucks:
        ss["tk_pick"] = trucks[0]
    trk = st.selectbox("🚛 Truck number (type karke dhoondhein)", trucks, key="tk_pick", format_func=lambda t: f"{t}  ({len(byt[t])} LR)")
    rows = byt[trk]
    days = sorted({x for x in (_lr_date(r) for r in rows) if x}, reverse=True)
    mode = st.radio("Kab ka maal?", ["Ek din", "Dates chunein", "Saari dates"], horizontal=True, key="tk_mode")
    if mode == "Ek din" and days:
        if ss.get("tk_day") not in days:
            ss["tk_day"] = days[0]
        day = st.selectbox("LR ki date", days, key="tk_day", format_func=lambda x: f"{x.strftime('%d-%m-%Y')}  ({sum(_lr_date(r) == x for r in rows)} LR)")
        rows = [r for r in rows if _lr_date(r) == day]; period = day.strftime("%d-%m-%Y")
    elif mode == "Dates chunein" and days:
        a, b = st.columns(2)
        d1 = a.date_input("Kab se", value=days[-1], format="DD-MM-YYYY", key=f"tk_from_{trk}"); d2 = b.date_input("Kab tak", value=days[0], format="DD-MM-YYYY", key=f"tk_to_{trk}")
        rows = [r for r in rows if _lr_date(r) and d1 <= _lr_date(r) <= d2]; period = f"{d1.strftime('%d-%m-%Y')} se {d2.strftime('%d-%m-%Y')}"
    else:
        period = f"{days[-1].strftime('%d-%m-%Y')} se {days[0].strftime('%d-%m-%Y')}" if len(days) > 1 else (days[0].strftime("%d-%m-%Y") if days else "")
    if not rows:
        st.info("In dates mein is truck ki koi LR nahi."); return
    rows = sorted(rows, key=lambda r: (_lr_date(r) or dt.date.max, str(r["lr_no"]).zfill(20)))
    t = truck_sum(rows)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Kul LR", t["n"]); m2.metric("Kul Nag", f"{t['pkg']:g}"); m3.metric("Freight", f"₹ {inr(t['total'])}"); m4.metric("To Pay vasooli", f"₹ {inr(t['topay'])}")
    st.dataframe(pd.DataFrame([{"LR No": r["lr_no"], "Date": fmt_d(r.get("date")), "Consignor": r["consignor"], "Consignee": r["consignee"], "From": r["frm"], "To": r["to"],
                                "Material": goods_text(r), "Nag": items_summary(r.get("items") or [])[0], "Weight": wtxt(r), "Payment": r.get("ftype"),
                                "Freight": inr(lr_totals(r)["total"]), "Advance": inr(lr_totals(r)["adv"]), "Balance": inr(lr_totals(r)["bal"])} for r in rows]), hide_index=True, use_container_width=True)
    st.markdown("**Material-wise jod**")
    st.dataframe(pd.DataFrame([{"Material": a, "Kul Nag": f"{b:g}", "Kitni LR mein": n} for a, b, n in truck_material(rows)]), hide_index=True, use_container_width=True)
    man = [m for m in reg_manual() if trk in lr_trucks(m.get("truck")) and _norm_no(m.get("lr_no")) not in {_norm_no(k) for k in byno}]
    if man:
        st.caption("LR Register mein haath se jodi hui LR bhi is truck par hain (inka material software mein nahi hai, upar ke jod mein shaamil nahi): " + ", ".join(m["lr_no"] for m in man))
    pdf = truck_pdf(trk, rows, period)
    fn = re.sub(r"[^A-Za-z0-9_-]+", "_", f"Truck_{trk}_{period}")
    b1, b2 = st.columns(2)
    b1.download_button("📄 Truck Report PDF", pdf, file_name=fn + ".pdf", mime="application/pdf", type="primary", use_container_width=True)
    b2.download_button("📥 Excel", truck_xlsx(trk, rows, period), file_name=fn + ".xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)
    print_button(pdf, "🖨️ Truck Report Print", "ptruck")
    with st.expander("👁️ Report ka preview"):
        p = pdf_to_png(pdf)
        if p:
            st.image(p, use_container_width=True)

# ---------- Password (login ID nahi, sirf password) ----------
import secrets as _secrets

def _pw_hash(pw, salt=None):
    salt = salt or _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"

def _pw_ok(pw, stored):
    try:
        salt, h = stored.split("$", 1)
        return hmac.compare_digest(_pw_hash(pw, salt).split("$", 1)[1], h)
    except Exception:
        return False

def pw_get():
    """Saved password ka hash ('' = abhi password nahi bana). Online ho to Supabase, warna lr.db."""
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + SBT + f"?select=data&lr_no=eq.{PW_ROW}", headers=sb[1], timeout=20)
        _chk(r)
        rows = r.json()
        return rows[0]["data"] if rows else ""
    with db() as c:
        r = c.execute("select v from settings where k='APP_PASSWORD_HASH'").fetchone()
    return r[0] if r and r[0] else ""

def pw_set(pw):
    hv = _pw_hash(pw)
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + SBT + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": PW_ROW, "data": hv, "updated": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"})
        _chk(r)
        return
    with db() as c:
        c.execute("insert or replace into settings values('APP_PASSWORD_HASH', ?)", (hv,))

def pw_check(pw, stored):
    """Saved password, ya secrets ka MASTER_PASSWORD (password bhool jaane par)."""
    master = str(S.get("MASTER_PASSWORD", "")).strip()
    return bool(pw) and ((stored and _pw_ok(pw, stored)) or (master and hmac.compare_digest(pw, master)))

def login_gate():
    ss = st.session_state
    if ss.get("auth"):
        return
    try:
        stored = pw_get()
    except Exception as e:
        st.error(f"Password check nahi ho paya: {e}")
        st.stop()
    st.title("🚚 " + (cfg("COMPANY_NAME") or "Voice LR"))
    if not stored:
        st.subheader("🔐 Naya password banayein")
        st.caption("Pehli baar: app ke liye password rakhein. Aage se app kholne par sirf yahi password daalna hoga.")
        with st.form("pw_new"):
            p1 = st.text_input("Naya password", type="password")
            p2 = st.text_input("Password dobara", type="password")
            if st.form_submit_button("✅ Password set karein", type="primary", use_container_width=True):
                if len(p1) < 4:
                    st.error("Password kam se kam 4 akshar ka rakhein.")
                elif p1 != p2:
                    st.error("Dono password ek jaise nahi hain.")
                else:
                    try:
                        pw_set(p1); ss["auth"] = True; st.rerun()
                    except Exception as e:
                        st.error(f"Password save nahi hua: {e}")
    else:
        st.subheader("🔐 Password daalein")
        with st.form("pw_login"):
            p = st.text_input("Password", type="password")
            if st.form_submit_button("🔓 Kholein", type="primary", use_container_width=True):
                if pw_check(p, stored):
                    ss["auth"] = True; st.rerun()
                else:
                    st.error("Password galat hai.")
    st.stop()

# ---------- QR viewer: QR scan karne par LR khulta hai ----------
if "lr" in st.query_params or "no" in st.query_params:
    try:
        if "no" in st.query_params:
            _no = str(st.query_params["no"])
            if not hmac.compare_digest(str(st.query_params.get("s", "")).encode(), lr_sig(_no).encode()):
                raise ValueError("link galat")
            _d = lr_get(_no)
            if not _d:
                raise ValueError("LR nahi mili")
        else:
            _d = lr_from_token(str(st.query_params["lr"]))
        st.title("🚚 " + (cfg("COMPANY_NAME") or "LR"))
        st.subheader(f"LR No: {_d['lr_no']}")
        _pdf = make_pdf(_d)
        _png = pdf_to_png(_pdf)
        if _png:
            st.image(_png, use_container_width=True)
        else:
            st.info(f"{_d['frm']} se {_d['to']} | {_d['consignor']} -> {_d['consignee']} | Truck {_d['truck']}")
        st.download_button("📄 LR PDF download karein", _pdf, file_name=pdf_name(_d), mime="application/pdf",
                           use_container_width=True, type="primary")
    except Exception:
        st.error("Ye LR link sahi nahi hai ya badal diya gaya hai. Nayi QR scan karein.")
    st.stop()


# ---------- Bill QR viewer: QR scan karne par bill khulta hai ----------
if "bill" in st.query_params:
    try:
        _d, _b = bill_from_token(str(st.query_params["bill"]))
        st.title("🧾 " + (cfg("COMPANY_NAME") or "Invoice"))
        st.subheader(f"Invoice No: {_b['inv_no']}  |  LR: {_d['lr_no']}")
        _pdf = make_bill_pdf(_d, _b)
        _png = pdf_to_png(_pdf)
        if _png:
            st.image(_png, use_container_width=True)
        st.download_button("📄 Bill PDF download karein", _pdf, file_name=bill_pdf_name(_d, _b), mime="application/pdf",
                           use_container_width=True, type="primary")
    except Exception:
        st.error("Ye bill link sahi nahi hai ya badal diya gaya hai. Nayi QR scan karein.")
    st.stop()

login_gate()

# ---------- UI ----------
init()   # yahan, taaki saare helper functions pehle ban chuke hon (warna agla LR number galat aata tha)
st.title("🚚 Bolkar LR Bharein")
st.caption(cfg("COMPANY_NAME"))
MENU = ["Naya LR", "Saved LR", "🧾 Bill", "🗂️ Saved Bills", "🏢 Parties", "📒 LR Register", "🚛 Truck Report", "📊 Reports", "Company Details", "🔐 Password"]
if st.session_state.get("_open_bill_next"):
    open_bill_cb(st.session_state.pop("_open_bill_next"))
page = st.radio("Menu", MENU, horizontal=True, key="page", label_visibility="collapsed")

if page == "🔐 Password":
    st.subheader("Password badlein")
    with st.form("pw_change", clear_on_submit=True):
        old = st.text_input("Purana password", type="password")
        n1 = st.text_input("Naya password", type="password")
        n2 = st.text_input("Naya password dobara", type="password")
        if st.form_submit_button("💾 Password badlein", type="primary", use_container_width=True):
            try:
                if not pw_check(old, pw_get()):
                    st.error("Purana password galat hai.")
                elif len(n1) < 4:
                    st.error("Naya password kam se kam 4 akshar ka rakhein.")
                elif n1 != n2:
                    st.error("Naye dono password ek jaise nahi hain.")
                else:
                    pw_set(n1)
                    st.success("Password badal gaya. Agli baar naya password daalein.")
            except Exception as e:
                st.error(f"Password nahi badla: {e}")
    st.caption("Password bhool jaayein to Streamlit Secrets mein MASTER_PASSWORD = \"koi password\" daalkar usse khol sakte hain, phir yahan naya password rakh dein.")
    st.divider()
    if st.button("🚪 Logout", use_container_width=True):
        st.session_state["auth"] = False
        st.rerun()

if page == "🧾 Bill":
    bill_page()
else:
    st.session_state["b_for"] = None   # wapas aane par bill LR se dobara bhare

if page == "🚛 Truck Report":
    truck_page()

if page == "🗂️ Saved Bills":
    saved_bills_page()

if page == "🏢 Parties":
    parties_page()

if page == "📒 LR Register":
    register_page()

if page == "📊 Reports":
    reports_page()


if page == "Naya LR":
    if st.session_state.get("edit_lr"):
        st.info(f"✏️ Edit mode: LR {st.session_state['edit_lr']} - badlav karke PDF download karein, LR apne aap update ho jaayega.")
    _g = st.session_state.get("audio_gen", 0)
    st.audio_input("🎤 Mic dabake bolein, phir rok dein", key=f"mic_{_g}")
    st.file_uploader("📁 Ya voice file upload karein (WhatsApp voice note, mp3, m4a, wav, ogg, opus)",
                     type=["wav", "mp3", "m4a", "aac", "ogg", "opus", "oga", "flac"], key=f"upl_{_g}")
    st.text_area("Ya yahan type karein / bola hua text edit karein", key="spoken", height=80)
    st.button("🤖 Form bharein", type="primary", use_container_width=True, on_click=do_fill)
    if "msg" in st.session_state:
        kind, txt = st.session_state.pop("msg")
        getattr(st, kind)(txt)

    st.subheader("LR Form")
    ss = st.session_state
    c1, c2 = st.columns(2)
    c1.text_input("LR No.", key="f_lr_no")
    c2.date_input("LR Date", key="f_date", format="DD-MM-YYYY")
    _no = _norm_no(ss["f_lr_no"])
    if _no and _no in lr_numbers() and _norm_no(ss.get("edit_lr")) != _no:
        st.warning(f"⚠️ LR {ss['f_lr_no'].strip()} pehle se ban chuki hai! Naya LR number daalein, "
                   "ya purani LR badalni ho to 'Saved LR' se Edit karein.")
    _pn = party_names()
    st.session_state["_pb_full"] = True
    _party_block()
    st.session_state["_pb_full"] = False
    c1, c2 = st.columns(2)
    c1.selectbox("📋 Saved Truck chunein", truck_names(), index=None, key="pick_truck", placeholder="Truck number dhoondhein",
                 on_change=_place_pick_cb, args=("truck",))
    c2.text_input("Truck No.", key="f_truck", placeholder="jaise MP20GA1234", help="Isi number se Truck Report banti hai. Baad mein bhi 'Truck Report' page se laga sakte hain.")
    c1, c2, c3 = st.columns(3)
    c1.selectbox("Transport Mode", MODES, key="f_mode"); c2.selectbox("Delivery Type", DTYPES, key="f_dtype"); c3.selectbox("Payment Status", FTYPES, key="f_ftype")

    st.markdown("**Items** (Product / Material · Packaging Type · Nag · Freight Rate)")
    for i in range(int(ss["n_items"])):
        a, b, c_, e_ = st.columns([2.2, 1.5, .9, 1.1])
        a.text_input(f"Product / Material {i + 1}", key=f"f_idesc_{i}", placeholder="jaise BUCKET")
        b.text_input("Packaging Type (LxBxH)", key=f"f_ipack_{i}")
        c_.text_input("Nag", key=f"f_ipk_{i}", on_change=_lr_rate_cb, help="Articles / Packages")
        e_.text_input("Freight Rate", key=f"f_irate_{i}", on_change=_lr_rate_cb, placeholder="na ho to khaali")
    i1, i2 = st.columns(2)
    i1.button("➕ Item jodein", use_container_width=True, on_click=add_item, disabled=ss["n_items"] >= MAXI)
    i2.button("➖ Aakhri item hatayein", use_container_width=True, on_click=del_item, disabled=ss["n_items"] <= 1)
    c1, c2 = st.columns(2)
    c1.selectbox("Freight Rate kis par", list(RATE_UNITS), key="f_runit", format_func=RATE_UNITS.get, on_change=_lr_rate_cb,
                 help="Rate daalte hi Basic Freight apne aap banta hai: Per Nag = nag x rate, Per KG/MT = wajan x rate, Fixed = rate hi freight.")
    c2.text_input("Weight", key="f_weight", placeholder="2 MT / 500 KG / Fixed", on_change=_lr_rate_cb,
                  help="Unit saath mein likhein: 2 MT, 500 KG ya Fixed. Sirf number likha to KG maana jaayega.")

    st.markdown("**Freight aur charges (Rs.)**")
    c1, c2, c3 = st.columns(3)
    c1.text_input("Total Basic Freight", key="f_freight"); c2.text_input("Service Charge", key="f_svc"); c3.text_input("Loading & Unloading", key="f_load")
    c1.text_input("COD / DOD", key="f_cod"); c2.text_input("Other Charges", key="f_other"); c3.text_input("Advance Paid", key="f_advance")
    _t = lr_totals({k: ss["f_" + k] for k in KEYS})
    st.write(f"**Total Freight: Rs {inr(_t['total'])}  |  Remaining Payable: Rs {inr(_t['bal'])}**")
    st.radio("Remaining amount kaun dega?", PAYBY, key="f_payby", horizontal=True)
    c1, c2 = st.columns(2)
    c1.text_input("Value (maal ki keemat)", key="f_value")
    c2.text_input("Invoice Number (kai ho to comma se)", key="f_invoice")
    c1.text_input("PO Number", key="f_po", placeholder="na ho to khaali")
    c2.text_input("Insurance details", key="f_ins", placeholder="khaali = 'not available or not insured'")
    st.text_input("Other Remark", key="f_remark")
    c1, c2 = st.columns(2)
    c1.checkbox("✍️ Digital signature lagayein", key="f_sign"); c2.checkbox("🔳 LR par QR chhapein", key="f_qr")

    d = {k: str(ss["f_" + k]).strip() for k in KEYS}
    d["truck"] = d["truck"].upper()
    d["items"] = get_items(ss)
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["sign"] = ss["f_sign"]; d["qr"] = ss["f_qr"]
    d["weight"], d["wunit"] = parse_wt(ss["f_weight"])
    d["cweight"] = ""; d["cunit"] = d["wunit"]; d["date"] = str(ss["f_date"])
    for k in ("ftype", "mode", "dtype", "payby", "runit"):
        d[k] = ss["f_" + k]
    d["rate"] = next((it["rate"] for it in d["items"] if num(it.get("rate"))), "")
    d["consignor_gst"] = str(ss["f_cnor_gst"]).strip().upper(); d["consignee_gst"] = str(ss["f_cnee_gst"]).strip().upper()
    d["po_no"] = str(ss.get("f_po", "")).strip()
    copy_choice("ncopy_new")
    b1, b2, b3 = st.columns(3)
    editing = st.session_state.get("edit_lr")
    sv = "💾 Update" if editing else "💾 Save"
    pdf = make_pdf(d)
    fname = pdf_name(d)
    wa_to = cfg("WA_TO")
    if wa_ready() and wa_number(wa_to):
        st.checkbox(f"📲 PDF download karte hi WhatsApp par {wa_number(wa_to)} ko bhejein", value=True, key="f_wa")
    send = wa_ready() and wa_number(wa_to) and st.session_state.get("f_wa", True)
    if send:
        summary = f"{d['lr_no']} | {d['frm']} se {d['to']} | {d['consignor']}"[:200]
        caption = f"LR No: {d['lr_no']}\n{d['frm']} to {d['to']}\nConsignor: {d['consignor']}\nConsignee: {d['consignee']}\nTruck: {d['truck']}\nGoods: {d['packages']} {d['packing']} {d['descr']}"
        b1.button(f"{sv} + 📄 PDF + WhatsApp", use_container_width=True, type="primary", key='dfr3424', on_click=_defer_cb, args=('dfr3424',))
        _run_defer('dfr3424', dl_cb, (d, pdf, fname, wa_to, caption, summary), dl=(pdf, fname))
    else:
        b1.button(f"{sv} + 📄 PDF", use_container_width=True, type="primary", key='dfr3427', on_click=_defer_cb, args=('dfr3427',))
        _run_defer('dfr3427', dl_cb, (d,), dl=(pdf, fname))
        if not wa_ready():
            st.caption("WhatsApp par apne aap bhejne ke liye secrets mein WA_TOKEN aur WA_PHONE_ID daalein.")
    try:
        b3.download_button("🔳 QR (PNG)", qr_png(lr_qr_payload(d)), file_name=f"{d['lr_no']}_QR.png", mime="image/png", use_container_width=True)
    except Exception as e:
        b3.caption(f"QR nahi bana: {e}")
    b2.button(f"{sv} + 🖨️ Print", use_container_width=True, key='dfr3435', on_click=_defer_cb, args=('dfr3435',))
    _run_defer('dfr3435', save_print_cb, (d,))
    if st.session_state.pop("do_print_lr", False):
        st.caption("LR save ho gaya. Print window na khule (mobile par) to ye button dabayein:")
        print_button(pdf, "🖨️ LR Print karein", "plr", auto=True)
    if "msg2" in st.session_state:
        kind, txt = st.session_state.pop("msg2")
        getattr(st, kind)(txt)
    st.button("🧾 Is LR ka Bill banayein", use_container_width=True, key='dfr3442', on_click=_defer_cb, args=('dfr3442',))
    _run_defer('dfr3442', bill_from_form_cb, (d,))
    st.button("➕ Naya LR (form saaf)", use_container_width=True, on_click=reset_form)


def _lr_table(df):
    """Saved LR list: line par click karke LR chunein. Chuni hui rows lautata hai."""
    st.caption("👇 List mein kisi bhi LR ki line par click karein, neeche uske Edit / Bill / Print button aa jayenge.")
    try:
        ev = st.dataframe(df, use_container_width=True, hide_index=True, on_select="rerun",
                          selection_mode="single-row", key="lr_table")
        return list(ev.selection.rows) if ev is not None else []
    except TypeError:   # bahut purana Streamlit
        st.dataframe(df, use_container_width=True, hide_index=True)
        return []


def _lr_pick_ui(shown, sel):
    """List click ya LR number se ek LR chunein; kuch na chuna ho to None."""
    j1, _j2 = st.columns([3, 1])
    jn = j1.text_input("Ya LR number likhein", key="lr_jump", placeholder="LR number").strip().upper()
    if jn:
        hit = [i for i, r in enumerate(shown) if str(r.get("lr_no", "")).strip().upper() == jn]
        if hit:
            pick = hit[0]
        else:
            j1.caption("Ye LR number list mein nahi mila.")
            return None
    elif sel and sel[0] < len(shown):
        pick = sel[0]
    else:
        st.info("Upar list mein LR par click karein (ya LR number likhein).")
        return None
    r_ = shown[pick]
    st.markdown(f"**Chuna gaya LR: {r_.get('lr_no', '')}** | {r_.get('date', '')} | {r_.get('consignor', '')} ➜ {r_.get('consignee', '')}")
    return pick


if page == "Saved LR":
    st.caption("Storage: " + storage_mode())
    try:
        rows = lr_all()
    except Exception as e:
        rows = []
        st.error(f"Saved LR nahi mil paye: {e}")
    if not rows:
        st.info("Abhi koi LR save nahi hua. PDF download karte hi LR apne aap save ho jaata hai.")
    else:
        q = st.text_input("🔎 Khojein (LR number, party, truck, city...)", key="lr_q").strip().lower()
        def _line(r):
            return " ".join(str(r.get(k, "")) for k in ("lr_no", "consignor", "consignee", "frm", "to", "truck", "invoice")).lower()
        shown = [r for r in rows if q in _line(r)] if q else rows
        def _dd(x):
            try:
                return dt.date.fromisoformat(str(x)).strftime("%d-%m-%Y")
            except ValueError:
                return str(x)
        df = pd.DataFrame([{"LR No": r["lr_no"], "Date": _dd(r["date"]), "Consignor": r["consignor"], "Consignee": r["consignee"],
                            "From": r["frm"], "To": r["to"], "Truck": r["truck"], "Weight": wtxt(r), "Payment": r["ftype"], "Freight": f"{lr_totals(r)['total']:g}",
                            "Advance": r["advance"], "Invoice": r["invoice"],
                            "Bill No": (r.get("bill") or r.get("billed_in") or {}).get("inv_no", "")} for r in shown])
        _sel_rows = _lr_table(df)
        if shown:
            idx = _lr_pick_ui(shown, _sel_rows)
            if idx is not None:
                e1, e2 = st.columns(2)
                e1.button("✏️ Ye LR edit karein / PDF dobara banayein", type="primary", use_container_width=True,
                          on_click=edit_lr_cb, args=(shown[idx],))
                e2.button("🧾 Bill dekhein" if (shown[idx].get("bill") or shown[idx].get("billed_in")) else "🧾 Is LR ka Bill banayein", use_container_width=True,
                          on_click=open_bill_cb, args=(shown[idx]["lr_no"],))
                copy_choice("ncopy_saved")
                p1, p2 = st.columns(2)
                with p1:
                    try:
                        print_button(make_pdf(shown[idx]), f"🖨️ LR {shown[idx]['lr_no']} Print", "slr")
                    except Exception as e:
                        st.caption(f"LR print nahi bana: {e}")
                with p2:
                    if shown[idx].get("bill"):
                        try:
                            print_button(make_bill_pdf(shown[idx], shown[idx]["bill"]), f"🖨️ Bill {shown[idx]['bill'].get('inv_no', '')} Print", "sbill")
                        except Exception as e:
                            st.caption(f"Bill print nahi bana: {e}")
        else:
            st.warning("Koi LR nahi mila.")
        st.download_button("⬇️ Excel/CSV", df.to_csv(index=False).encode("utf-8-sig"), "lr_list.csv", "text/csv")

if page == "Company Details":
    st.caption("Ye details LR ke PDF mein upar chhapti hain. Badalkar Save karein.")
    FIELDS = [("COMPANY_NAME", "Company ka naam", ""), ("TAGLINE", "Tagline (naam ke neeche)", ""), ("WM_TAGLINE", "Watermark wali tagline", ""),
              ("LR_TOPLINE", "LR ke sabse upar (laal akshar)", ""),
              ("LR_ADDRESS", "LR par address (har line | se alag, max 3 line)", ""), ("COMPANY_ADDRESS", "Poora address (bill, Excel, truck report par)", ""),
              ("GSTIN", "GSTIN", ""), ("TPT_REG", "TPT Reg. No.", ""), ("BRANCH_CODE", "Branch Code", ""),
              ("MOBILES", "Mobile numbers (comma se alag)", ""), ("EMAIL", "Email", ""), ("SERVICE_AREA", "Service Area (LR ke neeche)", ""),
              ("PLACES", "From / To dropdown ki jagah (comma se alag)", ""), ("INS_TEXT", "Insurance wala text", ""),
              ("DEM_AFTER", "Demurrage kitni der baad (jaise 1 hour)", ""), ("DEM_RATE", "Demurrage Rs. per hour", ""),
              ("LR_START", "Pehla LR number (is software se banne wala)", ""), ("LR_PREFIX", "LR number ka prefix (na ho to khaali)", ""),
              ("LR_MARK", "LR par number ke aage ka nishaan (photo wali LR mein // hai; na chahiye to khaali)", ""),
              ("LR_COPIES", "LR ki copies ke naam (comma se alag)", ""),
              ("APP_URL", "App ka online link (QR scan par LR isi se khulega, jaise https://xxxx.streamlit.app)", ""),
              ("WA_TO", "WhatsApp number jis par LR PDF jaana hai (country code ke saath)", ""),
              ("BILL_PREFIX", "Bill number ka prefix", ""), ("BILL_START", "Pehla bill number (is software se banne wala)", ""),
              ("BILL_COPIES", "Bill ki copies (comma se alag, jaise ORIGINAL FOR RECIPIENT,DUPLICATE FOR TRANSPORTER)", ""),
              ] + BANK_FIELDS
    with st.form("company"):
        vals = {k: st.text_input(lab, value=cfg(k, dflt), key="cfg_" + k) for k, lab, dflt in FIELDS}
        logo = st.file_uploader("Logo (png/jpg) - LR ke upar-baayen kone mein lagega", type=["png", "jpg", "jpeg"])
        stamp_up = st.file_uploader("Rubber stamp (png/jpg) - bill par sign ke saath lagega", type=["png", "jpg", "jpeg"])
        sign_up = st.file_uploader("Digital signature (png/jpg) - LR par Authorized Signatory ke upar lagega", type=["png", "jpg", "jpeg"])
        if st.form_submit_button("💾 Save Company Details", use_container_width=True):
            try:
                cfg_save({k: v.strip() for k, v in vals.items()})
            except Exception as e:
                st.error(f"Save nahi hua: {e}"); st.stop()
            try:
                if logo is not None:
                    open(LOGO, "wb").write(prep_logo(logo.getvalue()))
                if stamp_up is not None:
                    open(STAMP, "wb").write(prep_png(stamp_up.getvalue(), ink=(88, 60, 185), max_w=900))
                if sign_up is not None:
                    open(SIGN, "wb").write(prep_png(sign_up.getvalue(), ink=(20, 50, 200), max_w=700))
            except Exception as e:
                st.error(f"Image process nahi hui: {e}")
            st.success("Save ho gaya. Ab se PDF mein ye details aayengi.")
    cc1, cc2 = st.columns(2)
    if os.path.exists(LOGO):
        cc1.image(LOGO, width=90, caption="Current logo")
    if os.path.exists(SIGN):
        cc2.image(SIGN, width=140, caption="Current signature")
    if os.path.exists(STAMP):
        st.image(STAMP, width=200, caption="Current rubber stamp")

st.session_state.pop("_defer", None)   # na chala ho to agli baar mat chalao
