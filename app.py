import os, time
from functools import wraps
from flask import Flask, request, render_template, session, redirect, abort, g
from werkzeug.security import generate_password_hash, check_password_hash

import db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "badal-do-koi-lamba-random-text")

with app.app_context():
    db.init_db()


# ---------- helpers ----------
def current_user():
    uname = session.get("user")
    if not uname:
        return None
    return db.get_user(uname)


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            return redirect("/")
        g.user = u
        return f(*args, **kwargs)
    return wrapper


def vip_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            return redirect("/")
        if not u["is_vip"]:
            return redirect("/dashboard")
        g.user = u
        return f(*args, **kwargs)
    return wrapper


def shadow_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            return redirect("/")
        if not (u["is_shadow_emperor"] or u["is_admin"]):   # admin ko sab kuch default unlocked
            return redirect("/dashboard")
        g.user = u
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            return redirect("/")
        if not u["is_admin"]:
            return redirect("/dashboard")
        g.user = u
        return f(*args, **kwargs)
    return wrapper


def page(title, note, items, qparam=None, qlabel=None, qvalue="", coming_soon=False):
    u = g.user
    return render_template("page.html", title=title, note=note, items=items,
                           name=u["username"], vip=u["is_vip"],
                           qparam=qparam, qlabel=qlabel, qvalue=qvalue, coming_soon=coming_soon)


TOGGLEABLE_TOOLS = ["osint", "breach", "dns", "ssl", "cve", "wayback", "github", "ai_chat", "stego", "tor", "subdomain"]


def tool_on(name):
    return db.get_setting("tool_" + name, "on") != "off"


# ---------- login / signup / logout ----------
@app.route("/")
def home():
    return render_template("login_1.html")


@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("name", "").strip()
    password = request.form.get("password", "")
    email = request.form.get("email", "").strip()

    if not username or not password:
        return redirect("/")

    user = db.get_user(username)
    if user is None:
        # ye naam pehli baar aaya -> naya account ban jata hai (signup)
        pwhash = generate_password_hash(password)
        user = db.create_user(username, pwhash, email or None)
        db.log_event(username, "account created")
    else:
        if not check_password_hash(user["password_hash"], password):
            return redirect("/")      # galat password
        if user["banned"]:
            return redirect("/?banned=1")

    session["user"] = user["username"]
    db.log_event(user["username"], "logged in")
    return redirect("/dashboard")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


# ---------- dashboard ----------
@app.route("/dashboard")
@login_required
def dashboard():
    u = g.user
    return render_template("dashboard.html", name=u["username"], vip=u["is_vip"], admin=u["is_admin"],
                           shadow=(u["is_shadow_emperor"] or u["is_admin"]), shadow_list=db.list_shadow_emperors())


# ---------- NORMAL PAGES ----------
@app.route("/profile")
@login_required
def profile():
    u = g.user
    status = "★ VIP" if u["is_vip"] else ("VIP pending (admin approve karega)" if u["vip_requested"] else "Standard")
    return page("PROFILE", "Aapka account", [
        ("username", u["username"]),
        ("email", u["email"] or "—"),
        ("account", status),
        ("role", "ADMIN" if u["is_admin"] else "Member"),
        ("joined", str(u["created_at"])[:16]),
    ])


@app.route("/files")
@login_required
def files():
    return render_template("files.html")


