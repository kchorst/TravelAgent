"""TravelAgent local helper (v0.62). Python 3.12, standard library only.
Start it with TravelAgent.pyw (no console window) or:  python travelagent.py
It serves the page on 127.0.0.1, keeps its settings in settings.json and the map calibrations in the data folder, and starts the model
server and kiwix-serve only when they are not already answering. It quits two minutes after the page says goodbye (a closing tab) unless the page comes back, after 30 minutes with no sign of the page at all,
or when the page says Quit; then it stops only the programs it started itself (unless the setting says to leave them running)."""
import concurrent.futures, ctypes, http.client, json, math, os, re, html, select, shlex, shutil, signal, socket, struct, subprocess, sys, threading, time, traceback, unicodedata, urllib.error, urllib.parse, urllib.request, webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "v0.62"
HERE = Path(__file__).resolve().parent
def port_of(v):
    """A port from Setup or TA_PORT: a whole number from 1024 to 65535, else the usual 8765."""
    try:
        n = int(str(v).strip())
    except ValueError:
        return 8765
    return n if 1024 <= n <= 65535 else 8765


PORT, PORT_LOCKED = port_of(os.environ.get("TA_PORT", 8765)), False  # v0.62: the port is also a Setup row; it is read at start and does not change while the helper runs
SETTINGS_FILE = Path(os.environ.get("TA_SETTINGS", str(HERE / "settings.json")))  # the owner's settings; an update never replaces it
WORLDMAP_DETAIL = Path(os.environ.get("TA_WORLDMAP_DETAIL", str(HERE / "worldmap_detail.json")))  # finer outlines, used only for small trips
AIRPORTS = Path(os.environ.get("TA_AIRPORTS", str(HERE / "airports.json")))  # v0.61: about 1,400 airports with scheduled service that are large or named International (OurAirports, public domain); optional
WORLDMAP_REGIONS = Path(os.environ.get("TA_WORLDMAP_REGIONS", str(HERE / "worldmap_regions.json")))  # v0.56: state and province outlines (US, Canada, Australia, Mexico, Brazil, India, China; Natural Earth); optional
CITIES = Path(os.environ.get("TA_CITIES", str(HERE / "cities.json")))  # about 7,000 cities (Natural Earth), used when a stop has no coordinates from Wikipedia; optional
WORLDMAP = Path(os.environ.get("TA_WORLDMAP", str(HERE / "worldmap.json")))  # Natural Earth outlines and capitals for the standard map (shipped with the app)
DATA = Path(os.environ.get("TA_DATA", str(HERE / "data")))  # map calibrations (with backups), logs; deleting trips never touches it
DEFAULTS = {"port": "8765", "llm": "http://127.0.0.1:8080", "model": "local-main", "kiwix": "http://127.0.0.1:8091", "model_cmd": "", "kiwix_exe": "", "zim_dir": "",
            "zim_wiki": "", "zim_voyage": "", "trips": "", "maps": "", "citymaps": "", "regionmaps": "", "maps_credit": "", "citymaps_credit": "", "dev_console": False, "leave_running": False}
ENV_KEYS = {"port": "TA_PORT", "llm": "TA_LLM", "model": "TA_MODEL", "kiwix": "TA_KIWIX", "trips": "TA_TRIPS", "maps": "TA_MAPS", "citymaps": "TA_CITYMAPS", "regionmaps": "TA_REGIONMAPS"}  # an environment variable overrides the file
CFG, ENV_SET = dict(DEFAULTS), {}
LLM, KIWIX, MODEL, CITYMAPS, REGIONMAPS = DEFAULTS["llm"], DEFAULTS["kiwix"], DEFAULTS["model"], "", ""
BOOKS, TRIPS, MAPS = {"voyage": "", "wiki": ""}, HERE / "trips", HERE / "maps"  # MAPS: the owner's folder of CIA World Factbook country maps (one flat folder)


def load_raw():
    """What settings.json holds (nothing if it is missing or damaged)."""
    try:
        d = json.loads(SETTINGS_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def apply_config():
    """Builds the working settings: the file, then any environment variable over it. Called at start and after Setup is saved."""
    global CFG, ENV_SET, LLM, KIWIX, MODEL, CITYMAPS, REGIONMAPS, BOOKS, TRIPS, MAPS, PORT
    cfg = dict(DEFAULTS)
    for k, v in load_raw().items():
        if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])):
            cfg[k] = v
    env = {}
    for k, e in ENV_KEYS.items():
        if os.environ.get(e):
            cfg[k], env[k] = os.environ[e], e
    CFG, ENV_SET = cfg, env
    if not PORT_LOCKED:
        PORT = port_of(cfg["port"])
    LLM, KIWIX, MODEL, CITYMAPS = cfg["llm"].rstrip("/"), cfg["kiwix"].rstrip("/"), cfg["model"], cfg["citymaps"]
    REGIONMAPS = cfg["regionmaps"]
    TRIPS, MAPS = Path(cfg["trips"] or HERE / "trips"), Path(cfg["maps"] or HERE / "maps")
    BOOKS = {"voyage": os.environ.get("TA_VOYAGE") or (Path(cfg["zim_voyage"]).stem if cfg["zim_voyage"] else "wikivoyage_en_all_maxi_2026-06"),
             "wiki": os.environ.get("TA_WIKI") or (Path(cfg["zim_wiki"]).stem if cfg["zim_wiki"] else "wikipedia_en_all_nopic_2026-06")}


def first_run():
    return not SETTINGS_FILE.is_file()


apply_config()
ITIN_PAGES = tuple(x for x in (os.environ.get("TA_ITINERARIES"), "Itineraries index", "Itineraries") if x)  # the Wikivoyage pages that list the itineraries, tried in this order
UNESCO_PAGE = os.environ.get("TA_UNESCO", "UNESCO World Heritage List")  # the Wikivoyage page that lists the sites, one table per country
ITIN_MAX = 1000  # most itinerary titles read from the list page (the owner's list has 495)
TOPIC_PAGES = tuple(x for x in (os.environ.get("TA_TOPICS"), "Travel topics index") if x)  # the Wikivoyage page that lists the travel topics (a category tree like the itineraries list)
TOPIC_MAX = 1500  # most topic titles read from that page (the owner's list has about 600)
TOPIC_BRANCHES = ("Activities", "Reasons to travel", "Cultural attractions", "Natural attractions", "Water sport", "Winter sports", "Transportation")  # a topic page is kept when its own breadcrumb names one of these (the one place to change the list)
ITIN_FIND_COVER = 0.35  # the share Find this idea needs: lower, so it can show the closest real pages (marked as not an exact match); a page at or above ITIN_MIN_COVER is a fit
ITIN_MIN_COVER = 0.5  # a page is shown only when the words it shares carry at least this share of the weight of all the traveler's words (v0.47); a rare word counts for much more than a common one, so one common word such as "great" is not a match and a rare word nobody has (Groats) keeps weak matches out
TOPIC_LINKS = 12  # most trail pages shown on a topic card
INDEX_FORMAT = 2  # the saved index file's layout; an older file is read again once
BODY_MAX = 5 * 1024 * 1024  # largest request body the helper reads (bigger gets 413)
KIWIX_TIMEOUT = float(os.environ.get("TA_KIWIX_TIMEOUT", 30))  # seconds Kiwix gets to answer ONE page once its turn comes
KIWIX_SLOTS = threading.Semaphore(int(os.environ.get("TA_KIWIX_SLOTS", 2)))  # pages asked of Kiwix at the same time
_cache, _cache_lock, _key_locks = {}, threading.Lock(), {}

DMS = re.compile(r"(\d+(?:\.\d+)?)°\s*(?:(\d+(?:\.\d+)?)′\s*)?(?:(\d+(?:\.\d+)?)″\s*)?([NS])[\s,;/]*(\d+(?:\.\d+)?)°\s*(?:(\d+(?:\.\d+)?)′\s*)?(?:(\d+(?:\.\d+)?)″\s*)?([EW])")


def fetch(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def kiwix_get(url):
    """One page from Kiwix, as (text, address it was finally served from: a redirect such as Tallinn, Estonia ends at Tallinn).
    Waits for a free slot first (the wait does not count against the timeout), so a long route
    queues instead of flooding Kiwix; a flood made every later request time out while Kiwix was still busy."""
    with KIWIX_SLOTS:
        with urllib.request.urlopen(url, timeout=KIWIX_TIMEOUT) as r:
            return r.read().decode("utf-8", "replace"), r.geturl()


def kiwix_fetch(url):
    return kiwix_get(url)[0]


def why(e):
    """A short plain reason a Kiwix call failed, shown to the user."""
    if isinstance(e, urllib.error.HTTPError):
        return f"Kiwix answered with an error ({e.code})"
    r = getattr(e, "reason", e)
    if isinstance(e, TimeoutError) or isinstance(r, TimeoutError) or "timed out" in str(r):
        return f"Kiwix did not answer within {int(KIWIX_TIMEOUT)} seconds"
    if isinstance(r, ConnectionRefusedError):
        return f"Kiwix is not reachable at {KIWIX}"
    return f"Kiwix could not be read ({type(e).__name__})"


def up(url):
    try:
        fetch(url, 2)
        return True
    except urllib.error.HTTPError as e:
        return e.code < 500  # answered; a 503 means the model is still loading
    except Exception:
        return False


def dec(d, m, s, hemi):
    v = float(d) + float(m or 0) / 60 + float(s or 0) / 3600
    return round(-v if hemi in "SW" else v, 4)


def clean(s):
    """Plain text from a bit of HTML. Strips tags, unescapes, then strips again so markup the page
    carries as escaped text (for example a literal </p>) never shows up as words."""
    s = re.sub(r"<(style|script)\b.*?</\1\s*>", "", s, flags=re.S | re.I)  # a page's embedded CSS and scripts are not words
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    s = re.sub(r"<[^>]*>", "", s)
    s = re.sub(r"\[\d+\]|\[edit\]", "", s)
    s = re.sub(r"[\[\]]", "", s)  # leftover wiki-link brackets
    return re.sub(r"\s+", " ", s).strip()


REGION_LABEL = r"(?:largest\s+(?:city|cities|settlement|town)|capital(?:\s+city)?|chief\s+town|administrative\s+(?:centre|center)|main\s+city)"


def region_city(page):
    """For a region or island page: the first city its infobox names as capital or largest city."""
    for m in re.finditer(r"<t[hd][^>]*>\s*(?:<[^>]+>\s*)*" + REGION_LABEL + r"\s*(?:<[^>]+>\s*)*</t[hd]>(.*?)(?:</tr>|<tr)", page, re.S | re.I):
        a = re.search(r'<a\s[^>]*href="([^"#?]+)"', m.group(1))
        if a:
            t = urllib.parse.unquote(a.group(1)).split("/")[-1]
            if t and ":" not in t:
                return t
    return None


def cached(key, fn):
    """A good answer (found or plainly missing) is remembered while the helper runs, and two requests for the same page
    at the same moment share one Kiwix call. An error is never remembered, so Check again really asks again."""
    with _cache_lock:
        if key in _cache:
            return dict(_cache[key])
        lock = _key_locks.setdefault(key, threading.Lock())
    with lock:
        with _cache_lock:
            if key in _cache:
                return dict(_cache[key])
        out = fn()
        if not out.get("error"):
            with _cache_lock:
                _cache[key] = out
        return dict(out)


def lookup(book, title, follow=True):
    return cached((book, title, follow), lambda: _lookup(book, title, follow))


def page_url(book, title):
    return f"{KIWIX}/content/{BOOKS[book]}/{urllib.parse.quote(title.replace(' ', '_'))}"


# ---- starting and stopping the programs TravelAgent depends on (only ever the ones it started itself)
STARTED, _start_lock, STATE, SRV = {}, threading.Lock(), {"ping": time.time()}, None
IDLE_QUIT = float(os.environ.get("TA_IDLE_QUIT", 1800))  # seconds with no sign of the page before the helper quits (0 = never); long, because a sleeping browser tab sends nothing
BYE_QUIT = float(os.environ.get("TA_BYE_QUIT", 120))  # seconds after the page says goodbye (it is closing) before the helper quits; any later request from the page cancels it
WATCH_STEP = float(os.environ.get("TA_WATCH_STEP", 5))


def split_cmd(cmd):
    """A start command as a list: quotes keep a path with spaces together; backslashes stay as typed on Windows."""
    try:
        parts = shlex.split(cmd or "", posix=(os.name != "nt"))
    except ValueError:
        return []
    return [x[1:-1] if len(x) > 1 and x[0] == x[-1] == '"' else x for x in parts]


def kiwix_args():
    zd = CFG["zim_dir"]
    files = [str(Path(zd) / CFG[k]) for k in ("zim_wiki", "zim_voyage") if CFG[k] and zd]
    port = urllib.parse.urlparse(KIWIX).port or 8091
    return [CFG["kiwix_exe"], "--port", str(port), *files] if CFG["kiwix_exe"] else []


def model_up():
    return up(LLM + "/health") or up(LLM + "/v1/models")


def alive(name):
    p = STARTED.get(name)
    return p is not None and p.poll() is None


_job = None


def _job_object():
    """A Windows job that kills everything assigned to it when the helper's last handle closes: so even a hard kill of the helper (Task Manager, a crash)
    does not leave the model server or Kiwix running. Not used when Setup says to leave them running. Does nothing off Windows."""
    global _job
    if _job is not None or os.name != "nt":
        return _job
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    job = k.CreateJobObjectW(None, None)
    info = _JobInfo()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        return None
    _job = job
    return job


class _JobBasic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32), ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32)]


