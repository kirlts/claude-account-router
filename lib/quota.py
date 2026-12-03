"""Quota watch: how close the shared services are to their limits, and what a session may do about it.

Measures Resend (sends this month against 50,000, and the sending rate per second) and Supabase prod and dev (client connections over
max_connections). Writes ~/.cache/okos/cuotas/estado.json atomically. Crossing 50, 80 or 95 %
upward notifies once per threshold and window. From 80 %, `claude-account-hooks` refuses the
commands that send test mail (patterns in cuotas-correo-patrones.txt) and the state carries the
flag `captura_pruebas` for the capture mode of test spaces.

Everything here fails open: a missing or stale state never blocks anything. No token is printed
or stored. Simulation: CUOTAS_SIMULADO=<json file>, which also keeps every notification inside
the state directory unless a fake destination is injected (CUOTAS_NOTIFY_CMD, CUOTAS_MAIL_CMD).
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
THRESHOLDS = (50, 80, 95)
STALE_SECONDS = 20 * 60
RESEND_MONTH = 50000  # Pro plan; beyond it each extra 1000 costs money
RATE_ALERT, RATE_WINDOW = 7, 300  # sends per second, sustained, over the last 5 minutes
PROJECTS = {"prod": "xgdotghvpryuxtoijakn", "dev": "zntaekucsslauvdidjek"}
LABELS = {
    "resend_mes": "Resend, envíos del mes",
    "resend_ritmo": "Resend, ritmo de envíos",
    "supabase_prod_conexiones": "Supabase producción, conexiones",
    "supabase_dev_conexiones": "Supabase desarrollo, conexiones",
}
# window kind per resource: the day and the month reset on their own; connections are continuous.
WINDOW = {"resend_mes": "mes"}
# Lowest threshold that sends mail, per resource (0 = every threshold). Supabase connections
# oscillate around 50 % in normal use: from 50 % they only raise the desktop notice.
MAIL_MIN_LEVEL = {"supabase_prod_conexiones": 80, "supabase_dev_conexiones": 80}
MAIL_TZ = "America/Santiago"  # a mail day is a calendar day in Santiago
LIMITS = {"resend_mes": RESEND_MONTH, "supabase_prod_conexiones": 90, "supabase_dev_conexiones": 60}

DEFAULT_PATTERNS = r"""# Commands that send mail, one regular expression per line (case-insensitive, matched on the
# command text). A line starting with # is a comment. Only commands that are not purely reads
# (cat, grep, ls...) are refused, so naming a script in a grep never trips this.
(^|[\s/])ficha-correo\.py
(^|[\s/])enviar-correo\.py
(^|[\s/])spam\.py
/E/mail\.py
(?s)(?=.*curl)(?=.*api\.resend\.com/emails)(?=.*(-X\s*POST|--request\s*POST|\s-d\s|--data|--json))
(?s)(?=.*resend\.com/emails)(?=.*method\s*=\s*['"]POST)
inviteUserByEmail
/auth/v1/(invite|otp|magiclink|recover)
signInWithOtp
(^|[\s/])(enviar|send)[-_](plantillas?|templates?)([-_.\s]|$)
(^|[\s/])(invitar|invite)[-_](prueba|test)
"""


def paths():
    base = os.environ.get("CUOTAS_DIR") or os.path.join(HOME, ".cache", "okos", "cuotas")
    return {
        "dir": base,
        "estado": os.path.join(base, "estado.json"),
        "avisos": os.path.join(base, "avisos.json"),
        "spool": os.path.join(base, "notificaciones-simuladas.log"),
        "apagado": os.environ.get("CUOTAS_APAGADO") or os.path.join(CONFIG, "no-cuotas"),
        "patrones": os.environ.get("CUOTAS_PATRONES") or os.path.join(CONFIG, "cuotas-correo-patrones.txt"),
        "correo": os.environ.get("CUOTAS_CORREO_ARCHIVO") or os.path.join(HOME, ".config", "okos", "cuotas-correo.txt"),
    }


def now_ts():
    return float(os.environ.get("CUOTAS_AHORA") or time.time())


def level(pct):
    n = 0
    for t in THRESHOLDS:
        if pct is not None and pct >= t:
            n = t
    return n


def atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- measurement

def _get(url, token, extra=None, data=None, timeout=30):
    headers = {"Authorization": "Bearer " + token, "User-Agent": "kb-okos"}
    headers.update(extra or {})
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _token(name):
    with open(os.path.join(HOME, ".claude", name)) as fh:
        return fh.read().strip()


def _parse_ts(text):
    t = text.replace(" ", "T", 1)
    if t.endswith("+00"):
        t += ":00"
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(timezone.utc)


def rate_of(per_second):
    """Peak sends per second in the window, and whether it was sustained: two consecutive
    seconds above RATE_ALERT."""
    peak = max(per_second.values() or [0])
    sustained = any(per_second.get(s, 0) > RATE_ALERT and per_second.get(s + 1, 0) > RATE_ALERT for s in per_second)
    return {"maximo_por_segundo": peak, "sostenido": sustained}


def measure_resend(now):
    """Counts the account's sends, newest first, back to the start of the month (UTC)."""
    token = _token("resend-ro-token")
    t = datetime.fromtimestamp(now, timezone.utc)
    day0 = t.replace(hour=0, minute=0, second=0, microsecond=0)
    month0 = day0.replace(day=1)
    day = month = pages = 0
    recent = {}
    after, partial = None, False
    while True:
        url = "https://api.resend.com/emails?limit=100" + ("&after=" + after if after else "")
        page = _get(url, token)
        pages += 1
        rows = page.get("data") or []
        done = not rows
        for row in rows:
            created = _parse_ts(row["created_at"])
            if created < month0:
                done = True
                break
            month += 1
            if created >= day0:
                day += 1
            if now - created.timestamp() <= RATE_WINDOW:
                sec = int(created.timestamp())
                recent[sec] = recent.get(sec, 0) + 1
        if done or not page.get("has_more"):
            break
        if pages >= 60:
            partial = True
            break
        after = rows[-1]["id"]
        time.sleep(0.2)  # the API allows 10 requests per second
    return {"dia": day, "mes": month, "ritmo": rate_of(recent), "parcial": partial, "paginas": pages,
            "ventana_dia": day0.strftime("%Y-%m-%d"), "ventana_mes": month0.strftime("%Y-%m")}


def measure_supabase(ref):
    token = _token("watchdog-supabase-token")
    base = "https://api.supabase.com/v1/projects/" + ref
    sql = ("select count(*) filter (where backend_type='client backend') as usadas, "
           "current_setting('max_connections')::int as maximo, pg_database_size(current_database()) as bytes "
           "from pg_stat_activity")
    row = _get(base + "/database/query", token, {"Content-Type": "application/json"},
               json.dumps({"query": sql}).encode())[0]
    out = {"usadas": int(row["usadas"]), "maximo": int(row["maximo"]), "bytes_base": int(row["bytes"])}
    try:
        counts = _get(base + "/analytics/endpoints/usage.api-counts?interval=1day", token)["result"]
        out["solicitudes_24h"] = sum(int(x.get("total_rest_requests", 0)) + int(x.get("total_auth_requests", 0))
                                     + int(x.get("total_realtime_requests", 0)) + int(x.get("total_storage_requests", 0))
                                     for x in counts)
    except Exception:
        pass
    try:
        health = _get(base + "/health?services=auth&services=db&services=rest&services=realtime", token)
        out["servicios_sanos"] = all(s.get("healthy") for s in health)
    except Exception:
        pass
    return out


def resource(used, limit, **extra):
    d = {"usado": used, "limite": limit, "pct": round(100.0 * used / limit, 1)}
    d.update(extra)
    d["umbral"] = level(d["pct"])
    return d


def collect(now):
    """Returns (resources, info, errors, windows, rate). A resource that cannot be measured is left out."""
    sim = os.environ.get("CUOTAS_SIMULADO")
    resources, info, errors, windows = {}, {}, {}, {}
    rate = {}
    if sim:
        data = read_json(sim, {})
        for key, value in (data.get("recursos") or data).items():
            if key == "resend_ritmo":
                rate[key] = {"maximo_por_segundo": float(value), "sostenido": float(value) > RATE_ALERT}
                continue
            if key not in LABELS:
                continue
            if isinstance(value, dict):
                resources[key] = resource(value["usado"], value["limite"])
            else:
                resources[key] = resource(float(value) * LIMITS[key] / 100.0, LIMITS[key])
            windows[key] = (data.get("ventanas") or {}).get(key) or ("continuo" if key not in WINDOW else "sim")
        return resources, {}, {}, windows, rate
    try:
        r = measure_resend(now)
        resources["resend_mes"] = resource(r["mes"], RESEND_MONTH, parcial=r["parcial"])
        windows["resend_mes"] = r["ventana_mes"]
        rate["resend_ritmo"] = r["ritmo"]
        info["resend"] = {"envios_del_dia": r["dia"], "paginas_leidas": r["paginas"]}
    except Exception as exc:
        errors["resend"] = type(exc).__name__ + ": " + str(exc)[:120]
    for name, ref in PROJECTS.items():
        key = "supabase_%s_conexiones" % name
        try:
            s = measure_supabase(ref)
            resources[key] = resource(s["usadas"], s["maximo"])
            windows[key] = "continuo"
            info["supabase_" + name] = {k: v for k, v in s.items() if k not in ("usadas", "maximo")}
        except Exception as exc:
            errors["supabase_" + name] = type(exc).__name__ + ": " + str(exc)[:120]
    return resources, info, errors, windows, rate


# ---------------------------------------------------------------- transitions

def transitions(resources, windows, memory):
    """Thresholds crossed upward and not yet notified in their window. Updates memory.

    Memory per resource: {"ventana", "nivel", "correo"}. A new window starts at 0. A continuous resource
    (connections) re-arms when it falls 5 points under the threshold it had notified. "correo"
    maps a threshold to the Santiago day of the last mail sent for it; it survives re-arming and
    windows, and a memory without it (older state) means no mail sent."""
    crossed = []
    for key, r in resources.items():
        win = windows.get(key, "continuo")
        m = memory.get(key) or {}
        prev = m.get("nivel", 0) if m.get("ventana") == win else 0
        now_level = r["umbral"]
        if win == "continuo" and prev:
            prev = min(prev, level(r["pct"] + 5))
        if now_level > prev:
            crossed.append((key, now_level))
            prev = now_level
        memory[key] = {"ventana": win, "nivel": prev, "correo": _mail_days(m)}
    return crossed


# ---------------------------------------------------------------- notification

def _split(env_name):
    value = os.environ.get(env_name)
    return shlex.split(value) if value else None


def notify_desktop(title, body, urgent):
    p = paths()
    cmd = _split("CUOTAS_NOTIFY_CMD")
    if cmd:
        subprocess.run(cmd + [title, body], timeout=15, check=False)
    elif os.environ.get("CUOTAS_SIMULADO"):
        _spool(p, "escritorio", title, body)
    else:
        subprocess.run(["notify-send", "-a", "Vigía de cuotas", "-u", "critical" if urgent else "normal", title, body],
                       timeout=15, check=False)


def send_mail(subject, body):
    p = paths()
    cmd = _split("CUOTAS_MAIL_CMD")
    if cmd:
        subprocess.run(cmd + [subject, body], timeout=30, check=False)
        return "inyectado"
    if os.environ.get("CUOTAS_SIMULADO"):
        _spool(p, "correo", subject, body)
        return "simulado"
    try:
        with open(p["correo"]) as fh:
            to = fh.read().strip()
    except OSError:
        return "sin destinatario (falta %s)" % p["correo"]
    if not to:
        return "sin destinatario"
    payload = json.dumps({"from": "Vigía de cuotas <vigia@entrada.okostec.ai>", "to": [to],
                          "subject": subject, "text": body}).encode()
    _get("https://api.resend.com/emails", _token("resend-ro-token"), {"Content-Type": "application/json"}, payload)
    return "enviado"


def _spool(p, kind, title, body):
    os.makedirs(p["dir"], exist_ok=True)
    with open(p["spool"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"tipo": kind, "titulo": title, "texto": body}, ensure_ascii=False) + "\n")


def message(key, r, lvl):
    return ("%s al %s %% (%s de %s): cruzó el umbral de %d %%." % (
        LABELS[key], _p(r["pct"]), _n(r["usado"]), _n(r["limite"]), lvl))


def _p(x):
    return (str(int(x)) if float(x).is_integer() else str(x)).replace(".", ",")


def _n(x):
    return str(int(x)) if float(x).is_integer() else str(x)


def mail_day(now):
    return datetime.fromtimestamp(now, ZoneInfo(MAIL_TZ)).strftime("%Y-%m-%d")


def _mail_days(m):
    """The {threshold: day} map of a resource memory; tolerates a missing or malformed field."""
    raw = m.get("correo")
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, str)}