@app.route("/messages")
@login_required
def messages():
    logs = db.recent_logs(30)
    rows = [(l["username"] or "system", f'{l["text"]} · {str(l["created_at"])[:16]}') for l in logs]
    if not rows:
        rows = [("system", "abhi tak koi activity nahi")]
    return page("MESSAGES", "Website ki real activity log", rows)


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    u = g.user
    msg = None
    if request.method == "POST":
        action = request.form.get("action")

        if action == "password":
            cur_pw = request.form.get("current", "")
            new_pw = request.form.get("new", "")
            if not check_password_hash(u["password_hash"], cur_pw):
                msg = ("err", "Current password galat hai")
            elif len(new_pw) < 4:
                msg = ("err", "Naya password thoda lamba rakho")
            else:
                db.set_password(u["username"], generate_password_hash(new_pw))
                db.log_event(u["username"], "password changed")
                msg = ("ok", "Password badal diya")

        elif action == "username":
            new_name = request.form.get("new_username", "").strip()
            if not new_name:
                msg = ("err", "Naya username likho")
            elif db.get_user(new_name):
                msg = ("err", "Ye username pehle se liya hua hai")
            else:
                db.rename_user(u["username"], new_name)
                db.log_event(new_name, f'username changed from {u["username"]}')
                session["user"] = new_name
                msg = ("ok", f'Username "{new_name}" ho gaya — agli baar isi naam se login karna')

        elif action == "vip_request":
            if not u["is_vip"]:
                db.request_vip(u["username"])
                db.log_event(u["username"], "requested VIP access")
                msg = ("ok", "VIP request bhej di, admin approve karega")

        elif action == "email":
            new_email = request.form.get("new_email", "").strip()
            db.update_email(u["username"], new_email or None)
            db.log_event(u["username"], "email updated")
            msg = ("ok", "Email update ho gaya")

        u = db.get_user(session["user"])
        g.user = u

    return render_template("settings.html", user=u, msg=msg)


# ============================================================
# ★ VIP PAGES
# ============================================================

@app.route("/shadow-eye")
@shadow_required
def shadow_eye():
    return render_template("shadow_eye.html", logs=db.recent_logs(50))


@app.route("/vip/1")
@vip_required
def vip_metasploit():
    return page("METASPLOIT", "Apna Metasploit console/RPC yahan jodo (sirf apne authorized setup ke liye)",
                [("status", "placeholder — apna integration add karo")])


@app.route("/vip/4")
@vip_required
def vip_sherlock():
    return page("SHERLOCK (OSINT)", "Kisi bhi naam se accounts dhoondhne wala tool — ye maine jaan-bujh kar wire nahi kiya (wajah chat mein hai). Apna integration yahan add karo.",
                [("status", "placeholder — apna integration add karo")])


# ---- VIP 5: AI CHAT (OpenRouter — free account + free key chahiye, bina key kuch nahi hota) ----
@app.route("/vip/6")
@vip_required
def vip_yt_downloader():
    return page("YT DOWNLOADER", "yt-dlp wala video downloader — ye maine jaan-bujh kar wire nahi kiya (wajah chat mein hai). Apna integration yahan add karo.",
                [("status", "placeholder — apna integration add karo")])


@app.route("/vip/7")
@vip_required
def vip_stream_anywhere():
    return page("STREAM ANYWHERE", "Kahin ka bhi link daalkar video chalane wala player — ye maine jaan-bujh kar wire nahi kiya (wajah chat mein hai). Apna integration yahan add karo.",
                [("status", "placeholder — apna integration add karo")])


# ---- VIP 9: DNS RECORDS LOOKUP ----
@app.route("/vip/9")
@vip_required
def vip_dns():
    if not tool_on("dns"):
        return page("DNS RECORDS", "", [], coming_soon=True)
    domain = request.args.get("domain", "").strip()
    rows = []
    if domain:
        rows = [("checked domain", domain)]
        try:
            import dns.resolver
            for rtype in ("A", "MX", "TXT", "NS"):
                try:
                    ans = dns.resolver.resolve(domain, rtype, lifetime=6)
                    vals = ", ".join(str(r).strip('"') for r in ans)
                    rows.append((rtype, vals))
                except dns.resolver.NoAnswer:
                    rows.append((rtype, "—"))
                except Exception:
                    rows.append((rtype, "lookup failed"))
        except ImportError:
            rows.append(("error", "requirements.txt me dnspython add karo"))
    return page("DNS RECORDS", "Domain ke A/MX/TXT/NS records (free, no key)", rows,
                qparam="domain", qlabel="domain daalo (example.com)", qvalue=domain)


