#!/usr/bin/env python3
"""WA Campaigns: official WhatsApp Business Cloud API campaign manager. Python 3.8+, no dependencies."""
import os, json, hashlib, sqlite3, threading, time, random, re, base64, html, urllib.request, urllib.parse, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime

DB = os.environ.get("DB_PATH", "campaigns.db")
TOKEN = os.environ.get("WA_TOKEN", "")
PHONE_ID = os.environ.get("WA_PHONE_NUMBER_ID", "")
VERIFY = os.environ.get("WA_VERIFY_TOKEN", "change-me")
PASSWORD = os.environ.get("APP_PASSWORD", "admin")
API = "https://graph.facebook.com/v20.0/%s/messages"
STOP_WORDS = {"stop", "unsubscribe", "ايقاف", "إيقاف", "الغاء", "إلغاء", "الغاء الاشتراك", "إلغاء الاشتراك", "توقف"}
lock = threading.Lock()
SESS = hashlib.sha256((PASSWORD + "|wa").encode()).hexdigest()
LOGIN = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><body style="font-family:system-ui;direction:rtl;background:#f4f6f8;display:flex;justify-content:center;padding-top:80px"><form method=post action=/login style="background:#fff;padding:24px;border-radius:10px;box-shadow:0 1px 4px #0003;width:300px"><h3>حملات واتساب</h3>%s<input name=password type=password placeholder="كلمة السر" autocapitalize=off autocorrect=off style="width:100%%;padding:10px;margin:8px 0;box-sizing:border-box"><button style="width:100%%;padding:10px;background:#128c7e;color:#fff;border:0;border-radius:6px">دخول</button></form>"""

def db():
    c = sqlite3.connect(DB, timeout=30); c.row_factory = sqlite3.Row; return c

def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS contacts(phone TEXT PRIMARY KEY, name TEXT, grp TEXT DEFAULT 'عام', opted_out INTEGER DEFAULT 0, added TEXT);
        CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY, name TEXT, grp TEXT, variants TEXT, lang TEXT, start_at TEXT,
            min_delay INTEGER, max_delay INTEGER, daily_cap INTEGER, status TEXT DEFAULT 'scheduled', created TEXT);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, campaign_id INTEGER, phone TEXT, variant TEXT, status TEXT DEFAULT 'pending',
            error TEXT, wa_id TEXT, sent_at TEXT, UNIQUE(campaign_id, phone));
        CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY, phone TEXT, body TEXT, ts TEXT);
        """)