def notify(crossed, resources, memory=None, now=None):
    """One desktop notice per crossing. Mail only from MAIL_MIN_LEVEL of the resource, and only while
    Resend is under 80 % (mail spends quota),
    and once per (resource, threshold) per Santiago
    day: the day of the last mail is kept in memory, so a metric that oscillates around a
    threshold does not mail again the same day. A higher threshold has its own mail."""
    memory = {} if memory is None else memory
    today = mail_day(now_ts() if now is None else now)
    resend_pct = resources["resend_mes"]["pct"] if "resend_mes" in resources else 0
    log = []
    for key, lvl in crossed:
        text = message(key, resources[key], lvl)
        notify_desktop("Cuota de servicio al %d %%" % lvl, text, lvl >= 95)
        days = memory.setdefault(key, {}).setdefault("correo", {})
        if lvl < MAIL_MIN_LEVEL.get(key, 0):
            log.append((key, lvl, "sin correo (correo desde %d %%)" % MAIL_MIN_LEVEL[key]))
        elif resend_pct >= 80:
            log.append((key, lvl, "sin correo (Resend sobre 80 %)"))
        elif days.get(str(lvl)) == today:
            log.append((key, lvl, "sin correo (ya enviado hoy)"))
        else:
            sent = send_mail("Cuota de servicio al %d %%: %s" % (lvl, LABELS[key]), text)
            if sent in ("enviado", "inyectado", "simulado"):
                days[str(lvl)] = today  # MARK:last-mail-day
            log.append((key, lvl, "correo " + sent))
    return log