# ---- VIP 10: SSL CERTIFICATE CHECKER ----
@app.route("/vip/10")
@vip_required
def vip_ssl():
    if not tool_on("ssl"):
        return page("SSL CERTIFICATE", "", [], coming_soon=True)
    domain = request.args.get("domain", "").strip()
    rows = []
    if domain:
        rows = [("checked domain", domain)]
        try:
            import ssl, socket, datetime
            ctx = ssl.create_default_context()
            with socket.create_connection((domain, 443), timeout=6) as sock:
                with ctx.wrap_socket(sock, server_hostname=domain) as s:
                    cert = s.getpeercert()
            issuer = dict(x[0] for x in cert.get("issuer", []))
            expires = datetime.datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
            days_left = (expires - datetime.datetime.utcnow()).days
            rows.append(("issuer", issuer.get("organizationName") or issuer.get("commonName", "?")))
            rows.append(("valid from", cert.get("notBefore")))
            rows.append(("expires", cert.get("notAfter")))
            rows.append(("days left", str(days_left)))
        except Exception:
            rows.append(("error", "connect nahi ho paya ya cert nahi mila"))
    return page("SSL CERTIFICATE", "HTTPS certificate ki details (free, no key)", rows,
                qparam="domain", qlabel="domain daalo (example.com)", qvalue=domain)


# ---- VIP 11: CVE / VULNERABILITY LOOKUP (NVD — free, no key) ----
@app.route("/vip/11")
@vip_required
def vip_cve():
    if not tool_on("cve"):
        return page("CVE LOOKUP", "", [], coming_soon=True)
    q = request.args.get("domain", "").strip()
    rows = []
    if q:
        rows = [("searched", q)]
        try:
            import requests
            param = "cveId" if q.upper().startswith("CVE-") else "keywordSearch"
            r = requests.get(
                "https://services.nvd.nist.gov/rest/json/cves/2.0",
                params={param: q, "resultsPerPage": 5}, timeout=10,
            )
            data = r.json()
            vulns = data.get("vulnerabilities", [])
            if not vulns:
                rows.append(("result", "kuch nahi mila"))
            for v in vulns:
                cve = v.get("cve", {})
                cid = cve.get("id", "?")
                desc = next((d["value"] for d in cve.get("descriptions", []) if d.get("lang") == "en"), "")[:140]
                rows.append((cid, desc))
        except Exception:
            rows.append(("error", "NVD se data nahi mila, dobara try karo"))
    return page("CVE LOOKUP", "NIST NVD ka free vulnerability database (keyword ya CVE-ID)", rows,
                qparam="domain", qlabel="keyword ya CVE-ID daalo (openssl / CVE-2021-44228)", qvalue=q)


# ---- VIP 12: WAYBACK MACHINE CHECKER ----
@app.route("/vip/12")
@vip_required
def vip_wayback():
    if not tool_on("wayback"):
        return page("WAYBACK MACHINE", "", [], coming_soon=True)
    domain = request.args.get("domain", "").strip()
    rows = []
    if domain:
        rows = [("checked", domain)]
        try:
            import requests
            r = requests.get("http://archive.org/wayback/available", params={"url": domain}, timeout=8)
            snap = r.json().get("archived_snapshots", {}).get("closest")
            if snap:
                rows.append(("snapshot mila", "haan"))
                rows.append(("date", snap.get("timestamp", "?")))
                rows.append(("link", snap.get("url", "?")))
            else:
                rows.append(("result", "archive.org par koi snapshot nahi mila"))
        except Exception:
            rows.append(("error", "archive.org se data nahi mila, dobara try karo"))
    return page("WAYBACK MACHINE", "Domain archive.org par kab-kab save hua (free, no key)", rows,
                qparam="domain", qlabel="domain daalo (example.com)", qvalue=domain)