def now(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def norm(p):
    p = re.sub(r"\D", "", p or "")
    if p.startswith("00"): p = p[2:]
    if p.startswith("05") and len(p) == 10: p = "966" + p[1:]
    return p if 9 <= len(p) <= 15 else ""

def send_template(phone, template, lang):
    if not TOKEN or not PHONE_ID: return True, "dry-run-" + str(random.randint(1000, 9999)), ""
    body = {"messaging_product": "whatsapp", "to": phone, "type": "template",
            "template": {"name": template, "language": {"code": lang}}}
    req = urllib.request.Request(API % PHONE_ID, json.dumps(body).encode(),
                                 {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=30))
        return True, r["messages"][0]["id"], ""
    except urllib.error.HTTPError as e:
        return False, "", e.read().decode()[:300]
    except Exception as e:
        return False, "", str(e)[:300]

def worker():
    while True:
        try:
            with db() as c:
                camps = c.execute("SELECT * FROM campaigns WHERE status IN ('scheduled','running') AND start_at<=?", (now(),)).fetchall()
                delay = 3
                for cp in camps:
                    c.execute("UPDATE campaigns SET status='running' WHERE id=?", (cp["id"],))
                    today = c.execute("SELECT count(*) FROM messages WHERE campaign_id=? AND status!='pending' AND sent_at>=?",
                                      (cp["id"], datetime.now().strftime("%Y-%m-%d"))).fetchone()[0]
                    if today >= cp["daily_cap"]: continue
                    m = c.execute("""SELECT m.id, m.phone FROM messages m JOIN contacts k ON k.phone=m.phone
                                     WHERE m.campaign_id=? AND m.status='pending' AND k.opted_out=0 LIMIT 1""", (cp["id"],)).fetchone()
                    if not m:
                        c.execute("UPDATE campaigns SET status='done' WHERE id=?", (cp["id"],)); continue
                    variants = [v.strip() for v in cp["variants"].splitlines() if v.strip()]
                    v = random.choice(variants)
                    ok, wid, err = send_template(m["phone"], v, cp["lang"])
                    c.execute("UPDATE messages SET status=?, wa_id=?, error=?, variant=?, sent_at=? WHERE id=?",
                              ("sent" if ok else "failed", wid, err, v, now(), m["id"]))
                    delay = max(delay, random.randint(cp["min_delay"], cp["max_delay"]))
            time.sleep(delay)
        except Exception as e:
            print("worker error", e); time.sleep(5)

CSS = """body{font-family:system-ui,Tahoma;background:#f4f6f8;margin:0;direction:rtl}header{background:#128c7e;color:#fff;padding:14px 24px}
header a{color:#fff;margin-left:18px;text-decoration:none;font-weight:bold}main{max-width:980px;margin:20px auto;padding:0 16px}
.card{background:#fff;border-radius:10px;padding:16px;margin-bottom:16px;box-shadow:0 1px 3px #0002}table{width:100%;border-collapse:collapse}
td,th{padding:6px 8px;border-bottom:1px solid #eee;text-align:right}input,textarea,select{width:100%;padding:8px;margin:4px 0 10px;box-sizing:border-box}
button{background:#128c7e;color:#fff;border:0;padding:9px 18px;border-radius:6px;cursor:pointer}.red{background:#c0392b}.n{font-size:28px;font-weight:bold}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.warn{background:#fff3cd;padding:10px;border-radius:6px}"""

def page(body):
    mode = "" if TOKEN and PHONE_ID else '<div class="warn">وضع تجريبي: مفيش مفتاح واتساب متضبط، الرسايل مش بتتبعت فعلاً (بتتسجل بس).</div>'
    return f"""<!doctype html><html lang=ar><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>حملات واتساب</title>
<style>{CSS}</style><header><a href="/">الرئيسية</a><a href="/contacts">العملاء</a><a href="/new">حملة جديدة</a><a href="/replies">الردود</a></header><main>{mode}{body}</main></html>""".encode()

def E(x): return html.escape(str(x if x is not None else ""))

def home():
    with db() as c:
        rows = c.execute("""SELECT c.*, 
          (SELECT count(*) FROM messages WHERE campaign_id=c.id) total,
          (SELECT count(*) FROM messages WHERE campaign_id=c.id AND status='pending') pend,
          (SELECT count(*) FROM messages WHERE campaign_id=c.id AND status IN ('sent','delivered','read')) sent,
          (SELECT count(*) FROM messages WHERE campaign_id=c.id AND status IN ('delivered','read')) deliv,
          (SELECT count(*) FROM messages WHERE campaign_id=c.id AND status='read') rd,
          (SELECT count(*) FROM messages WHERE campaign_id=c.id AND status='failed') fail
          FROM campaigns c ORDER BY id DESC""").fetchall()
        nc = c.execute("SELECT count(*), sum(opted_out) FROM contacts").fetchone()
    t = "".join(f"<tr><td>{E(r['name'])}</td><td>{E(r['grp'])}</td><td>{r['status']}</td><td>{r['sent']}/{r['total']}</td><td>{r['deliv']}</td><td>{r['rd']}</td><td>{r['fail']}</td><td>{E(r['start_at'])}</td>"
                f"<td><form method=post action=/campaign/{r['id']}/toggle><button>{'إيقاف مؤقت' if r['status'] in ('running','scheduled') else 'تشغيل'}</button></form></td></tr>" for r in rows)
    return page(f"""<div class=card><div class=g><div><div class=n>{nc[0] or 0}</div>عميل</div><div><div class=n>{nc[1] or 0}</div>ألغوا الاشتراك</div><div><div class=n>{len(rows)}</div>حملة</div></div></div>
<div class=card><h3>الحملات</h3><table><tr><th>الاسم<th>المجموعة<th>الحالة<th>اتبعت<th>وصلت<th>اتقرت<th>فشلت<th>البداية<th></tr>{t}</table></div>""")

def contacts_page(msg=""):
    with db() as c:
        gs = c.execute("SELECT grp, count(*) n, sum(opted_out) o FROM contacts GROUP BY grp").fetchall()
        rows = c.execute("SELECT * FROM contacts ORDER BY added DESC LIMIT 100").fetchall()
    g = "".join(f"<tr><td>{E(x['grp'])}</td><td>{x['n']}</td><td>{x['o'] or 0}</td></tr>" for x in gs)
    r = "".join(f"<tr><td>{E(x['phone'])}</td><td>{E(x['name'])}</td><td>{E(x['grp'])}</td><td>{'ملغي' if x['opted_out'] else ''}</td></tr>" for x in rows)
    return page(f"""<div class=card><h3>رفع عملاء</h3>{msg}<form method=post action=/contacts>
<p>الصق الأرقام (كل سطر: رقم، اسم اختياري) أو اختار ملف CSV. الأرقام بالكود الدولي مثل 9665xxxxxxxx.</p>
<input type=file accept=".csv,.txt" onchange="let f=this.files[0],r=new FileReader();r.onload=()=>document.getElementById('d').value=r.result;r.readAsText(f)">
<textarea id=d name=data rows=8></textarea>مجموعة<input name=grp value="عملاء سابقين">
<label><input type=checkbox name=consent value=1 style="width:auto" required> أؤكد إن العملاء دول وافقوا يستقبلوا رسايل مني</label><br><br><button>رفع</button></form></div>
<div class=card><h3>المجموعات</h3><table><tr><th>المجموعة<th>العدد<th>ألغوا</tr>{g}</table></div>
<div class=card><h3>آخر 100</h3><table>{r}</table></div>""")

def new_page():
    with db() as c: gs = [x[0] for x in c.execute("SELECT DISTINCT grp FROM contacts")]
    opts = "".join(f"<option>{E(g)}</option>" for g in gs)
    ts = datetime.now().strftime("%Y-%m-%dT%H:%M")
    return page(f"""<div class=card><h3>حملة جديدة</h3><form method=post action=/new>اسم الحملة<input name=name required>
المجموعة<select name=grp>{opts}</select>
أسماء القوالب المعتمدة من ميتا (واحد في كل سطر، بيتبدلوا عشوائي)<textarea name=variants rows=4 required placeholder="offer_v1&#10;offer_v2"></textarea>
لغة القالب<input name=lang value=ar>بداية الإرسال<input type=datetime-local name=start value="{ts}">
أقل فاصل بين رسالتين (ثانية)<input name=mind type=number value=8>أقصى فاصل (ثانية)<input name=maxd type=number value=20>
الحد اليومي<input name=cap type=number value=250><button>جدولة</button></form>
<p>القوالب بتتعمل وتتعتمد من Meta Business Manager. أول رسالة لعميل لازم تبقى قالب معتمد.</p></div>""")

def replies_page():
    with db() as c: rows = c.execute("SELECT * FROM replies ORDER BY id DESC LIMIT 200").fetchall()
    return page("<div class=card><h3>الردود</h3><table>" + "".join(f"<tr><td>{E(r['ts'])}</td><td>{E(r['phone'])}</td><td>{E(r['body'])}</td></tr>" for r in rows) + "</table></div>")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, b, code=200, ct="text/html; charset=utf-8"):
        self.send_response(code); self.send_header("Content-Type", ct); self.end_headers(); self.wfile.write(b)
    def auth(self):
        if ("s=" + SESS) in self.headers.get("Cookie", ""): return True
        a = self.headers.get("Authorization", "")
        if a.startswith("Basic ") and base64.b64decode(a[6:]).decode().split(":", 1)[-1] == PASSWORD: return True
        self.redir("/login"); return False
    def form(self):
        n = int(self.headers.get("Content-Length", 0))
        return {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
    def redir(self, to="/"): self.send_response(303); self.send_header("Location", to); self.end_headers()
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/webhook":
            q = urllib.parse.parse_qs(u.query)
            if q.get("hub.verify_token", [""])[0] == VERIFY: return self.out(q.get("hub.challenge", [""])[0].encode(), ct="text/plain")
            return self.out(b"forbidden", 403)
        if u.path == "/login": return self.out((LOGIN % "").encode())
        if not self.auth(): return
        p = {"/": home, "/contacts": contacts_page, "/new": new_page, "/replies": replies_page}.get(u.path)
        self.out(p()) if p else self.out(b"404", 404)
    def do_POST(self):
        if self.path == "/webhook":
            n = int(self.headers.get("Content-Length", 0))
            try: data = json.loads(self.rfile.read(n))
            except Exception: return self.out(b"bad", 400)
            with db() as c:
                for e in data.get("entry", []):
                    for ch in e.get("changes", []):
                        v = ch.get("value", {})
                        for m in v.get("messages", []):
                            ph = m.get("from", ""); body = (m.get("text") or {}).get("body") or (m.get("button") or {}).get("text") or ""
                            c.execute("INSERT INTO replies(phone,body,ts) VALUES(?,?,?)", (ph, body, now()))
                            if body.strip().lower() in STOP_WORDS: c.execute("UPDATE contacts SET opted_out=1 WHERE phone=?", (ph,))
                        for s in v.get("statuses", []):
                            st = s.get("status")
                            if st in ("delivered", "read", "failed"):
                                c.execute("UPDATE messages SET status=? WHERE wa_id=? AND NOT (status='read' AND ?='delivered')", (st, s.get("id"), st))
            return self.out(b"ok", ct="text/plain")
        if self.path == "/login":
            f = self.form()
            if f.get("password", "").strip().lower() == PASSWORD.lower():
                self.send_response(303); self.send_header("Set-Cookie", "s=%s; Path=/; Max-Age=2592000; HttpOnly" % SESS)
                self.send_header("Location", "/"); self.end_headers(); return
            return self.out((LOGIN % "<p style=color:#c0392b>كلمة السر غلط</p>").encode())
        if not self.auth(): return
        f = self.form()
        if self.path == "/contacts":
            if not f.get("consent"): return self.out(contacts_page("<p class=warn>لازم تأكد الموافقة.</p>"))
            n = 0
            with db() as c:
                for line in f.get("data", "").splitlines():
                    parts = re.split(r"[,;\t]", line, 1)
                    ph = norm(parts[0])
                    if ph:
                        c.execute("INSERT OR IGNORE INTO contacts(phone,name,grp,added) VALUES(?,?,?,?)",
                                  (ph, parts[1].strip() if len(parts) > 1 else "", f.get("grp") or "عام", now())); n += 1
            return self.out(contacts_page(f"<p>تمت إضافة {n} رقم صالح.</p>"))
        if self.path == "/new":
            with db() as c:
                cur = c.execute("INSERT INTO campaigns(name,grp,variants,lang,start_at,min_delay,max_delay,daily_cap,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    (f["name"], f["grp"], f["variants"], f.get("lang", "ar"), f["start"].replace("T", " ") + ":00",
                     int(f["mind"]), max(int(f["mind"]), int(f["maxd"])), int(f["cap"]), now()))
                c.execute("INSERT OR IGNORE INTO messages(campaign_id,phone) SELECT ?,phone FROM contacts WHERE grp=? AND opted_out=0", (cur.lastrowid, f["grp"]))
            return self.redir()
        m = re.match(r"/campaign/(\d+)/toggle", self.path)
        if m:
            with db() as c:
                c.execute("UPDATE campaigns SET status=CASE WHEN status IN ('running','scheduled') THEN 'paused' ELSE 'scheduled' END WHERE id=?", (m.group(1),))
            return self.redir()
        self.out(b"404", 404)

if __name__ == "__main__":
    init()
    threading.Thread(target=worker, daemon=True).start()
    port = int(os.environ.get("PORT", 8080))
    print("Running on http://0.0.0.0:%d" % port)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