class _JobIO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _JobInfo(ctypes.Structure):
    _fields_ = [("Basic", _JobBasic), ("Io", _JobIO), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _tie_to_helper(proc):
    if os.name != "nt" or CFG["leave_running"]:
        return
    try:
        from ctypes import wintypes
        job = _job_object()
        k = ctypes.windll.kernel32
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if job:
            k.AssignProcessToJobObject(job, int(proc._handle))
    except Exception:
        pass  # a program that cannot be tied to the helper still runs; it is only stopped at a normal quit


def _spawn(name, args):
    DATA.mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_CONSOLE if CFG["dev_console"] else subprocess.CREATE_NO_WINDOW
    log = open(DATA / f"{name}.log", "ab")
    exe = Path(args[0])
    STARTED[name] = subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=flags, cwd=str(exe.parent) if exe.is_file() else None)
    _tie_to_helper(STARTED[name])
    try:  # a program with a wrong option or a missing file stops within a moment: wait briefly so that can be reported
        STARTED[name].wait(3)
    except subprocess.TimeoutExpired:
        pass


def exit_note(name):
    """Why a program TravelAgent started is no longer running: its exit code and the last lines it wrote."""
    label = "The model server" if name == "model" else "Kiwix"
    try:
        tail = (DATA / f"{name}.log").read_text("utf-8", "replace").strip()[-350:]
    except OSError:
        tail = ""
    return f"{label} was started but stopped (exit code {STARTED[name].poll()}). " + (f"It wrote: {tail} " if tail else "It wrote nothing. ") + f"Full log: {DATA / (name + '.log')}"

def ensure_services(only=None):
    """Starts the model server and Kiwix when they are not answering and Setup says how. Returns a plain word for each:
    running (already answering), starting (started by us, not answering yet), started, or a reason it cannot be started."""
    out = {}
    with _start_lock:
        for name, is_up, args, label in (("model", model_up, split_cmd(CFG["model_cmd"]), "the model server"), ("kiwix", lambda: up(KIWIX + "/"), kiwix_args(), "Kiwix")):
            if only and name != only:
                continue
            if is_up():
                out[name] = "running"
            elif alive(name):
                out[name] = "starting"
            elif not args:
                out[name] = f"Setup has no way to start {label}."
            elif not (Path(args[0]).is_file() or shutil.which(args[0])):
                out[name] = f"The program for {label} was not found: {args[0]}"
            elif name == "kiwix" and not all(Path(a).is_file() for a in args[3:]):
                out[name] = "A .zim file chosen in Setup was not found."
            elif name == "kiwix" and len(args) < 4:
                out[name] = "No .zim files are chosen in Setup."
            else:
                try:
                    _spawn(name, args)
                    out[name] = "started" if alive(name) else exit_note(name)
                except OSError as e:
                    out[name] = f"{label[0].upper() + label[1:]} could not be started ({e.strerror or e})."
    return out


def stop_started():
    """At quit: stops only what this helper started, unless Setup says to leave them running. Returns the names stopped."""
    done = []
    if CFG["leave_running"]:
        return done
    for name, pr in list(STARTED.items()):
        if pr.poll() is None:
            try:
                pr.terminate()
                pr.wait(5)
            except subprocess.TimeoutExpired:
                pr.kill()
            except OSError:
                pass
            done.append(name)
    return done


def watchdog():
    """Quits when the page said goodbye (it is closing) and BYE_QUIT seconds passed without it coming back, or when no page has spoken for IDLE_QUIT seconds.
    A computer that slept is not a closed page: the clock gap resets both counts."""
    last = time.time()
    while True:
        time.sleep(WATCH_STEP)
        now = time.time()
        if now - last > WATCH_STEP * 3:
            STATE["ping"] = now
            if STATE.get("bye"):
                STATE["bye"] = now
        last = now
        bye = STATE.get("bye")
        if (IDLE_QUIT and now - STATE["ping"] > IDLE_QUIT) or (BYE_QUIT and bye and now - bye > BYE_QUIT):
            if SRV:
                SRV.shutdown()
            return


def status_info():
    m, k = model_up(), up(KIWIX + "/")
    if k and BOOKS.get("voyage"):
        itin_start()  # the itinerary index is built in the background as soon as Kiwix answers
    svc = {n: "running" if ok else "starting" if alive(n) else "stopped" for n, ok in (("model", m), ("kiwix", k))}
    problems = []
    if svc["model"] == "stopped":
        problems.append(exit_note("model") if "model" in STARTED else f"The model server does not answer at {LLM}." + ("" if CFG["model_cmd"] else " Setup has no start command for it."))
    if svc["kiwix"] == "stopped":
        problems.append(exit_note("kiwix") if "kiwix" in STARTED else f"Kiwix does not answer at {KIWIX}." + ("" if CFG["kiwix_exe"] else " Setup has no Kiwix program."))
    for key, what in (("maps", "country maps"), ("citymaps", "illustrated maps"), ("regionmaps", "state and province maps"), ("trips", "saved trips")):
        d = Path(CFG[key]) if CFG[key] else None
        if d and not d.is_dir() and not (key == "trips" and d.parent.is_dir()):  # a new trips folder is made when the first trip is saved
            problems.append(f"The {what} folder was not found: {CFG[key]}")
    return {"model": m, "kiwix": k, "trips": str(TRIPS), "name": MODEL, "version": VERSION, "svc": svc, "problems": problems, "first_run": first_run(),
            "topics_url": f"{KIWIX}/content/{BOOKS['voyage']}/Travel_topics_index" if BOOKS.get("voyage") else ""}


# ---- Setup: reading, testing, saving
PATH_KEYS = ("kiwix_exe", "zim_dir", "maps", "citymaps", "regionmaps", "trips")


def setup_get():
    vals = {k: CFG[k] for k in DEFAULTS}
    vals["trips"], vals["maps"] = str(TRIPS), str(MAPS)
    vals["llm"], vals["kiwix"], vals["model"] = LLM, KIWIX, MODEL
    return {"version": VERSION, "port_running": PORT, "values": vals, "env": ENV_SET, "first_run": first_run(), "settings_file": str(SETTINGS_FILE), "data": str(DATA), "folder": str(HERE)}


def local_addr(base, what):
    base = str(base or "").strip().rstrip("/")
    if "://" not in base:
        base = "http://" + base
    try:
        u = urllib.parse.urlparse(base)
        host, port = u.hostname, u.port
    except ValueError:
        return None, f"The {what} address is not valid."
    if u.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
        return None, f"The {what} must be on this computer: use 127.0.0.1 or localhost, for example http://127.0.0.1:8080."
    return f"http://{host}" + (f":{port}" if port else ""), None