# ---- VIP 13: GITHUB PUBLIC PROFILE LOOKUP ----
@app.route("/vip/14")
@shadow_required
def vip_stego():
    if not tool_on("stego"):
        return page("STEGANOGRAPHY VAULT", "", [], coming_soon=True)
    return render_template("stego.html")


@app.route("/vip/15")
@shadow_required
def vip_tor_checker():
    if not tool_on("tor"):
        return page("TOR ONION CHECKER", "", [], coming_soon=True)
    link = request.args.get("domain", "").strip()
    rows = []
    if link:
        onion = link.replace("http://", "").replace("https://", "").strip("/")
        rows = [("checked", onion)]
        try:
            import requests
            r = requests.get(f"https://{onion}.ly", timeout=12)
            if r.status_code < 400:
                rows.append(("status", "zinda lag raha hai (reachable)"))
                title = _re.search(r"<title>(.*?)</title>", r.text, _re.I)
                if title:
                    rows.append(("page title", title.group(1)[:100]))
            else:
                rows.append(("status", f"gateway ne {r.status_code} diya — down ho sakta hai"))
        except Exception:
            rows.append(("status", "reach nahi ho paya — dead ho sakta hai ya gateway hi down hai"))
        rows.append(("note", "onion.ly jaise free gateway unreliable hote hain, 100% sahi guarantee nahi"))
    return page("TOR ONION CHECKER", "Koi bhi .onion link daalo (free Tor2Web gateway se check hota hai, kabhi-kabhi gateway khud down hota hai)", rows,
                qparam="domain", qlabel="xxxxxxxx.onion", qvalue=link)


@app.route("/vip/16")
@shadow_required
def vip_subdomain_recon():
    if not tool_on("subdomain"):
        return page("SUBDOMAIN RECON", "", [], coming_soon=True)
    domain = request.args.get("domain", "").strip()
    rows = []
    if domain:
        rows = [("checked domain", domain)]
        try:
            import requests
            r = requests.get(f"https://crt.sh/?q=%25.{domain}&output=json", timeout=15)
            names = set()
            for entry in r.json():
                for n in entry.get("name_value", "").split("\n"):
                    if domain in n and "*" not in n:
                        names.add(n.strip())
            names = sorted(names)[:40]
            if names:
                for n in names:
                    rows.append(("found", n))
            else:
                rows.append(("result", "koi subdomain nahi mila"))
        except Exception:
            rows.append(("error", "crt.sh se data nahi mila, dobara try karo"))
    return page("SUBDOMAIN RECON", "crt.sh (free certificate transparency logs) se subdomains dhoondhta hai", rows,
                qparam="domain", qlabel="domain daalo (example.com)", qvalue=domain)


@app.route("/vip/13")
@vip_required
def vip_github():
    if not tool_on("github"):
        return page("GITHUB LOOKUP", "", [], coming_soon=True)
    uname = request.args.get("domain", "").strip()
    rows = []
    if uname:
        rows = [("checked username", uname)]
        try:
            import requests
            r = requests.get(f"https://api.github.com/users/{uname}", timeout=8)
            if r.status_code == 404:
                rows.append(("result", "ye GitHub username exist nahi karta"))
            else:
                d = r.json()
                rows.append(("name", d.get("name") or "—"))
                rows.append(("bio", d.get("bio") or "—"))
                rows.append(("public repos", d.get("public_repos")))
                rows.append(("followers", d.get("followers")))
                rows.append(("following", d.get("following")))
                rows.append(("joined", (d.get("created_at") or "")[:10]))
        except Exception:
            rows.append(("error", "GitHub se data nahi mila, dobara try karo"))
    return page("GITHUB LOOKUP", "Kisi bhi GitHub username ki public profile (free, no key)", rows,
                qparam="domain", qlabel="GitHub username daalo", qvalue=uname)


from countries import COUNTRIES


