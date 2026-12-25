SHAMBHU CARGO SOLUTION  -  VOICE LR
SSG Softech Solution

LAPTOP PAR CHALANE KE STEPS (Windows)
1. Python 3.10+ install karein (python.org) - "Add Python to PATH" zaroor tick karein.
2. ZIP ko extract karein.
3. run.bat par double-click karein. Pehli baar internet chahiye (2-5 minute).
   Notepad khulega: GEMINI_API_KEY daalkar save karein (sirf voice ke liye chahiye).
4. Browser mein http://localhost:8501 khulega. Pehli baar password banayein.
5. Desktop icon ke liye "Shortcut to Desktop.bat" par double-click karein.

SABSE PEHLE "Company Details" PAGE DEKHEIN
- Pehla LR number: 23945 rakha hai (photo wali LR 23944 thi). Agar aage ki LR ban chuki hain to yahan badlein.
- IFSC code: photo mein khaali tha, bharein.
- Logo: photo se liya gaya hai. Asli logo file ho to yahin upload karein, aur saaf chhapega.

NAYA LR
- Mic se bolein / voice file daalein / type karein > "Form bharein" > check karein > "Save + PDF" ya "Save + Print".
- Consignor, Consignee, From, To aur Truck ke dropdown hain. Party ka GSTIN, mobile, address ek baar bharne par yaad rehta hai.
- Freight Rate bharte hi Basic Freight apne aap banta hai (Per Nag / Per KG / Per MT / Fixed).
- Truck No, Weight, Invoice, Value, PO No bharein to LR ke "Other Remark" mein chhapte hain. Khaali hon to LR bilkul photo jaisi.
- Copies: 1 copy (A4 ke upar ke aadhe hisse mein), 2 copies (ek A4 par), ya 4 copies (2 A4 par).
- Print dialog mein size "Actual size / 100%" rakhein.

TRUCK REPORT
- Menu mein "Truck Report" > truck number chunein > us truck mein loaded saari LR, unka material, nag, wajan, freight aur To Pay vasooli.
- Ek din ka maal, apni dates, ya saari dates. PDF, Print aur Excel.
- Truck baad mein tay ho to usi page par kai LR ek saath chunkar truck number laga sakte hain.
- MP20GA1234, "mp 20 ga 1234" aur MP-20-GA-1234 ek hi truck maane jaate hain.

BAAKI PAGES
- Saved LR: khojein, edit, dobara PDF/print.      - Bill: ek ya kai LR ka ek bill, GST (RCM 5%) ya Non GST.
- Saved Bills, Parties, LR Register (Excel), Reports (Day-wise / Month-wise Excel), Company Details, Password.
- Reports aur Bill mein "Freight" = Basic Freight + saare charges.

QR
- APP_URL khaali ho to QR mein LR ki details ka text aata hai. Online link daalne par scan karke LR khulti hai.

ONLINE (Streamlit Cloud)
- app.py, requirements.txt, logo.png, signature.png, watermark.jpg, fonts folder aur .streamlit/config.toml GitHub par daalein.
- SUPABASE_SETUP.txt ke steps karein, warna restart par LR mit jaayengi.
- Online par logo/signature badalna ho to GitHub par logo.png / signature.png badlein (upload restart par hat jaata hai).
- lr.db aur .streamlit/secrets.toml GitHub par kabhi na daalein.

BACKUP: laptop par saara data lr.db file mein hai. Ise roz copy karke rakhein.
UPDATE: sirf app.py badlein (aur jo nayi files milein). lr.db, secrets.toml aur logo.png ko na chhedein.