def setup_save(b):
    vals = b.get("values")
    if not isinstance(vals, dict):
        return None, "Nothing to save."
    raw = load_raw()
    for k, dv in DEFAULTS.items():
        if k not in vals:
            continue
        v = vals[k]
        if isinstance(dv, bool):
            raw[k] = bool(v)
            continue
        v = str(v if v is not None else "").strip()
        if k in PATH_KEYS or k in ("zim_wiki", "zim_voyage"):
            v = v.strip('"')
        if k in ("llm", "kiwix"):
            v, e = local_addr(v or dv, "model server" if k == "llm" else "Kiwix")
            if e:
                return None, e
        if k.endswith("_credit"):
            v = v[:200]
        if k == "port":
            v = v or dv
            if not (v.isdigit() and 1024 <= int(v) <= 65535):
                return None, "The TravelAgent port must be a number from 1024 to 65535."
        raw[k] = v
    taken = {urllib.parse.urlparse(str(raw.get(x) or DEFAULTS[x])).port for x in ("llm", "kiwix")}
    if "port" in vals and int(raw.get("port") or DEFAULTS["port"]) in taken:
        return None, "The TravelAgent port must differ from the model server and Kiwix ports."
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_name(SETTINGS_FILE.name + ".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), "utf-8")
        tmp.replace(SETTINGS_FILE)
    except OSError as e:
        return None, f"Could not save the settings to {SETTINGS_FILE}: {e.strerror or e}."
    apply_config()
    return {"ok": True, "port": port_of(CFG["port"]), "port_running": PORT}, None


def test_row(b):
    """One Setup row tested with the values typed on the page (not yet saved). ok is True, False, or None when the row is optional and empty."""
    k, v = str(b.get("row", "")), (b.get("values") if isinstance(b.get("values"), dict) else {})
    g = lambda x: str(v.get(x, CFG.get(x, "")) or "").strip().strip('"')
    if k in ("llm", "kiwix"):
        base, e = local_addr(g(k), "model server" if k == "llm" else "Kiwix")
        if e:
            return {"ok": False, "msg": e}
        mine = " TravelAgent started it a moment ago; it may still be loading. Test again in a moment." if alive("model" if k == "llm" else "kiwix") else ""
        if k == "llm":
            try:
                ms = [m["id"] for m in json.loads(fetch(base + "/v1/models", 3)).get("data", []) if isinstance(m, dict) and m.get("id")]
                return {"ok": True, "msg": "Answers. Models: " + (", ".join(ms) if ms else "none listed") + "."}
            except urllib.error.HTTPError as ex:
                if ex.code == 503:
                    return {"ok": None, "msg": "The model server is there but is still loading the model. Test again in a moment."}
                return {"ok": False, "msg": f"The model server answered with an error ({ex.code})."}
            except Exception:
                return {"ok": None, "msg": f"Not answering at {base}." + mine} if mine else {"ok": False, "msg": f"Nothing answers at {base}. Press Start on the row above, or start it yourself."}
        if not up(base + "/"):
            return {"ok": None, "msg": f"Not answering at {base}." + mine} if mine else {"ok": False, "msg": f"Nothing answers at {base}. Press Start on the Kiwix program row, or start it yourself."}
        out = []
        for key, label, typed in (("wiki", "Wikipedia", "zim_wiki"), ("voyage", "Wikivoyage", "zim_voyage")):
            book = Path(g(typed)).stem if g(typed) else BOOKS[key]
            try:
                fetch(f"{base}/content/{book}/Paris", 8)
                out.append((label, True, "working"))
            except urllib.error.HTTPError as ex:
                out.append((label, False, f"book {book} answers but has no page Paris" if ex.code == 404 else f"error {ex.code}"))
            except Exception as ex2:
                log_bug("Setup test of Kiwix", ex2)
                out.append((label, False, "did not answer"))
        return {"ok": all(x[1] for x in out), "msg": "Kiwix answers. " + " ".join(f"{n}: {m}." for n, _, m in out)}
    if k == "port":
        pv = g("port") or DEFAULTS["port"]
        if not (pv.isdigit() and 1024 <= int(pv) <= 65535):
            return {"ok": False, "msg": "Use a number from 1024 to 65535."}
        n = int(pv)
        if n in {urllib.parse.urlparse(local_addr(g(x), x)[0] or "").port for x in ("llm", "kiwix")}:
            return {"ok": False, "msg": "The model server or Kiwix uses this port. Pick another."}
        if n == PORT:
            return {"ok": True, "msg": "TravelAgent is using this port now."}
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", n))
        except OSError:
            return {"ok": False, "msg": "Another program is using this port."}
        finally:
            s.close()
        return {"ok": True, "msg": "Free. It takes effect the next time TravelAgent starts."}
    if k in ("model_cmd", "kiwix_exe"):
        args = split_cmd(g(k)) if k == "model_cmd" else ([g(k)] if g(k) else [])
        if not args:
            return {"ok": None, "msg": "Not set. That is fine if you start it yourself."}
        found = Path(args[0]).is_file() or shutil.which(args[0])
        return {"ok": bool(found), "msg": "Program found. It is started only when nothing is answering." if found else f"Program not found: {args[0]}"}
    if k == "zim_dir":
        d = g("zim_dir")
        if not d:
            return {"ok": None, "msg": "Not set. Needed only if TravelAgent should start Kiwix.", "files": []}
        try:
            files = sorted(x.name for x in Path(d).iterdir() if x.is_file() and x.suffix.lower() == ".zim")
        except OSError:
            return {"ok": False, "msg": f"The folder was not found: {d}", "files": []}
        return {"ok": bool(files), "msg": f"{len(files)} .zim files found." if files else "The folder has no .zim files.", "files": files}
    if k in ("zim_wiki", "zim_voyage"):
        n = g(k)
        if not n:
            return {"ok": None, "msg": "Not chosen."}
        return {"ok": (Path(g("zim_dir")) / n).is_file(), "msg": "File found." if (Path(g("zim_dir")) / n).is_file() else "That file is not in the .zim folder."}
    if k in ("maps", "citymaps", "regionmaps"):
        d = g(k)
        if not d:
            return {"ok": None, "msg": "Not set. This folder is optional."}
        if not Path(d).is_dir():
            return {"ok": False, "msg": f"The folder was not found: {d}"}
        n = 0
        for _dp, _dn, fs in os.walk(d):
            n += sum(1 for f in fs if os.path.splitext(f)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"))
            if k in ("maps", "regionmaps") or n > 50000:
                break
        return {"ok": n > 0, "msg": f"{n} map images found." if n else "The folder has no map images."}
    if k == "trips":
        d = Path(g("trips") or HERE / "trips")
        if d.is_dir():
            return {"ok": os.access(d, os.W_OK), "msg": "Folder found and writable." if os.access(d, os.W_OK) else "The folder cannot be written to."}
        return {"ok": d.parent.is_dir(), "msg": "The folder does not exist yet; it is created when you first save a trip." if d.parent.is_dir() else f"The folder was not found: {d}"}
    return {"ok": False, "msg": "Unknown row."}


_pick_lock = threading.Lock()


def pick_path(kind, title, initial):
    """The computer's own file or folder chooser. Returns (path, error)."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return None, "The chooser is not available here. Type the path instead."
    with _pick_lock:
        try:
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            start = initial if initial and Path(initial).is_dir() else (str(Path(initial).parent) if initial and Path(initial).parent.is_dir() else None)
            try:
                path = filedialog.askdirectory(title=title, initialdir=start, parent=root) if kind == "folder" else filedialog.askopenfilename(title=title, initialdir=start, parent=root)
            finally:
                root.destroy()
        except Exception as e:
            return None, f"The chooser could not open ({type(e).__name__}). Type the path instead."
    return (os.path.normpath(path) if path else ""), None


def find_files(folders):
    """Looks only inside the folders the person names, a few levels down, for the model server program, Kiwix, .zim and .gguf files."""
    out, deadline = {"model_server": [], "kiwix": [], "zim": [], "gguf": []}, time.time() + 20
    for base in folders:
        base = str(base).strip().strip('"')
        if not base or not Path(base).is_dir():
            continue
        for dp, dirs, files in os.walk(base):
            if dp[len(base):].count(os.sep) >= 6 or time.time() > deadline:
                dirs[:] = []
            for f in files:
                lo = f.lower()
                key = "model_server" if lo in ("llama-server", "llama-server.exe") else "kiwix" if lo in ("kiwix-serve", "kiwix-serve.exe") else "zim" if lo.endswith(".zim") else "gguf" if lo.endswith(".gguf") else ""
                if key and len(out[key]) < 40:
                    out[key].append(os.path.join(dp, f))
            if time.time() > deadline:
                break
    return out


STARTER_SECTIONS = {"see", "do", "see and do"}
STARTERS_PER_SECTION, STARTER_CHARS = 8, 160


def parse_starters(page):
    """Starter notes for a stop: the list items under the See and Do headings of its Wikivoyage page, as the page wrote them.
    Nothing is invented and no model is involved."""
    heads = [(m.start(), m.end(), clean(m.group(1))) for m in re.finditer(r"<h2[^>]*>(.*?)</h2>", page, re.S | re.I)]
    items, seen = [], set()
    for i, (_, end, name) in enumerate(heads):
        if name.lower() not in STARTER_SECTIONS:
            continue
        body = page[end:heads[i + 1][0] if i + 1 < len(heads) else len(page)]
        n = 0
        for li in re.findall(r"<li[^>]*>(.*?)</li>", body, re.S | re.I):
            t = clean(li)
            if len(t) < 3 or t.lower() in seen:
                continue
            seen.add(t.lower())
            items.append({"section": name.title(), "text": t if len(t) <= STARTER_CHARS else t[:STARTER_CHARS].rsplit(" ", 1)[0] + "…"})
            n += 1
            if n >= STARTERS_PER_SECTION:
                break
    return items


def _starters(title):
    out = {"found": False, "title": title, "url": page_url("voyage", title), "items": []}
    try:
        page = kiwix_fetch(out["url"])
    except urllib.error.HTTPError as e:
        if e.code != 404:
            out["error"], out["why"] = True, why(e)
        return out
    except Exception as e:
        out["error"], out["why"] = True, why(e)
        return out
    out["found"], out["items"] = True, parse_starters(page)
    return out


def starters(title):
    return cached(("starters", title), lambda: _starters(title))


def _itin_title(h):
    """A Wikivoyage page title from a link address, or "" when the link is not a plain page (an anchor, a query, an outside site, another namespace)."""
    t = urllib.parse.unquote(html.unescape(h))
    if re.search(r"[#?]", t) or re.match(r"(?:[a-z][a-z0-9+.-]*:|//)", t, re.I):
        return ""
    prefix = f"/content/{BOOKS['voyage']}/"
    t = t[len(prefix):] if t.startswith(prefix) else t.rsplit("/", 1)[-1]
    t = t.replace("_", " ").strip()
    return "" if not t or ":" in t else t


def parse_itineraries(page, pages=None, limit=None):
    """The itinerary titles on the list page, in page order, as plain titles (underscores become spaces). Two layouts are read: category-tree entries
    (the first page link of each CategoryTreeItem; category rows such as "Category:..." are left out) and ordinary list items (the first link of each).
    Links to other namespaces, anchors, outside sites and the list page itself are left out. Nothing is invented and no model is involved."""
    own, out, seen = {x.lower() for x in (pages or ITIN_PAGES)}, [], set()
    chunks = re.split(r'(?=<[^>]+class="[^"]*\bCategoryTreeItem\b)', page)[1:]
    if chunks:
        found = []
        for c in chunks:
            for h in re.findall(r'<a\s[^>]*href="([^"]+)"', c, re.I):
                t = _itin_title(h)
                if t:
                    found.append(t)
                    break
    else:
        found = [_itin_title(h) for h in re.findall(r'<li[^>]*>\s*(?:<[^>]+>\s*)*<a\s[^>]*href="([^"]+)"', page, re.I)]
    for t in found:
        if t and t.lower() not in own and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
            if len(out) >= (limit or ITIN_MAX):
                break
    return out


def page_opening(page):
    """The first paragraphs of a page: (opening line for display, up to 500 characters for matching). Text from the page itself, no model."""
    paras = [clean(x) for x in re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)]
    first = [x for x in paras if len(x) > 40][:2]
    return (first[0][:260] if first else ""), " ".join(first)[:500]


# ---- the local itinerary index: one entry per Wikivoyage itinerary (title, opening line, first sentences), built once from the Kiwix pages
# and kept in data/itin_index.json; Find ideas searches it by the traveler's own words, with no model.
_itin, _itin_lock = {"state": "idle", "done": 0, "total": 0, "entries": [], "page": "", "why": "", "t": 0.0,
                     "tstate": "idle", "tdone": 0, "ttotal": 0, "tpage": "", "twhy": "", "tt": 0.0}, threading.Lock()  # t* = the topic pages, read after the itineraries
ITIN_STOP = {"the", "and", "for", "with", "from", "that", "this", "than", "other", "not", "are", "was", "his", "her", "its", "our", "your", "you", "any"}


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).casefold()


def words(s):
    """The words of a text, lower case, no accents, split at anything that is not a letter or a digit (no pattern matching)."""
    out, cur = [], []
    for c in fold(s):
        if c.isalnum():
            cur.append(c)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def _itin_prepare(entries):
    for e in entries:
        e["tw"], e["xw"] = set(words(e["title"])), set(words(e.get("text", "")))
    return entries


def page_crumb(page):
    """The breadcrumb line of a Wikivoyage page (\"Itineraries > Europe itineraries > Pennine Way\"), read from the page's own markup; \"\" when it has none."""
    m = re.search(r'<span class="ext-geocrumbs-breadcrumbs">(.*?)</span>', page, re.S)
    return " ".join(clean(m.group(1)).split()) if m else ""


def _plain(e):
    return {k: v for k, v in e.items() if k not in ("tw", "xw")}


def _read_doc():
    """The saved index file, or None when it is missing, damaged, from another book or in an older layout (then it is built again)."""
    try:
        doc = json.loads((DATA / "itin_index.json").read_text(encoding="utf-8"))
        if doc.get("format") == INDEX_FORMAT and doc.get("book") == BOOKS["voyage"] and isinstance(doc["entries"], list):
            return doc
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _save_doc(entries, topic_titles):
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        f = DATA / "itin_index.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"format": INDEX_FORMAT, "book": BOOKS["voyage"], "entries": [_plain(e) for e in entries], "topic_titles": topic_titles}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    except OSError:
        pass  # the index still works for this run; it is built again at the next start


def _itin_build():
    try:
        if not BOOKS.get("voyage"):
            raise LookupError("No Wikivoyage book is set in Setup.")
        titles, used = [], ""
        for name in ITIN_PAGES:
            try:
                page = kiwix_fetch(page_url("voyage", name))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    continue
                raise
            titles = parse_itineraries(page)
            if titles:
                used = name
                break
        if not titles:
            with _itin_lock:
                _itin.update(state="none", why="Wikivoyage has no itinerary list page here (tried: " + ", ".join(ITIN_PAGES) + ").", t=time.time())
            return
        doc = _read_doc()
        old = [e for e in (doc or {}).get("entries", []) if e.get("kind") == "itinerary"]
        if doc and [e["title"] for e in old] == titles:
            entries = old
            with _itin_lock:
                _itin.update(state="ready", entries=_itin_prepare([dict(e) for e in doc["entries"] if e.get("kind") == "itinerary"]), page=used, done=len(titles), total=len(titles), why="")
        else:
            with _itin_lock:
                _itin.update(total=len(titles), done=0)
            fails = [0]

            def one(t):
                e = {"title": t, "kind": "itinerary", "crumb": "", "opening": "", "text": ""}
                try:
                    page = kiwix_get(page_url("voyage", t))[0]
                    e["crumb"] = page_crumb(page)
                    e["opening"], e["text"] = page_opening(page)
                except Exception:
                    fails[0] += 1
                    if fails[0] > 10:
                        raise
                with _itin_lock:
                    _itin["done"] += 1
                return e
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                entries = list(ex.map(one, titles))
            # the topic pages already read stay in the file until they are read again
            _save_doc(entries + [e for e in (doc or {}).get("entries", []) if e.get("kind") == "topic"], (doc or {}).get("topic_titles"))
            with _itin_lock:
                _itin.update(state="ready", entries=_itin_prepare([dict(e) for e in entries]), page=used, why="")
    except Exception as e:
        reason = why(e) if isinstance(e, (urllib.error.URLError, TimeoutError)) else str(e) or type(e).__name__
        log_error("itinerary index", e)
        with _itin_lock:
            _itin.update(state="error", why=f"The itinerary list could not be read ({reason}).", t=time.time())
        return
    _topic_build()  # the topic pages come second; the itineraries are searchable already


def parse_topic_page(page):
    """What a topic page shows on its card, read from its own markup: the opening (for display and matching) and the pages it links to as plain list items
    (a list item whose whole text is one link to a Wikivoyage page, such as \"GR 5\"; list items with a description are not trail pages), in page order."""
    opening, text = page_opening(page)
    links, seen = [], set()
    for m in re.finditer(r"<li(?:\s[^>]*)?>(.*?)</li>", page, re.S):
        body = m.group(1)
        anchors = re.findall(r"<a\b([^>]*)>(.*?)</a>", body, re.S)
        if "<li" in body or len(anchors) != 1 or "mw:WikiLink" not in anchors[0][0]:
            continue
        name = " ".join(clean(anchors[0][1]).split())
        if not name or " ".join(clean(body).split()) != name:
            continue
        h = re.search(r'href="([^"]+)"', anchors[0][0])
        t = _itin_title(h.group(1)) if h else ""
        if t and t.lower() not in seen:
            seen.add(t.lower())
            links.append({"title": t, "name": name})
            if len(links) >= TOPIC_LINKS:
                break
    return {"opening": opening, "text": text, "links": links}


def topic_kept(crumb):
    """A topic page is kept when its own breadcrumb names one of the branches in TOPIC_BRANCHES (a whole name between the arrows, any case)."""
    parts = {x.strip().lower() for x in crumb.split(">")}
    return any(b.lower() in parts for b in TOPIC_BRANCHES)


def _topic_build():
    """Read the Travel topics list and each topic page once, keep the pages whose own breadcrumb is in a wanted branch, and save them with the itineraries.
    A failure here never touches the itineraries."""
    with _itin_lock:
        itin_titles = {e["title"].lower() for e in _itin["entries"] if e.get("kind") == "itinerary"}
        _itin.update(tstate="building", tdone=0, ttotal=0, twhy="")
    try:
        titles, used = [], ""
        for name in TOPIC_PAGES:
            try:
                page = kiwix_fetch(page_url("voyage", name))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    continue
                raise
            titles = parse_itineraries(page, pages=TOPIC_PAGES, limit=TOPIC_MAX)
            if titles:
                used = name
                break
        titles = [t for t in titles if t.lower() not in itin_titles]
        if not titles:
            with _itin_lock:
                _itin.update(tstate="none", twhy="Wikivoyage has no topic list page here (tried: " + ", ".join(TOPIC_PAGES) + ").", tt=time.time())
            return
        doc = _read_doc()
        if doc and doc.get("topic_titles") == titles:
            kept = [dict(e) for e in doc["entries"] if e.get("kind") == "topic"]
        else:
            with _itin_lock:
                _itin.update(ttotal=len(titles), tdone=0)
            fails = [0]

            def one(t):
                e = None
                try:
                    page = kiwix_get(page_url("voyage", t))[0]
                    crumb = page_crumb(page)
                    if topic_kept(crumb):
                        e = {"title": t, "kind": "topic", "crumb": crumb, **parse_topic_page(page)}
                except Exception:
                    fails[0] += 1
                    if fails[0] > 25:
                        raise
                with _itin_lock:
                    _itin["tdone"] += 1
                return e
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:  # one at a time, so one Kiwix slot stays free for the traveler's own requests
                kept = [e for e in ex.map(one, titles) if e]
            with _itin_lock:
                mine = [e for e in _itin["entries"] if e.get("kind") == "itinerary"]
            _save_doc(mine + kept, titles)
        with _itin_lock:
            _itin.update(entries=[e for e in _itin["entries"] if e.get("kind") == "itinerary"] + _itin_prepare(kept), tstate="ready", tpage=used,
                         tdone=len(titles), ttotal=len(titles), twhy="")
    except Exception as e:
        log_bug("topic index", e)
        reason = why(e) if isinstance(e, (urllib.error.URLError, TimeoutError)) else str(e) or type(e).__name__
        with _itin_lock:
            _itin.update(tstate="error", twhy=f"The topic pages could not be read ({reason}).", tt=time.time())


def itin_start():
    """Start building the index once; a failed or empty build is tried again after 20 seconds (a failed topic read after a minute)."""
    with _itin_lock:
        if _itin["state"] == "ready":
            if _itin["tstate"] == "error" and time.time() - _itin["tt"] > 60:
                _itin["tstate"] = "building"
                threading.Thread(target=_topic_build, daemon=True).start()
            return
        if _itin["state"] == "building":
            return
        if _itin["state"] in ("error", "none") and time.time() - _itin["t"] < 20:
            return
        _itin.update(state="building", done=0, total=0, why="")
    threading.Thread(target=_itin_build, daemon=True).start()


def first_para(page):
    """The first real paragraph of a page (more than 40 characters), whole."""
    for x in re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S):
        x = clean(x)
        if len(x) > 40:
            return x
    return ""


def trim_sentence(text, n):
    if len(text) <= n:
        return text
    cut = text[:n]
    k = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:k + 1] if k > n // 2 else cut.rstrip() + "..."


def parse_itin_page(page):
    """What an itinerary page itself says about its route, read from its own markup (not from anyone's words): the breadcrumb line, the stage banners
    ("Edale - Crowden", with the distance when it has one), the named places in page order (a listing-name span with a link) and the places linked under
    Go next. Written from two real saved pages: the Pennine Way (17 banners, 30 named places) and the TAZARA Railway (none of either, three Go next places)."""
    crumb = page_crumb(page)
    stages = []
    for m in re.finditer(r'line-height: 1\.2em;">([^<]+)</div>(.*?)</div>', page, re.S):
        name, dist = " ".join(clean(m.group(1)).split()), " ".join(clean(m.group(2)).split())
        if name:
            stages.append(name + (f" ({dist})" if dist and len(dist) < 24 else ""))
    places, seen = [], set()
    for m in re.finditer(r'class="[^"]*\blisting-name\b[^"]*"[^>]*>\s*(?:<a\b[^>]*>)?(.*?)</span>', page, re.S):
        n = " ".join(clean(m.group(1)).split())
        if n and n.lower() not in seen:
            seen.add(n.lower())
            places.append(n)
    gonext, seen = [], set()
    m = re.search(r'aria-labelledby="Go_next"[^>]*>(.*?)</section>', page, re.S)
    for a in re.finditer(r'<a\b[^>]*rel="mw:WikiLink"[^>]*>(.*?)</a>', m.group(1), re.S) if m else []:
        n = " ".join(clean(a.group(1)).split())
        if n and n.lower() not in seen:
            seen.add(n.lower())
            gonext.append(n)
    return {"crumb": crumb, "opening": trim_sentence(first_para(page), 450), "stages": stages, "places": places[:30], "gonext": gonext[:10]}


def plan_text(title, d):
    """The idea text for the Plan box, in three tiers (section 62): the page's stage banners, else its named places in order, else only its opening
    and the Go next places. Returns (tier, text for the route prompt, plain line for the traveler). The route prompt itself is unchanged."""
    head = f"{title}. {d['opening']}".rstrip(". ")
    if d["stages"]:
        return 1, f"{head}. Stages, in order: {'; '.join(d['stages'])}", f"Planned from the {len(d['stages'])} stages on the Wikivoyage page, in its order. Check the route."
    if d["places"]:
        return 2, f"{head}. Places named on the Wikivoyage page, in order: {', '.join(d['places'])}", f"Planned from the {len(d['places'])} places the Wikivoyage page names, in order. Check the route."
    more = f". Places mentioned at the end of the page: {', '.join(d['gonext'])}" if d["gonext"] else ""
    return 3, head + more, "This page does not list stops, so the route comes from the model. Check it."


_itin_pages = {}


def itin_page(title):
    """The Plan text for one itinerary. Only a title that is exactly in the index is read (never a title typed or made by the model)."""
    itin_start()
    with _itin_lock:
        known = any(e["title"] == title and e.get("kind", "itinerary") == "itinerary" for e in _itin["entries"])
    if not known:
        return {"found": False, "why": "That title is not in the itinerary index."}
    if title not in _itin_pages:
        try:
            page = kiwix_get(page_url("voyage", title))[0]
        except Exception as e:
            log_bug("Wikivoyage itinerary page", e)
            return {"found": False, "why": "The page could not be read" + (f" ({why(e)})" if isinstance(e, (urllib.error.URLError, TimeoutError)) else "") + "."}
        d = parse_itin_page(page)
        tier, text, note = plan_text(title, d)
        if len(_itin_pages) > 50:
            _itin_pages.clear()
        _itin_pages[title] = {"found": True, "title": title, "crumb": d["crumb"], "opening": d["opening"], "tier": tier, "text": text, "note": note, "stages": len(d["stages"]), "places": len(d["places"])}
    return _itin_pages[title]


def itin_regions(entries):
    """The regions the itineraries sit in, read from each itinerary's own breadcrumb (\"Itineraries > Europe itineraries > Pennine Way\" is in \"Europe itineraries\"),
    one link per distinct region with the number of itineraries in it, by name. Nothing is guessed: an entry whose breadcrumb has no region is left out."""
    seen = {}
    for e in entries:
        parts = [x.strip() for x in e.get("crumb", "").split(">")]
        if e.get("kind", "itinerary") == "itinerary" and len(parts) >= 3 and parts[1]:
            seen[parts[1]] = seen.get(parts[1], 0) + 1
    return [{"name": n, "count": c, "url": viewer_url(n)} for n, c in sorted(seen.items(), key=lambda x: x[0].lower())]


def itin_search(q, n=3, mode="search"):
    """The pages whose title or opening sentences share words with the traveler's words (the words are passed on unchanged and only split), best first.
    A word counts more the fewer pages have it, and more in a title than in the opening. Nothing is guessed. Itineraries come first; a topic page takes
    the last place only when it scores higher than the next itinerary (section 66)."""
    itin_start()
    with _itin_lock:
        st, entries, used = _itin["state"], list(_itin["entries"]), _itin["page"]
        out = {"state": st, "mode": mode, "done": _itin["done"], "total": _itin["total"], "why": _itin["why"], "hits": [], "count": 0, "tcount": 0,
               "tstate": _itin["tstate"], "tdone": _itin["tdone"], "ttotal": _itin["ttotal"], "twhy": _itin["twhy"],
               "page": used, "browse": viewer_url(used or ITIN_PAGES[0]) if BOOKS.get("voyage") else "",
               "tbrowse": viewer_url(_itin["tpage"] or TOPIC_PAGES[0]) if BOOKS.get("voyage") else ""}
    out["tcount"] = sum(1 for e in entries if e.get("kind") == "topic")
    out["count"] = len(entries) - out["tcount"]
    out["regions"] = itin_regions(entries)
    if st != "ready":
        return out
    toks = []
    for w in words(q):
        if len(w) >= 3 and w not in ITIN_STOP and w not in toks:
            toks.append(w)

    def hit(ws, t):
        if t in ws or (len(t) >= 4 and any(w.startswith(t) for w in ws)):
            return True
        if len(t) >= 5 and any(len(w) >= 4 and t.startswith(w) and len(t) - len(w) <= 3 for w in ws):
            return True  # a longer form of a word the page has (walking, walk; railways, rail)
        return len(t) >= 5 and t.endswith("s") and (t[:-1] in ws or any(w.startswith(t[:-1]) for w in ws))  # a plural of a word the page has
    scored = []
    wt = {}
    for t in toks:
        df = sum(1 for e in entries if hit(e["tw"], t) or hit(e["xw"], t))
        wt[t] = math.log((len(entries) + 1) / (df + 1)) + 1
    total = sum(wt.values())
    floor = ITIN_FIND_COVER if mode == "find" else ITIN_MIN_COVER
    for e in entries:
        s = sum(wt[t] * (3 if hit(e["tw"], t) else 1 if hit(e["xw"], t) else 0) for t in toks)
        cov = sum(wt[t] for t in toks if hit(e["tw"], t) or hit(e["xw"], t))
        if s > 0 and cov >= floor * total:
            scored.append((-s, e["title"], e, cov >= ITIN_MIN_COVER * total))
    scored.sort(key=lambda x: (x[0], x[1]))
    its = [x for x in scored if x[2].get("kind", "itinerary") == "itinerary"]
    tps = [x for x in scored if x[2].get("kind") == "topic"]
    pick = []
    while len(pick) < n and (its or tps):
        if len(pick) < n - 1:
            pick.append((its or tps).pop(0))
        else:
            pick.append(tps.pop(0) if tps and (not its or tps[0][0] < its[0][0]) else its.pop(0))
    for _, _, e, fit in pick:
        h = {"title": e["title"], "kind": e.get("kind", "itinerary"), "opening": e["opening"], "url": viewer_url(e["title"]), "fit": fit}
        if h["kind"] == "topic":
            h["links"] = [{"title": x["title"], "name": x["name"], "url": viewer_url(x["title"])} for x in e.get("links", [])]
        out["hits"].append(h)
    return out


def viewer_url(title):
    """The Kiwix viewer address of a Wikivoyage page, which opens the page with Kiwix's own search and links."""
    return f"{KIWIX}/viewer#{BOOKS['voyage']}/{urllib.parse.quote(title.replace(' ', '_'))}"


def ckey(s):
    """A country's name for comparing: no accents, no case, no leading 'the'."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower().strip()
    return s[4:] if s.startswith("the ") else s


UNESCO_COLS = {"official name": "name", "name": "name", "location": "location", "criteria": "kind", "type": "kind", "year": "year", "notes": "notes"}


def parse_unesco(page):
    """The UNESCO list page as {country key: [site, ...]}. Each heading starts a section; the table rows under it are the sites,
    read by their column titles (official name, location, criteria, year, notes) as the page wrote them.
    Each site also carries 'names': the places its Location column names, so a stop can be compared with them. Nothing is invented."""
    heads = [(m.start(), m.end(), clean(m.group(2))) for m in re.finditer(r"<h([2-4])[^>]*>(.*?)</h\1>", page, re.S | re.I)]
    out = {}
    for i, (_, end, name) in enumerate(heads):
        body = page[end:heads[i + 1][0] if i + 1 < len(heads) else len(page)]
        rows, cols = [], None
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S | re.I):
            ths = [clean(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", tr, re.S | re.I)]
            if ths and not re.search(r"<td", tr, re.I):
                cols = [UNESCO_COLS.get(t.lower()) for t in ths]
                continue
            tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
            if len(tds) < 2:
                continue
            order = cols if cols and len(cols) == len(tds) else ["name", "location", "kind", "year", "notes"][:len(tds)]
            site = {k: v for k, v in zip(order, tds) if k}
            site["country"] = name
            if not site.get("name"):
                continue
            loc = site.get("location", "").replace("_", " ")
            parts = [p.strip() for p in re.split(r"[,/;()]| and ", loc)]
            site["names"] = ([loc] if loc else []) + [p for p in parts if p and p != loc]
            rows.append(site)
        if rows and name:
            out.setdefault(ckey(name), []).extend(rows)
    return out


def _unesco():
    out = {"sites": {}}
    try:
        page = kiwix_fetch(page_url("voyage", UNESCO_PAGE))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            out["error"], out["why"] = True, why(e)
        return out
    except Exception as e:
        out["error"], out["why"] = True, why(e)
        return out
    out["sites"] = parse_unesco(page)
    return out


def unesco(country):
    """The UNESCO sites listed for one country, with the Kiwix addresses of the list and of the country's own Wikivoyage page."""
    r = cached(("unesco",), _unesco)
    out = {"country": country, "country_url": viewer_url(country), "url": viewer_url(UNESCO_PAGE) + "#" + urllib.parse.quote(country.strip().replace(" ", "_")), "found": False, "sites": []}
    if r.get("error"):
        out["error"], out["why"] = True, r.get("why", "")
        return out
    sites = r["sites"].get(ckey(country))
    if sites:
        out["found"], out["sites"] = True, sites
    return out


def unesco_all():
    """Every site of the list with its country, for a stop whose country is not a section of the list (an island or a region written as a country, or none)."""
    r = cached(("unesco",), _unesco)
    out = {"url": viewer_url(UNESCO_PAGE), "found": True, "sites": []}
    if r.get("error"):
        out["error"], out["why"] = True, r.get("why", "")
        return out
    for v in r["sites"].values():
        out["sites"].extend(v)
    return out


MAP_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
MAP_WORDS = (("admin", "admin"), ("physio", "physiography"), ("trans", "transport"), ("basic", "basic"))  # a keyword in the part after "--", ignoring case
MAPDATA, MAPDATA_MAX, _mapdata_lock, BACKUPS_KEPT = "mapdata.json", 2_000_000, threading.Lock(), 5


def _load_doc(p):
    d = json.loads(p.read_text("utf-8"))
    if not isinstance(d, dict):
        raise ValueError("not a map data document")
    return d


def backup_files():
    """Saved earlier copies of the calibrations, newest first."""
    try:
        return sorted((DATA / "backups").glob("mapdata_*.json"), reverse=True)
    except OSError:
        return []


def read_mapdata(strict=False):
    """The saved map data (calibrations and the owner's answers for files that did not match), kept in the data folder. A missing file is simply empty
    (an earlier copy in the trips folder is used until the first save). A damaged one is moved aside as mapdata.json.bad and the newest good backup
    is put back, so calibration work is not lost. A file that exists but cannot be read raises when strict (so the page refuses to save over it)."""
    p = DATA / MAPDATA
    try:
        return _load_doc(p)
    except FileNotFoundError:
        try:
            return _load_doc(TRIPS / MAPDATA)
        except (OSError, ValueError):
            return {}
    except ValueError:
        try:
            p.replace(DATA / (MAPDATA + ".bad"))
        except OSError:
            pass
        for bk in backup_files():
            try:
                d = _load_doc(bk)
            except (OSError, ValueError):
                continue
            try:
                p.write_text(bk.read_text("utf-8"), "utf-8")
            except OSError:
                pass
            return d
        return {}
    except OSError:
        if strict:
            raise
        return {}


def write_mapdata(doc):
    """Saves the whole document: first a backup of what is there now (the last five different copies are kept), then an all-or-nothing write."""
    text = json.dumps(doc, ensure_ascii=False)
    if len(text) > MAPDATA_MAX:
        raise ValueError("That map data is too large.")
    with _mapdata_lock:
        DATA.mkdir(parents=True, exist_ok=True)
        p = DATA / MAPDATA
        if p.is_file():
            try:
                cur = p.read_text("utf-8")
                old = backup_files()
                if not old or old[0].read_text("utf-8") != cur:
                    bd = DATA / "backups"
                    bd.mkdir(exist_ok=True)
                    (bd / f"mapdata_{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json").write_text(cur, "utf-8")
                    for extra in backup_files()[BACKUPS_KEPT:]:
                        extra.unlink()
            except OSError:
                pass  # a backup that cannot be made must not stop the save itself
        tmp = DATA / (MAPDATA + ".tmp")
        tmp.write_text(text, "utf-8")
        tmp.replace(p)


# ---- image sizes, read from the file header (no libraries): the largest usable copy of a map is chosen by pixels
_dims, _dims_lock = {}, threading.Lock()


def _read_dims(f):
    h = f.read(32)
    if h[:8] == b"\x89PNG\r\n\x1a\n" and len(h) >= 24:
        return struct.unpack(">II", h[16:24])
    if h[:6] in (b"GIF87a", b"GIF89a") and len(h) >= 10:
        return struct.unpack("<HH", h[6:10])
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP" and len(h) >= 30:
        kind = h[12:16]
        if kind == b"VP8X":
            return 1 + int.from_bytes(h[24:27], "little"), 1 + int.from_bytes(h[27:30], "little")
        if kind == b"VP8L":
            bits = int.from_bytes(h[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b"VP8 ":
            w, hh = struct.unpack("<HH", h[26:30])
            return w & 0x3FFF, hh & 0x3FFF
        return None
    if h[:2] == b"\xff\xd8":
        f.seek(2)
        while True:
            b = f.read(1)
            if not b:
                return None
            if b != b"\xff":
                continue
            m = f.read(1)
            while m == b"\xff":
                m = f.read(1)
            if not m:
                return None
            c = m[0]
            if c in (0x01, 0xD8) or 0xD0 <= c <= 0xD7:
                continue
            if c == 0xD9:
                return None
            ln = f.read(2)
            if len(ln) < 2:
                return None
            if 0xC0 <= c <= 0xCF and c not in (0xC4, 0xC8, 0xCC):
                seg = f.read(5)
                return (struct.unpack(">HH", seg[1:5])[1], struct.unpack(">HH", seg[1:5])[0]) if len(seg) == 5 else None
            f.seek(struct.unpack(">H", ln)[0] - 2, 1)
    return None


def img_size(p):
    """(width, height) of an image file, or None when it cannot be read. Remembered while the file stays unchanged."""
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime_ns, st.st_size)
    with _dims_lock:
        if key in _dims:
            return _dims[key]
    try:
        with open(p, "rb") as f:
            d = _read_dims(f)
    except (OSError, struct.error):
        d = None
    with _dims_lock:
        _dims[key] = d
    return d


def map_rank(p):
    """Higher is better: the largest copy not over CITY_MAX_SIDE pixels on a side; if only larger copies exist, the smallest of them; size unknown ranks between."""
    d = img_size(p)
    if not d:
        return (1, 0)
    w, h = d
    return (3, w * h) if max(w, h) <= CITY_MAX_SIDE else (0, -w * h)


def scan_maps():
    """Builds the map index from the folder: the country is the part of the file name before "--", the map type comes from a keyword in the
    part after it (admin = regions, physio = terrain, trans = transport, basic = the country's plain map). Nothing is renamed or moved and no subfolder is read.
    A file that matches no type or more than one, or has no "--", is listed once as unmatched (the owner's saved answer is applied first).
    When a country has several files of one type (a folder can hold the same map in more than one size), the largest copy not over CITY_MAX_SIDE pixels is used."""
    out = {"folder": str(MAPS), "countries": {}, "unmatched": [], "files": 0, "credit": CFG["maps_credit"]}
    best = {}  # (country, type) -> (rank, file name): the largest usable copy wins
    over = read_mapdata().get("overrides")
    over = over if isinstance(over, dict) else {}
    try:
        names = sorted(p.name for p in MAPS.iterdir() if p.is_file() and p.suffix.lower() in MAP_EXT)
    except OSError as e:
        out["error"] = f"The maps folder {MAPS} could not be read: {e.strerror or e}."
        return out
    for n in names:
        country, hits = "", []
        if "--" in n:
            country, rest = n.split("--", 1)
            hits = [t for w, t in MAP_WORDS if w in rest.lower()]
        else:
            # no double hyphen: <country>_<type> as some mirrors name them (benin_transportation.jpg, burkina_faso_admin.jpg). The last word
            # must hold the one type keyword, and the country before it must hold none (chad_admin_transportation.jpg stays unmatched).
            m = re.match(r"^(.+?)[_-]+([A-Za-z]+)$", n.rsplit(".", 1)[0])
            if m and not any(w in m.group(1).lower() for w, _ in MAP_WORDS):
                hits = [t for w, t in MAP_WORDS if w in m.group(2).lower()]
                if len(hits) == 1:
                    country = re.sub(r"[\s_]+", "-", m.group(1).strip().lower())
        o = over.get(n)
        if isinstance(o, dict) and o.get("country") and o.get("type") in {t for _, t in MAP_WORDS}:
            country, hits = str(o["country"]), [o["type"]]
        if not country or len(hits) != 1:
            out["unmatched"].append(n)
            continue
        r = map_rank(MAPS / n)
        if (country, hits[0]) not in best or r > best[(country, hits[0])][0]:
            best[(country, hits[0])] = (r, n)
        out["files"] += 1
    for (country, t), (_r, n) in sorted(best.items()):
        out["countries"].setdefault(country, {})[t] = n
    return out


VMAP_SKIP = re.compile(r"locator|location|flag|icon|symbol|banner|pictogram|logo|stub|globe|coat_of_arms", re.I)


SLUG_FOLD = {"ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th", "ð": "d"}


def place_slug(t):
    """A place name as the page writes it for matching (the same rule as slugOf in index.html): letters and digits, accents dropped, anything else one hyphen."""
    o, dash = "", False
    for ch in unicodedata.normalize("NFD", str(t if t is not None else "").lower()):
        if unicodedata.combining(ch):
            continue
        f = SLUG_FOLD.get(ch, ch)
        if len(f) > 1 or ("a" <= f <= "z") or ("0" <= f <= "9"):
            if dash and o:
                o += "-"
            dash = False
            o += f
        else:
            dash = True
    return o


def slug_ok(sl):
    """A file name is taken as a place name when it has at least three characters and a letter in it, and is not a camera or screenshot name (IMG_2231)."""
    return len(sl) >= 3 and any("a" <= c <= "z" for c in sl) and not re.match(r"^(img|dsc|pxl|screenshot)-?\d", sl)


CITY_SIZED = re.compile(r"^(.*?)-(\d+)x(\d+)$")
CITY_NAME = re.compile(r"^(?:illustrated-)?(.+?)-tourist-map(?:-\d+)?$")
CITY_MAX_SIDE = 2560  # the largest copy of a map that is used: big enough to read and print, small enough to load quickly


def _scan_city_only():
    """The illustrated tourist maps in TA_CITYMAPS (subfolders read), one best file for each place. A website download keeps every map in several sizes
    (illustrated-rio-de-janeiro-tourist-map-278x300.png ... -1901x2048.png, the unsized original, -scaled); the place is the name between
    illustrated- and -tourist-map (a trailing -1 is a re-upload). The best file is the largest sized copy not over 2560 pixels on a side, else the
    -scaled copy, else the original. Only these website names are used on their own; any other image is listed (with the place guessed from its file name) until the owner
    presses Use in Settings, which saves city_overrides. Nothing is renamed or moved."""
    out = {"folder": CITYMAPS, "cities": {}, "files": 0, "maps": 0, "unmatched": [], "guesses": {}, "credit": CFG["citymaps_credit"]}
    if not CITYMAPS:
        return out
    base = Path(CITYMAPS)
    if not base.is_dir():
        out["error"] = f"The city maps folder {CITYMAPS} was not found."
        return out
    best = {}
    over = read_mapdata().get("city_overrides")
    over = over if isinstance(over, dict) else {}
    for dirpath, _dirs, files in os.walk(base):
        files = [x for x in files if "--" not in x]  # v0.57: a file like us--washington.jpg belongs to the state and province folder, never to the illustrated maps
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() not in MAP_EXT:
                continue
            out["files"] += 1
            w = h = 0
            scaled = stem.endswith("-scaled")
            if scaled:
                stem = stem[:-7]
            m = CITY_SIZED.match(stem)
            if m and not CITY_NAME.match(stem):
                stem, w, h = m.group(1), int(m.group(2)), int(m.group(3))
            n = CITY_NAME.match(stem)
            rel = (Path(dirpath) / f).relative_to(base).as_posix()
            slug = n.group(1) if n else place_slug(stem)  # any other image is taken as named for its place (rio-de-janeiro.jpg)
            o = over.get(rel)
            owned = isinstance(o, str) and bool(place_slug(o))
            if owned:
                slug = place_slug(o)  # the owner's saved answer for this file wins
            elif not n:  # a file that does not follow the website names is never used on its own: it is listed in Settings with a guess and a Use button
                out["unmatched"].append(rel)
                if slug_ok(slug):
                    out["guesses"][rel] = slug.replace("-", " ").title()
                continue
            if owned:
                rank = (4, 0)
            elif w and max(w, h) <= CITY_MAX_SIDE:
                rank = (3, w * h)
            elif scaled:
                rank = (2, 0)
            elif not w:
                rank = (1, 0)
            else:
                rank = (0, -w * h)  # only copies over the limit exist: the smallest of them
            if slug not in best or rank > best[slug][0]:
                best[slug] = (rank, rel)
    out["unmatched"].sort()
    out["cities"] = {k: {"file": v[1]} for k, v in sorted(best.items())}
    out["maps"] = len(best)
    return out


REGION_LABELS = {"washington-dc": "Washington DC", "newfoundland": "Newfoundland and Labrador"}


def region_entries():
    """v0.57: the state and province maps in TA_REGIONMAPS (this folder only, no subfolders): us--washington.jpg, ca--british-columbia.jpg (a two-letter country code,
    two hyphens, the full name in lower case with hyphens). Returns {rg-us-washington: {file, cc, name, label}}; the page treats each as a map of the stops in that state or province."""
    out = {}
    if not REGIONMAPS:
        return out
    try:
        names = sorted(x.name for x in Path(REGIONMAPS).iterdir() if x.is_file() and x.suffix.lower() in MAP_EXT)
    except OSError:
        return out
    for nm in names:
        m = re.fullmatch(r"([a-z]{2})--([a-z0-9]+(?:-[a-z0-9]+)*)\.[a-z0-9]+", nm.lower())
        if not m:
            continue
        cc, name = m.groups()
        slug = f"rg-{cc}-{name}"
        if slug in out and not nm.lower().endswith((".jpg", ".jpeg")):
            continue  # a .jpg wins over another copy in a different format
        out[slug] = {"file": "region/" + nm, "cc": cc, "name": name, "label": REGION_LABELS.get(name) or name.replace("-", " ").title()}
    return out


def scan_citymaps():
    """The illustrated maps (see _scan_city_only) plus the state and province maps, which share the same list for the page."""
    out = _scan_city_only()
    reg = region_entries()
    out["cities"].update(reg)
    out["regions"] = len(reg)
    if REGIONMAPS and not Path(REGIONMAPS).is_dir():
        out["regionerror"] = f"The state and province maps folder {REGIONMAPS} was not found."
    return out


def parse_voyage_maps(page, base, title="", seen=None):
    """Map images on a Wikivoyage page, best guess first: an image whose file name, alt text or title says map, or whose figure caption has the word map
    (the 2026 Wikivoyage file stores images under hashed names with no alt text, so the caption is often the only sign), not a locator, flag or icon, and
    not a thumbnail smaller than 200 px (the original size, data-file-width, counts when the page gives it). After those, large images that are a PDF page
    or whose whole file name is the page's own title. The page's own order is kept (its first map is usually the country's own); the same image shown twice
    (desktop and phone copies) is taken once. Up to six, as full addresses. seen, when given, collects the large images that were not taken for a map
    (file name and caption), so a miss can say what the page had."""
    out, second = [], []
    want = re.sub(r"[\W_]+", " ", title).strip().casefold()
    figs = []  # (start, end, caption text) of each figure on the page
    for fm in re.finditer(r"<figure\b.*?</figure\s*>", page, re.S | re.I):
        cm = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption\s*>", fm.group(0), re.S | re.I)
        if cm:
            figs.append((fm.start(), fm.end(), clean(cm.group(1))))
    names = []
    for m in re.finditer(r"<img\b[^>]*>", page, re.I):
        tag = m.group(0)
        src = re.search(r'\bsrc="([^"]+)"', tag, re.I)
        if not src:
            continue
        alt = re.search(r'\balt="([^"]*)"', tag, re.I)
        ttl = re.search(r'\btitle="([^"]*)"', tag, re.I)
        w = re.search(r'\bwidth="(\d+)"', tag, re.I)
        fw = re.search(r'\bdata-file-width="(\d+)"', tag, re.I)
        cap = next((c for a, z, c in figs if a <= m.start() < z), "")
        name = urllib.parse.unquote(src.group(1)).rsplit("/", 1)[-1]
        hay = name + " " + (html.unescape(alt.group(1)) if alt else "") + " " + (html.unescape(ttl.group(1)) if ttl else "")
        width = max(int(w.group(1)) if w else 0, int(fw.group(1)) if fw else 0)
        if VMAP_SKIP.search(hay) or ((w or fw) and width < 200):
            continue
        url = urllib.parse.urljoin(base, html.unescape(src.group(1)))
        if re.search(r"map", hay, re.I) or re.search(r"\bmaps?\b", cap, re.I):
            if url not in out:
                out.append(url)
            continue
        if seen is not None and name not in names and len(seen) < 8:
            names.append(name)
            seen.append(name + (f' (caption: "{cap[:50]}")' if cap else ""))
        core = [x for x in re.sub(r"[\W_]+", " ", name).casefold().split() if not (x.endswith("px") and x[:-2].isdigit()) and not (x.startswith("page") and x[4:].isdigit())]
        while core and core[-1] in ("pdf", "jpg", "jpeg", "png", "svg", "gif", "webp"):
            core.pop()
        if (".pdf" in name.lower() or (want and " ".join(core) == want)) and url not in second:
            second.append(url)
    return (out + [u for u in second if u not in out])[:6]


def _voyage_maps(title):
    out = {"found": False, "title": title, "images": [], "tried": page_url("voyage", title), "seen": []}
    try:
        page, final = kiwix_get(out["tried"])
    except urllib.error.HTTPError as e:
        if e.code != 404:
            out["error"], out["why"] = True, why(e)
            return out
        alt = suggest_title("voyage", title)  # the page names are case sensitive; Kiwix's own title index is not
        if not alt:
            return out
        out["tried"] = page_url("voyage", alt)
        try:
            page, final = kiwix_get(out["tried"])
        except Exception as e2:
            log_bug("Wikivoyage map lookup, second try", e2)
            return out
    except Exception as e:
        out["error"], out["why"] = True, why(e)
        return out
    out["found"], out["images"] = True, parse_voyage_maps(page, final, title, out["seen"])
    return out


def random_page():
    """A random page of the Wikivoyage book, by Kiwix's own random address (the one Ctrl+R uses in Kiwix). Never remembered: each press asks again."""
    if not BOOKS.get("voyage"):
        return {"error": True, "why": "No Wikivoyage book is set in Setup."}
    try:
        page, final = kiwix_get(f"{KIWIX}/random?content={urllib.parse.quote(BOOKS['voyage'])}")
    except Exception as e:
        return {"error": True, "why": why(e)}
    title = urllib.parse.unquote(final.split("?")[0].split("#")[0].rsplit("/", 1)[-1]).replace("_", " ")
    paras = [clean(x) for x in re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)]
    return {"found": bool(title), "title": title, "url": final, "opening": next((x[:260] for x in paras if len(x) > 40), "")}


def voyage_maps(title):
    return cached(("voyagemap", title), lambda: _voyage_maps(title))


RUNLOG, RUNLOG_FIELD_MAX, _runlog_lock = "runlog.jsonl", 20000, threading.Lock()


def read_runlog(limit=200):
    """Newest first, with the valid / not valid marks merged in. A damaged line is skipped, never fatal."""
    runs = {}
    try:
        lines = (TRIPS / RUNLOG).read_text("utf-8").splitlines()
    except FileNotFoundError:
        return [], None
    except OSError as e:
        return [], f"Could not read the run log in {TRIPS}: {e.strerror or e}."
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if "mark" in d:
            if d["mark"] in runs:
                runs[d["mark"]]["valid"] = d.get("valid")
        elif isinstance(d.get("id"), int):
            runs[d["id"]] = d
    return sorted(runs.values(), key=lambda r: r["id"], reverse=True)[:limit], None


def models_of(base):
    """Model names the server at base offers (OpenAI-style /v1/models, which llama-server, LM Studio and Ollama all answer)."""
    try:
        j = json.loads(fetch(base + "/v1/models", 3))
        return [m["id"] for m in j.get("data", []) if isinstance(m, dict) and m.get("id")], None
    except Exception as e:
        return [], f"The model server did not answer at {base} ({type(e).__name__})."


def suggest_title(book, typed):
    """Kiwix page names are case sensitive. Its title index is not: if it lists a page whose title is the typed text apart from letter case
    (and spaces or underscores), return that exact title; otherwise None (nothing is guessed, and a Kiwix without the index changes nothing)."""
    try:
        url = f"{KIWIX}/suggest?content={urllib.parse.quote(BOOKS[book])}&term={urllib.parse.quote(typed)}&count=10"
        items = json.loads(kiwix_get(url)[0])
    except Exception as e:
        log_bug("Kiwix title suggestion", e)
        return None
    want = typed.strip().replace("_", " ").casefold()
    for it in items if isinstance(items, list) else []:
        t = str(it.get("value") or "") if isinstance(it, dict) and it.get("kind") != "pattern" else ""
        if t and t != typed and t.replace("_", " ").casefold() == want:
            return t
    return None


def _lookup(book, title, follow=True):
    """Exact-title lookup in Kiwix. Returns found, url, opening line, and (Wikipedia) coordinates.
    error=True means Kiwix did not answer (down, slow, a server error); a plain missing page is found=False."""
    url = page_url(book, title)
    out = {"found": False, "title": title, "url": url}
    try:
        page, final = kiwix_get(url)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            out["error"], out["why"] = True, why(e)
            return out
        alt = suggest_title(book, title)  # the page names are case sensitive ("honolulu" is not "Honolulu"); Kiwix's own title index is not
        return _lookup(book, alt, follow) if alt else out
    except Exception as e:
        out["error"], out["why"] = True, why(e)
        return out
    out["canon"] = urllib.parse.unquote(final.split("?")[0].split("#")[0].rsplit("/", 1)[-1]).replace("_", " ")  # the page's own title: "Tallinn, Estonia" and "Tallinn" end at the same page
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    paras = [clean(x) for x in re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)]
    out["opening"] = next((x[:260] for x in paras if len(x) > 40), "")
    out["found"] = True
    out["ambiguous"] = any(re.search(r"\bmay (?:also )?refer to\b", x) for x in paras[:3])
    if out["ambiguous"]:  # a "may refer to" page has no coordinates of its own; list the pages it points to
        c = []
        for h in re.findall(r'<li[^>]*>\s*<a\s[^>]*href="([^"]+)"', page):
            t = urllib.parse.unquote(h).split("/")[-1]
            if t and not re.search(r"[:#?]|^https?", t) and t not in c:
                c.append(t)
        out["candidates"] = c[:150]
    m = DMS.search(text) if book == "wiki" and not out["ambiguous"] else None
    if m:
        g = m.groups()
        out["lat"], out["lon"] = dec(g[0], g[1], g[2], g[3]), dec(g[4], g[5], g[6], g[7])
    if book != "wiki":  # v0.55: a Wikivoyage page carries its own coordinate in the page header (a town, an island's centre); rounded, so it only places a general pin
        gm = re.search(r'<meta\s+name="geo\.position"\s+content="\s*(-?\d+(?:\.\d+)?)\s*;\s*(-?\d+(?:\.\d+)?)\s*"', page)
        if gm:
            la, lo = float(gm.group(1)), float(gm.group(2))
            if abs(la) <= 90 and abs(lo) <= 180 and (la or lo):
                out["glat"], out["glon"] = la, lo
    if book == "wiki" and follow and "lat" not in out and not out["ambiguous"]:
        city = region_city(page)  # a region has no pin of its own: offer the city its page names
        if city and city.lower() != title.lower().replace(" ", "_"):
            sub = lookup("wiki", city, follow=False)
            if "lat" in sub:
                out["area"] = {"title": city, "lat": sub["lat"], "lon": sub["lon"]}
        if "area" not in out:  # still nothing: the first pages the opening lines link to that have a pin (a prefecture, a town the island belongs to)
            seen = []
            for h in re.findall(r'<a\s[^>]*href="([^"#?]+)"', " ".join(re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)[:3])):
                t = urllib.parse.unquote(h).split("/")[-1].replace("_", " ")
                if not t or ":" in t or t in seen or t.lower() == title.lower():
                    continue
                seen.append(t)
                if len(seen) > 8:
                    break
                sub = lookup("wiki", t, follow=False)
                if "lat" in sub:
                    out["area"] = {"title": t, "lat": sub["lat"], "lon": sub["lon"]}
                    break
    return out


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:60] or "Untitled"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        if getattr(self, "_csp", False):
            self.send_header("Content-Security-Policy", csp())
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def err(self, code, msg):
        self.send(code, {"error": msg})

    def allowed(self):
        """Only this app's own page may call the helper (blocks other web pages and DNS tricks)."""
        ok = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        org = self.headers.get("Origin")
        if self.headers.get("Host", "") not in ok or (org and org not in {"http://" + h for h in ok}):
            self.err(403, "Not allowed.")
            return False
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):  # v0.57: a browser says when a request comes from another site (absent for programs)
            self.err(403, "Not allowed.")
            return False
        STATE["ping"] = time.time()
        if self.path.split("?")[0] != "/api/bye":
            STATE.pop("bye", None)  # any other request means the page is still here
        return True

    def do_GET(self):
        try:
            self._get()
        except Exception as e:  # never drop the connection: the page would only see "did not answer"
            log_error("GET " + "/".join(self.path.split("?")[0].split("/")[:3]), e)
            self.err(500, f"The helper hit a problem ({type(e).__name__}: {e}).")

    def _get(self):
        if not self.allowed():
            return
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path == "/":
            self._csp = True  # the page (not the data answers) carries the policy
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html")
        if u.path == "/api/ping":
            return self.send(200, {"app": "TravelAgent", "version": VERSION})
        if u.path == "/api/status":
            return self.send(200, status_info())
        if u.path == "/api/setup":
            return self.send(200, setup_get())
        if u.path == "/api/worldmap":
            qs = urllib.parse.parse_qs(u.query)
            fine, regs = "detail" in qs, "regions" in qs
            src = WORLDMAP_REGIONS if regs else (WORLDMAP_DETAIL if fine else WORLDMAP)
            try:
                data = src.read_bytes()
            except OSError:
                return self.err(404, f"The world map file was not found: {src}. Put {src.name} beside travelagent.py.")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path == "/api/airports":
            try:
                data = AIRPORTS.read_bytes()
            except OSError:
                return self.err(404, f"The airport list was not found: {AIRPORTS}. It is optional; put airports.json beside travelagent.py to mark stops near an airport.")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path == "/api/cities":
            try:
                data = CITIES.read_bytes()
            except OSError:
                return self.err(404, f"The city list was not found: {CITIES}. It is optional; put cities.json beside travelagent.py to use it.")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path == "/api/mapdata/export":
            return self.export_mapdata()
        if u.path == "/api/runlog":
            runs, e = read_runlog()
            return self.send(200, {"runs": runs, **({"error": e} if e else {})})
        if u.path == "/api/models":
            ms, e = models_of(LLM)
            return self.send(200, {"llm": LLM, "model": MODEL, "models": ms, "trips": str(TRIPS), **({"error": e} if e else {})})
        if u.path == "/api/maps":
            return self.send(200, scan_maps())
        if u.path.startswith("/api/mapfile/"):
            return self.mapfile(urllib.parse.unquote(u.path[len("/api/mapfile/"):]))
        if u.path == "/api/citymaps":
            return self.send(200, scan_citymaps())
        if u.path.startswith("/api/cityfile/"):
            return self.cityfile(urllib.parse.unquote(u.path[len("/api/cityfile/"):]))
        if u.path == "/api/mapdata":
            try:
                return self.send(200, read_mapdata(strict=True))
            except OSError as e:
                return self.err(500, f"The saved map data in {TRIPS} could not be read: {e.strerror or e}.")
        if u.path == "/api/random":
            return self.send(200, random_page())
        if u.path == "/api/voyagemap" and q.get("title"):
            return self.send(200, voyage_maps(q["title"]))
        if u.path == "/api/itinsearch":
            return self.send(200, itin_search(q.get("q", ""), mode="find" if q.get("mode") == "find" else "search"))
        if u.path == "/api/itinpage" and q.get("title"):
            return self.send(200, itin_page(q["title"]))
        if u.path == "/api/unesco" and q.get("all"):
            return self.send(200, unesco_all())
        if u.path == "/api/unesco" and q.get("country"):
            return self.send(200, unesco(q["country"]))
        if u.path == "/api/starters" and q.get("title"):
            return self.send(200, starters(q["title"]))
        if u.path == "/api/kiwix" and q.get("book") in BOOKS and q.get("title"):
            return self.send(200, lookup(q["book"], q["title"]))
        if u.path == "/api/trips":
            try:
                files = sorted(p.name for p in TRIPS.glob("*.md"))
            except OSError as e:
                return self.err(500, f"Cannot read the trips folder {TRIPS}: {e.strerror}")
            return self.send(200, {"files": files})
        if u.path.startswith("/api/trips/"):
            name = urllib.parse.unquote(u.path[len("/api/trips/"):])
            p = TRIPS / Path(name).name
            if Path(name).name != name or not p.is_file():
                return self.err(404, "That saved file was not found.")
            return self.send(200, {"name": name, "text": p.read_text("utf-8")})
        self.err(404, "Not found")

    def do_DELETE(self):
        if not self.allowed():
            return
        if not self.path.startswith("/api/trips/"):
            return self.err(404, "Not found")
        name = urllib.parse.unquote(self.path[len("/api/trips/"):])
        src = TRIPS / Path(name).name
        if Path(name).name != name or not name.lower().endswith(".md") or not src.is_file():  # v0.57: trips are .md files, nothing else is moved
            return self.err(404, "That saved file was not found.")
        try:
            trash = TRIPS / ".trash"
            trash.mkdir(exist_ok=True)
            tname, n = name, 1
            while (trash / tname).exists():  # never overwrite an earlier deleted file of the same name
                n += 1
                tname = f"{Path(name).stem}__{n}.md"
            src.replace(trash / tname)
        except OSError as e:
            return self.err(500, f"Could not delete: {e.strerror or e}.")
        self.send(200, {"deleted": name, "trashed": tname})

    def do_POST(self):
        try:
            self._post()
        except Exception as e:
            log_error("POST " + "/".join(self.path.split("?")[0].split("/")[:3]), e)
            self.err(500, f"The helper hit a problem ({type(e).__name__}: {e}).")

    def _post(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self.err(400, "Bad request")
        if size > BODY_MAX:
            return self.err(413, "That request is too large.")
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            return self.err(400, "Bad request")
        if self.path == "/api/chat":
            return self.chat(body)
        if self.path == "/api/trips":
            return self.save(body)
        if self.path == "/api/coords":  # coordinates for each listed Wikipedia page that has them
            titles = [str(t) for t in body.get("titles", [])][:150]
            with concurrent.futures.ThreadPoolExecutor(8) as ex:
                got = list(ex.map(lambda t: lookup("wiki", t), titles))
            return self.send(200, {"places": [{"title": g["title"], "lat": g["lat"], "lon": g["lon"]} for g in got if "lat" in g]})
        if self.path == "/api/ping":
            return self.send(200, {"app": "TravelAgent", "version": VERSION})
        if self.path == "/api/bye":  # the page is closing; if it does not come back the helper quits after BYE_QUIT seconds
            STATE["bye"] = time.time()
            return self.send(200, {"ok": True})
        if self.path == "/api/quit":
            self.send(200, {"ok": True})
            threading.Timer(0.3, lambda: SRV.shutdown() if SRV else None).start()
            return
        if self.path == "/api/setup":
            r, e = setup_save(body)
            if not e and not body.get("nostart"):
                threading.Thread(target=ensure_services, daemon=True).start()  # saving also starts what is not running, as a launch would
            return self.err(400, e) if e else self.send(200, r)
        if self.path == "/api/test":
            return self.send(200, test_row(body))
        if self.path == "/api/pick":
            path, e = pick_path("folder" if body.get("kind") == "folder" else "file", str(body.get("title") or "Choose"), str(body.get("initial") or ""))
            return self.err(500, e) if e else self.send(200, {"path": path})
        if self.path == "/api/find":
            fl = body.get("folders")
            return self.send(200, find_files([str(x) for x in fl][:10] if isinstance(fl, list) else []))
        if self.path == "/api/start":
            return self.send(200, {"result": ensure_services(body.get("which") if body.get("which") in ("model", "kiwix") else None)})
        if self.path == "/api/mapdata/import":
            return self.import_mapdata(body)
        if self.path == "/api/mapdata":
            return self.save_mapdata(body)
        if self.path == "/api/settings":
            return self.settings(body)
        if self.path == "/api/runlog":
            return self.runlog_add(body)
        if self.path == "/api/untrash":
            name = Path(str(body.get("name", ""))).name
            tr = Path(str(body.get("trashed") or name)).name
            src, dst = TRIPS / ".trash" / tr, TRIPS / name
            if not name or not name.lower().endswith(".md") or not tr.lower().endswith(".md") or not src.is_file() or dst.exists():
                return self.err(404, "Nothing to restore.")
            src.replace(dst)
            return self.send(200, {"name": name})
        self.err(404, "Not found")

    def mapfile(self, name):
        """One map image from the maps folder, by plain file name only."""
        p = MAPS / Path(name).name
        ext = p.suffix.lower()
        if not name or Path(name).name != name or ext not in MAP_EXT or not p.is_file():
            return self.err(404, "That map file was not found.")
        try:
            data = p.read_bytes()
        except OSError as e:
            return self.err(500, f"Could not read the map: {e.strerror or e}.")
        self.send_response(200)
        self.send_header("Content-Type", MAP_EXT[ext])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def cityfile(self, rel):
        """One city map image, by its path inside the city maps folder (never outside it)."""
        try:
            if rel.startswith("region/"):  # v0.57: a state or province map, by plain file name from its own folder
                base = Path(REGIONMAPS).resolve() if REGIONMAPS else None
                p = (base / Path(rel[7:]).name).resolve() if base else None
                ok = bool(base) and rel[7:] == Path(rel[7:]).name and p.is_file() and p.suffix.lower() in MAP_EXT and p.parent == base
            else:
                base = Path(CITYMAPS).resolve()
                p = (base / rel).resolve()
                ok = bool(CITYMAPS and rel) and p.is_file() and p.suffix.lower() in MAP_EXT and base in p.parents
        except (OSError, ValueError):
            ok = False
        if not ok:
            return self.err(404, "That city map was not found.")
        try:
            data = p.read_bytes()
        except OSError as e:
            return self.err(500, f"Could not read the map: {e.strerror or e}.")
        self.send_response(200)
        self.send_header("Content-Type", MAP_EXT[p.suffix.lower()])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def save_mapdata(self, b):
        """Saves the whole map data document (calibrations, answers for unmatched files) in the data folder, replacing the earlier one (which is backed up first)."""
        if not isinstance(b, dict):
            return self.err(400, "That map data is not valid.")
        try:
            write_mapdata(b)
        except ValueError as e:
            return self.err(400, str(e))
        except OSError as e:
            return self.err(500, f"Could not save the map data to {DATA}: {e.strerror or e}. Check the folder exists and is writable.")
        self.send(200, {"ok": True})

    def export_mapdata(self):
        try:
            data = json.dumps(read_mapdata(strict=True), ensure_ascii=False, indent=1).encode("utf-8")
        except OSError as e:
            return self.err(500, f"The saved map data in {DATA} could not be read: {e.strerror or e}.")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="travelagent-calibrations-{date.today().isoformat()}.json"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def import_mapdata(self, b):
        """Adds the calibrations, hidden maps and saved places of an exported file to the saved ones (the imported ones win for the same map). The earlier data is backed up first."""
        if not isinstance(b, dict) or not all(isinstance(b.get(k, {}), dict) for k in ("cal", "overrides", "hidden", "places", "city_overrides")) \
                or not (b.get("cal") or b.get("overrides") or b.get("hidden") or b.get("places") or b.get("city_overrides")):
            return self.err(400, "That file has no map calibrations, hidden maps or saved places in it.")
        if not all(v is True for v in b.get("hidden", {}).values()):
            return self.err(400, "The hidden maps in that file are not valid.")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in b.get("city_overrides", {}).items()):
            return self.err(400, "The illustrated map answers in that file are not valid.")
        pl = b.get("places", {})
        if len(pl) > 5000 or not all(isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("lat"), (int, float)) and isinstance(v.get("lon"), (int, float))
                                     and not isinstance(v.get("lat"), bool) and not isinstance(v.get("lon"), bool) and -90 <= v["lat"] <= 90 and -180 <= v["lon"] <= 180 for k, v in pl.items()):
            return self.err(400, "The saved places in that file are not valid.")
        try:
            cur = read_mapdata(strict=True)
            for k, v in b.items():
                cur[k] = {**cur.get(k, {}), **v} if isinstance(v, dict) and isinstance(cur.get(k, {}), dict) else v
            write_mapdata(cur)
        except ValueError as e:
            return self.err(400, str(e))
        except OSError as e:
            return self.err(500, f"Could not save the map data to {DATA}: {e.strerror or e}.")
        self.send(200, {"ok": True, "calibrations": len(b.get("cal", {})), "hidden": len(b.get("hidden", {})), "places": len(pl)})

    def runlog_add(self, b):
        """Prototype run log: one line per model reply, and one line per valid / not valid mark. Append-only, so nothing is rewritten."""
        if "mark" in b:
            if not isinstance(b["mark"], int):
                return self.err(400, "That mark is not valid.")
            rec = {"mark": b["mark"], "valid": b.get("valid") if isinstance(b.get("valid"), bool) else None}
        else:
            r = b.get("run")
            if not isinstance(r, dict) or not isinstance(r.get("id"), int):
                return self.err(400, "That run record is not valid.")
            rec = {k: (v[:RUNLOG_FIELD_MAX] if isinstance(v, str) else v) for k, v in r.items()
                   if isinstance(v, (str, int, float, bool)) or v is None}
        try:
            with _runlog_lock:
                TRIPS.mkdir(parents=True, exist_ok=True)
                with open(TRIPS / RUNLOG, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            return self.err(500, f"Could not write the run log to {TRIPS}: {e.strerror or e}. Check the folder exists and is writable.")
        self.send(200, {"ok": True})

    def settings(self, b):
        """Switch the model server and/or model. Nothing changes unless the server answers and offers the model."""
        global LLM, MODEL
        base = str(b.get("llm") or LLM).strip().rstrip("/")
        if "://" not in base:
            base = "http://" + base
        try:
            u = urllib.parse.urlparse(base)
            host, port = u.hostname, u.port
        except ValueError:
            return self.err(400, "That model server address is not valid.")
        if u.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
            return self.err(400, "The model server must be on this computer: use 127.0.0.1 or localhost, for example http://127.0.0.1:8080.")
        base = f"http://{host}" + (f":{port}" if port else "")
        ms, e = models_of(base)
        if e:
            return self.err(502, e)
        want = str(b.get("model") or "")
        if want and want not in ms:
            return self.err(400, f"That model is not offered by {base}.")
        LLM, MODEL = base, want or (MODEL if MODEL in ms else ms[0] if ms else MODEL)
        self.send(200, {"llm": LLM, "model": MODEL, "models": ms})

    def save(self, b):
        kind = "idea" if b.get("kind") == "idea" else "itinerary"
        text = b.get("text", "")
        if not text.strip():
            return self.err(400, "Nothing to save yet.")
        try:
            TRIPS.mkdir(parents=True, exist_ok=True)
            base = f"{slug(b.get('title', ''))}_{date.today().isoformat()}_{kind}"
            name, n = base + ".md", 1
            while True:  # v0.57: never overwrite, even when two saves arrive together: the file is created exclusively and a number is added when the name is taken
                try:
                    with open(TRIPS / name, "x", encoding="utf-8") as fh:
                        fh.write(text)
                    break
                except FileExistsError:
                    n += 1
                    name = f"{base}_{n}.md"
        except OSError as e:
            return self.err(500, f"Could not save to {TRIPS}: {e.strerror or e}. Check the folder exists and is writable.")
        self.send(200, {"name": name})

    def chat(self, b):
        payload = {"model": MODEL, "messages": b.get("messages", []), "stream": True, "temperature": 0.3,
                   "max_tokens": min(max(int(b.get("max_tokens") or 400), 1), 2000)}
        u = urllib.parse.urlparse(LLM)
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=300)
        done, gone = threading.Event(), threading.Event()

        def watch():
            """If the browser leaves (Stop) while the model is still reading the prompt, cut the model connection now."""
            while not done.wait(0.3):
                try:
                    dead = bool(select.select([self.connection], [], [], 0)[0]) and self.connection.recv(1, socket.MSG_PEEK) == b""
                except OSError:
                    dead = True
                if dead:
                    gone.set()
                    try:
                        conn.sock.shutdown(socket.SHUT_RDWR)
                    except (OSError, AttributeError):
                        pass
                    return

        try:
            conn.request("POST", "/v1/chat/completions", json.dumps(payload), {"Content-Type": "application/json"})
        except OSError:
            conn.close()
            return self.err(502, "The model is not reachable. Is llama-server running on " + LLM + "?")
        threading.Thread(target=watch, daemon=True).start()
        try:
            r = conn.getresponse()
            if r.status != 200:
                done.set()
                conn.close()
                return self.err(502, f"The model answered with an error ({r.status}).")
        except (OSError, http.client.HTTPException):
            done.set()
            conn.close()
            if gone.is_set():
                return  # the browser pressed Stop; nobody is waiting for an answer
            return self.err(502, "The model is not reachable. Is llama-server running on " + LLM + "?")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            while True:
                line = r.readline()
                if not line:
                    break
                self.wfile.write(line)
                self.wfile.flush()
        except OSError:
            pass  # the browser pressed Stop or left
        finally:
            done.set()
            conn.close()  # closing ends generation on the model server