def wb_latest(iso3, indicator):
    """Latest non-null (value, year) from a free World Bank indicator. None if unavailable."""
    import requests
    r = requests.get(
        f"https://api.worldbank.org/v2/country/{iso3}/indicator/{indicator}",
        params={"format": "json", "per_page": 20}, timeout=8,
    )
    data = r.json()
    if len(data) < 2 or not data[1]:
        return None
    for row in data[1]:
        if row.get("value") is not None:
            return row["value"], row["date"]
    return None


@app.route("/vip/8")
@vip_required
def vip_threat_detector():
    sel = request.args.get("c", "IND")
    error = None
    try:
        pop_row = wb_latest(sel, "SP.POP.TOTL")
        crime_row = wb_latest(sel, "VC.IHR.PSRC.P5")
        acc_row = wb_latest(sel, "SH.STA.TRAF.P5")
        if not (pop_row and crime_row and acc_row):
            error = "Is country ka data abhi available nahi hai"
            return render_template("threat.html", countries=COUNTRIES, sel=sel, error=error)
        pop, _ = pop_row
        crime_rate, year = crime_row
        acc_rate, year2 = acc_row
        return render_template(
            "threat.html", countries=COUNTRIES, sel=sel, error=None,
            crime_total=round(crime_rate * pop / 100000),
            crime_rate=crime_rate, year=year,
            acc_total=round(acc_rate * pop / 100000),
            acc_rate=acc_rate, year2=year2,
        )
    except Exception:
        error = "World Bank se data nahi mila, dobara try karo"
        return render_template("threat.html", countries=COUNTRIES, sel=sel, error=error)


# ---- AI CHAT — multiple free providers, sab OpenAI-compatible format mein ----
# Har provider ko free account bana ke apni key honi chahiye. Agar kisi ka
# ENV_VAR set nahi hai, wo provider list mein nahi dikhega.
AI_PROVIDERS = {
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "model_env": "OPENROUTER_MODEL",
        "default_model": "openrouter/free",   # khud best free model chunta hai
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-3.5-flash",   # purana ho jaye to ai.google.dev par naya naam dekho
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "model_env": "GROQ_MODEL",
        "default_model": "llama-3.3-70b-versatile",  # purana ho jaye to console.groq.com/docs/models dekho
    },
    "mistral": {
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "key_env": "MISTRAL_API_KEY",
        "model_env": "MISTRAL_MODEL",
        "default_model": "mistral-small-latest",
    },
}


def available_providers():
    """Jin providers ki key Render par set hai, sirf wahi list hote hain."""
    out = []
    for pid, p in AI_PROVIDERS.items():
        if os.environ.get(p["key_env"]):
            out.append({"id": pid, "label": p["label"]})
    return out


@app.route("/vip/5")
@vip_required
def vip_ai_chat():
    if not tool_on("ai_chat"):
        return page("AI CHAT", "", [], coming_soon=True)
    return render_template("ai_chat.html", providers=available_providers())


@app.route("/api/ai_chat", methods=["POST"])
@vip_required
def api_ai_chat():
    if not tool_on("ai_chat"):
        return {"error": "Ye tool abhi admin ne band kar rakha hai"}, 400
    body = request.json or {}
    history = body.get("messages", [])
    pid = body.get("provider", "")
    p = AI_PROVIDERS.get(pid)
    if not p:
        return {"error": "provider chuno"}, 400
    key = os.environ.get(p["key_env"])
    if not key:
        return {"error": f'{p["key_env"]} set nahi hai (Render → Environment)'}, 400
    if not history:
        return {"error": "message khali hai"}, 400
    model = os.environ.get(p["model_env"], p["default_model"])
    try:
        import requests
        r = requests.post(
            f'{p["base_url"]}/chat/completions',
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": history},
            timeout=25,
        )
        data = r.json()
        if "choices" not in data:
            return {"error": data.get("error", {}).get("message", "AI se jawab nahi mila")}, 502
        return {"reply": data["choices"][0]["message"]["content"]}
    except Exception:
        return {"error": "network error, dobara try karo"}, 502