def rate_notice(rate, memory, now):
    """Desktop notice when the sending rate is sustained above RATE_ALERT; once per episode,
    re-armed when it stops. No mail: the rate alert is about spending and pace, not quota."""
    if not rate:
        return []
    m = memory.get("resend_ritmo") or {}
    if rate["sostenido"] and not m.get("activo"):
        memory["resend_ritmo"] = {"activo": True}
        text = "Resend envía hasta %s por segundo, sostenido (alerta sobre %d/s, límite de la API 10/s)." % (
            _p(rate["maximo_por_segundo"]), RATE_ALERT)
        notify_desktop("Ritmo de envíos alto", text, False)
        return [("resend_ritmo", RATE_ALERT, "escritorio")]
    if not rate["sostenido"] and m.get("activo"):
        memory["resend_ritmo"] = {"activo": False}
    return []


# ---------------------------------------------------------------- state

def build_state(resources, info, errors, now, rate=None):
    over = [(k, r["umbral"]) for k, r in resources.items() if r["umbral"] >= 80]
    return {
        "medido": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "medido_ts": now,
        "simulado": bool(os.environ.get("CUOTAS_SIMULADO")),
        "recursos": resources,
        "captura_pruebas": bool(over),
        "sobre_80": [{"recurso": k, "umbral": u, "pct": resources[k]["pct"]} for k, u in over],
        "ritmo": (rate or {}).get("resend_ritmo"),
        "info": info,
        "errores": errors,
        "sin_limite_medible": ["supabase: solicitudes de API (el plan no fija tope)", "resend: tope diario (el plan Pro no lo tiene)", "supabase: disco y CPU (la API de gestión del token no los expone)"],
    }