NO_CONSOLE = os.name == "nt" and Path(sys.executable).name.lower() == "pythonw.exe"


def csp():
    """The page's Content-Security-Policy, narrow on purpose. The page is one file with its own script and style, so those stay allowed inline; what the policy stops is
    everything else: nothing can be fetched or posted anywhere but the helper, images come only from the helper, data/blob addresses and the Kiwix server (Wikivoyage maps),
    and no frames, plugins, other base address or form posts. A script injected into the page therefore could not send trip text to another site."""
    k = urllib.parse.urlsplit(KIWIX)
    origin = f"{k.scheme}://{k.netloc}" if k.scheme and k.netloc else ""
    return ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: " + origin
            + "; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'")


def log_bug(where, e):
    """For the places that turn any error into "not found" or "did not answer": log it unless it is an ordinary network or answer problem (Kiwix down, a
    timeout, a page or answer that is missing or not JSON), so that a mistake in our own code leaves a line in data/helper.log."""
    if not isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, ValueError)):
        log_error(where, e)


def log_error(where, e):
    """An unexpected error goes to data/helper.log: time, version, where, the kind of error and where in the code (no message, query text or trip text)."""
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tb = "; ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_tb(e.__traceback__)[-4:])
        with open(DATA / "helper.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {VERSION} error in {where}: {type(e).__name__} ({tb})\n")
    except OSError:
        pass