import re as _re
_IP_RE = _re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


@app.route("/vip/2")
@vip_required
def vip_osint():
    if not tool_on("osint"):
        return page("OSINT TOOL", "", [], coming_soon=True)

    q = request.args.get("domain", "").strip()
    rows = []
    if q and _IP_RE.match(q):
        rows = [("checked ip", q)]
        try:
            import requests
            r = requests.get(f"http://ip-api.com/json/{q}", timeout=8).json()
            if r.get("status") == "success":
                rows += [("country", r.get("country")), ("city", r.get("city")), ("isp", r.get("isp"))]
            else:
                rows.append(("error", r.get("message", "lookup failed")))
        except ImportError:
            rows.append(("error", "requirements.txt me requests add karo"))
        except Exception:
            rows.append(("error", "network/lookup failed, dobara try karo"))
    elif q:
        rows = [("checked domain", q)]
        try:
            import whois
            w = whois.whois(q)
            rows.append(("registrar", str(w.registrar)))
            rows.append(("created", str(w.creation_date)))
            rows.append(("expires", str(w.expiration_date)))
        except ImportError:
            rows.append(("error", "requirements.txt me python-whois add karo"))
        except Exception:
            rows.append(("error", "lookup failed, domain check karo"))
    return page("OSINT TOOL", "Domain WHOIS ya IP geolocation lookup", rows,
                qparam="domain", qlabel="domain ya IP daalo (example.com ya 8.8.8.8)", qvalue=q)


@app.route("/vip/3")
@vip_required
def vip_breach_check():
    if not tool_on("breach"):
        return page("DATA BREACH CHECK", "", [], coming_soon=True)

    email = request.args.get("email", "").strip()
    rows = []
    if email:
        rows = [("checked email", email)]
        try:
            import requests
            r = requests.get(f"https://api.xposedornot.com/v1/check-email/{email}", timeout=8)
            data = r.json()
            breaches = [b[0] for b in data.get("breaches", []) if b]
            rows.append(("breaches found", ", ".join(breaches) if breaches else "none"))
        except ImportError:
            rows.append(("error", "requirements.txt me requests add karo"))
        except Exception:
            rows.append(("error", "network/lookup failed, dobara try karo"))
    return page("DATA BREACH CHECK", "XposedOrNot ka free API (koi key nahi chahiye)", rows,
                qparam="email", qlabel="email daalo (someone@example.com)", qvalue=email)


# ============================================================
# 📈 PAPER TRADING — virtual money, real live crypto prices
# ============================================================
COINS = [("bitcoin", "BTC"), ("ethereum", "ETH"), ("solana", "SOL"),
         ("dogecoin", "DOGE"), ("cardano", "ADA"), ("ripple", "XRP")]


def fetch_prices():
    ids = ",".join(c[0] for c in COINS)
    try:
        import requests
        r = requests.get(f"https://api.coingecko.com/api/v3/simple/price?ids={ids}&vs_currencies=usd", timeout=8)
        data = r.json()
        return {sym: data.get(cid, {}).get("usd") for cid, sym in COINS}
    except Exception:
        return {sym: None for cid, sym in COINS}


def fetch_history(coin_id):
    """Last 24h price points for the radar chart: [[timestamp_ms, price], ...]"""
    try:
        import requests
        r = requests.get(
            f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=1",
            timeout=8,
        )
        return r.json().get("prices", [])
    except Exception:
        return []