def run_once():
    p = paths()
    if os.path.exists(p["apagado"]):
        return {"apagado": True}
    now = now_ts()
    resources, info, errors, windows, rate = collect(now)
    memory = read_json(p["avisos"], {})
    if not resources:  # nothing measured: keep the last state untouched, and say why
        old = read_json(p["estado"], {})
        old["errores"] = errors
        old["ultimo_intento"] = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        atomic_write(p["estado"], old)
        return {"medido": 0, "errores": errors}
    crossed = transitions(resources, windows, memory)
    state = build_state(resources, info, errors, now, rate)
    atomic_write(p["estado"], state)  # the state first: a failed notification must not hide it
    state["_avisos"] = notify(crossed, resources, memory, now) if crossed else []
    state["_avisos"] += rate_notice(state.get("ritmo"), memory, now)
    atomic_write(p["avisos"], memory)
    return state


# ---------------------------------------------------------------- what sessions see

def load_state():
    """The state when it is usable (exists, fresh, not switched off); otherwise None."""
    p = paths()
    if os.path.exists(p["apagado"]) or os.environ.get("CUOTAS_GUARD") == "0":
        return None
    s = read_json(p["estado"], None)
    if not isinstance(s, dict) or not isinstance(s.get("recursos"), dict):
        return None
    try:
        if now_ts() - float(s["medido_ts"]) > STALE_SECONDS:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return s