def fatal(msg):
    """A start that fails must not fail silently: it goes to data/helper.log, to the console if there is one, and to a message box when there is no console window."""
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with open(DATA / "helper.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass
    try:
        print(msg, file=sys.stderr)
    except Exception:
        pass
    if NO_CONSOLE:
        try:
            ctypes.windll.user32.MessageBoxW(0, msg[:1800] + f"\n\nThe same message is in {DATA / 'helper.log'}", "TravelAgent could not start", 0x10)
        except Exception:
            pass


def running_here():
    try:
        return json.loads(fetch(f"http://127.0.0.1:{PORT}/api/ping", 2)).get("app") == "TravelAgent"
    except Exception:
        return False


def main():
    try:
        return _run()
    except SystemExit:
        raise
    except BaseException:
        fatal("TravelAgent stopped with an error:\n" + traceback.format_exc()[-1500:])
        return 1


def _run():
    """Start-up: if a helper already runs, only open the page. Otherwise serve, start what Setup says to start, open the page, and quit when the page is gone."""
    global SRV, PORT_LOCKED
    PORT_LOCKED = True
    args = sys.argv[1:]
    url = f"http://127.0.0.1:{PORT}"
    if running_here():
        webbrowser.open(url)
        return 0
    if CFG["dev_console"] and os.name == "nt" and Path(sys.executable).name.lower() == "pythonw.exe" and "--console" not in args:
        subprocess.Popen([str(Path(sys.executable).with_name("python.exe")), str(Path(__file__).resolve()), "--console", *args], creationflags=subprocess.CREATE_NEW_CONSOLE)
        return 0
    if sys.stdout is None or sys.stderr is None:  # no console window: errors go to a file instead of nowhere
        DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(DATA / "helper.log", "a", encoding="utf-8", buffering=1)
    try:
        SRV = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        fatal(f"TravelAgent could not start: port {PORT} is in use by another program ({e.strerror or e}). Close that program, or choose another port: set TA_PORT, or put \"port\": \"9000\" (any number from 1024 to 65535) in settings.json.")
        return 1
    SRV.daemon_threads = True
    try:  # a plain termination (for example a shutdown) quits the same clean way as the Quit button
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=SRV.shutdown, daemon=True).start())
    except (ValueError, OSError):
        pass
    threading.Thread(target=ensure_services, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    if "--no-browser" not in args and not os.environ.get("TA_NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    print(f"TravelAgent {VERSION} on {url}  (trips: {TRIPS})  Ctrl+C to quit")
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        lg = DATA / "helper.log"
        if lg.exists() and lg.stat().st_size > 200_000:
            lg.replace(DATA / "helper.log.old")  # one older copy is kept
        with open(lg, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {VERSION} started\n")
    except OSError:
        pass
    try:
        SRV.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_started()
        SRV.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