@app.route("/trade", methods=["GET", "POST"])
@login_required
def trade():
    u = g.user
    msg = None
    prices = fetch_prices()

    if request.method == "POST":
        symbol = request.form.get("symbol", "").upper()
        side = request.form.get("side")
        price = prices.get(symbol)
        try:
            qty = float(request.form.get("qty", "0"))
        except ValueError:
            qty = 0

        if price is None:
            msg = ("err", "Price abhi load nahi ho payi, dobara try karo")
        elif qty <= 0:
            msg = ("err", "Sahi quantity daalo")
        elif side == "buy":
            ok, text = db.buy_asset(u["username"], symbol, qty, price)
            msg = ("ok" if ok else "err", text)
            if ok:
                db.log_event(u["username"], f"bought {qty} {symbol} @ {price}")
        elif side == "sell":
            ok, text = db.sell_asset(u["username"], symbol, qty, price)
            msg = ("ok" if ok else "err", text)
            if ok:
                db.log_event(u["username"], f"sold {qty} {symbol} @ {price}")

        u = db.get_user(u["username"])
        g.user = u

    holdings = db.get_holdings(u["username"])
    for h in holdings:
        h["price"] = prices.get(h["symbol"])
        h["value"] = (h["price"] or 0) * float(h["qty"])
        h["pnl"] = h["value"] - float(h["qty"]) * float(h["avg_price"])

    trades = db.get_trades(u["username"], 15)
    chart_coin = request.args.get("chart", "bitcoin")
    if chart_coin not in [c[0] for c in COINS]:
        chart_coin = "bitcoin"
    history = fetch_history(chart_coin)
    return render_template("trade.html", user=u, coins=COINS, prices=prices,
                           holdings=holdings, trades=trades, msg=msg,
                           history=history, chart_coin=chart_coin)


# ============================================================
# ⚙ ADMIN PANEL — sirf is_admin=True ke liye
# ============================================================
@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_panel():
    msg = None
    if request.method == "POST":
        action = request.form.get("action")
        target = request.form.get("username", "")

        if action == "approve_vip":
            db.set_vip(target, True)
            db.log_event(target, "VIP approved by admin")
            msg = ("ok", f"{target} ko VIP mil gaya")
        elif action == "deny_vip":
            db.set_vip(target, False)
            db.log_event(target, "VIP request denied by admin")
            msg = ("ok", f"{target} ki VIP request hata di")
        elif action == "revoke_vip":
            db.set_vip(target, False)
            db.log_event(target, "VIP revoked by admin")
            msg = ("ok", f"{target} ki VIP hata di")
        elif action == "toggle_tool":
            tool = request.form.get("tool")
            newv = "off" if tool_on(tool) else "on"
            db.set_setting("tool_" + tool, newv)
            msg = ("ok", f"{tool} ab {newv}")

        elif action == "ban":
            db.set_banned(target, True)
            db.log_event(target, "banned by admin")
            msg = ("ok", f"{target} ban ho gaya")

        elif action == "unban":
            db.set_banned(target, False)
            db.log_event(target, "unbanned by admin")
            msg = ("ok", f"{target} ka ban hata diya")

        elif action == "set_balance":
            try:
                amount = float(request.form.get("amount", "0"))
                db.set_balance(target, amount)
                db.log_event(target, f"balance set to {amount} by admin")
                msg = ("ok", f"{target} ka balance {amount} ho gaya")
            except ValueError:
                msg = ("err", "Sahi number daalo")

        elif action == "grant_shadow":
            ok, text = db.set_shadow_emperor(target, True)
            if ok:
                db.log_event(target, "made SHADOW EMPEROR by admin")
                msg = ("ok", f"{target} ab SHADOW EMPEROR hai")
            else:
                msg = ("err", text)

        elif action == "revoke_shadow":
            db.set_shadow_emperor(target, False)
            db.log_event(target, "SHADOW EMPEROR revoked by admin")
            msg = ("ok", f"{target} se SHADOW EMPEROR hata diya")

    users = db.list_users()
    tools = {t: tool_on(t) for t in TOGGLEABLE_TOOLS}
    shadow_count = db.count_shadow_emperors()
    return render_template("admin.html", users=users, tools=tools, msg=msg,
                           shadow_count=shadow_count, shadow_max=db.SHADOW_EMPEROR_MAX)