def context():
    """Line injected in every prompt while a resource is at or over 50 %. Empty otherwise."""
    try:
        s = load_state()
        if not s:
            return ""
        parts = ["%s %s %% (%s de %s)" % (LABELS[k], _p(r["pct"]), _n(r["usado"]), _n(r["limite"]))
                 for k, r in s["recursos"].items() if k in LABELS and r.get("umbral", 0) >= 50]
        rate = s.get("ritmo")
        if rate and rate.get("sostenido"):
            parts.append("Resend, ritmo de %s envíos por segundo sostenido (alerta sobre %d/s; el límite de la API es 10/s)" % (
                _p(rate["maximo_por_segundo"]), RATE_ALERT))
        if not parts:
            return ""
        text = "Cuotas de servicio, medidas a las %s: %s." % (s["medido"][11:16] + " UTC", "; ".join(parts))
        if s.get("captura_pruebas"):
            text += " Sobre 80 %: se rechazan los comandos que envían correo de prueba y se usa el modo captura."
        return text
    except Exception:
        return ""


def patterns():
    p = paths()
    try:
        with open(p["patrones"], encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        text = DEFAULT_PATTERNS
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            try:
                out.append(re.compile(line, re.I))
            except re.error:
                pass
    return out


def refuse(event):
    """(status, message) for a PreToolUse event. Status 2 only for a Bash command that sends test
    mail while a resource is at or over 80 %. Anything unexpected is 0."""
    try:
        if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") != "Bash":
            return 0, ""
        s = load_state()
        if not s or not s.get("captura_pruebas"):
            return 0, ""
        inp = event.get("tool_input") or {}
        command = str(inp.get("command") or "") if isinstance(inp, dict) else ""
        if not command:
            return 0, ""
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import recipients_guard
        if recipients_guard._only_reads(command):
            return 0, ""
        if not any(rx.search(command) for rx in patterns()):
            return 0, ""
        over = "; ".join("%s al %s %% (umbral de %d %%)" % (LABELS.get(o["recurso"], o["recurso"]),
                                                          _p(o["pct"]), o["umbral"])
                         for o in s.get("sobre_80", []))
        return 2, ("Bloqueado: este comando envía correo de prueba y hay un recurso sobre 80 %%: %s (medido %s).\n"
                   "No se envía hasta que baje de 80 %%. Usar el modo captura en espacios de prueba "
                   "(el estado trae captura_pruebas en %s). Patrones: %s." % (
                       over or "recurso sin nombre", s.get("medido", "?"), paths()["estado"], paths()["patrones"]))
    except Exception:
        return 0, ""


def main(argv):
    args = argv[1:]
    if args and args[0] == "--simulado" and len(args) > 1:
        os.environ["CUOTAS_SIMULADO"] = args[1]
        args = args[2:]
    if args and args[0] == "estado":
        print(json.dumps(read_json(paths()["estado"], {}), ensure_ascii=False, indent=1))
        return 0
    try:
        state = run_once()
    except Exception as exc:  # the watch never leaves a traceback in the journal as its only record
        sys.stderr.write("vigía de cuotas: %s: %s\n" % (type(exc).__name__, str(exc)[:200]))
        return 1
    if state.get("apagado"):
        print("apagado (existe %s)" % paths()["apagado"])
        return 0
    if "recursos" not in state:
        print("sin medición: %s" % json.dumps(state.get("errores"), ensure_ascii=False))
        return 0
    for k, r in state["recursos"].items():
        print("%-26s %5s %%  (%s de %s)  umbral %s" % (k, r["pct"], _n(r["usado"]), _n(r["limite"]), r["umbral"]))
    for k, lvl, how in state.get("_avisos", []):
        print("aviso %s %d %%: %s" % (k, lvl, how))
    if state["errores"]:
        print("errores:", json.dumps(state["errores"], ensure_ascii=False))
    if state.get("ritmo"):
        print("ritmo: máximo %s/s en 5 min, sostenido: %s" % (state["ritmo"]["maximo_por_segundo"], state["ritmo"]["sostenido"]))
    print("envíos del día (informativo):", state["info"].get("resend", {}).get("envios_del_dia"))
    print("captura_pruebas:", state["captura_pruebas"])
    return 0
