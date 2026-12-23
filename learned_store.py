"""Automatic, persistent learning - no code edits needed any week.

Every time state reports are uploaded, the driver -> state links and the school -> state knowledge they prove are
saved in data/learned.json (override the path with BT_LEARNED_PATH). The next weeks use it to place trips of drivers and
schools that were never seen before, even when that state's report is not uploaded yet. Uploaded state reports always win."""
import base64, hashlib, json, os, urllib.request, urllib.error
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parent / "data" / "learned.json"
_cache = {"key": None, "data": None}
TRUST = ("state report", "driver map", "main file hint", "Oregon school")


# ---- automatic backup in a separate GitHub branch (Streamlit Cloud wipes local files on every restart) ----
# Streamlit Cloud -> app Settings -> Secrets:   GITHUB_TOKEN = "..."   GITHUB_REPO = "owner/repo"   (GITHUB_BRANCH optional, default learned-data)
status = {"enabled": False, "last": "not configured"}


def _cfg():
    out = {}
    for k in ("GITHUB_TOKEN", "GITHUB_REPO", "GITHUB_BRANCH"):
        v = os.environ.get(k)
        if not v:
            try:
                import streamlit as st
                v = st.secrets.get(k)
            except Exception:
                v = None
        out[k] = v
    if out["GITHUB_TOKEN"] and out["GITHUB_REPO"]:
        return out["GITHUB_TOKEN"], out["GITHUB_REPO"], out["GITHUB_BRANCH"] or "learned-data"
    return None


def _http(method, url, token, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "bt-analyzer", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def _remote_get(c):
    token, repo, branch = c
    code, j = _http("GET", f"https://api.github.com/repos/{repo}/contents/learned.json?ref={branch}", token)
    if code == 200 and j.get("content"):
        return json.loads(base64.b64decode(j["content"]).decode("utf-8")), j.get("sha")
    return None, None


def _remote_put(d):
    c = _cfg()
    if not c:
        return
    token, repo, branch = c
    status["enabled"] = True
    try:
        code, _ = _http("GET", f"https://api.github.com/repos/{repo}/git/ref/heads/{branch}", token)
        if code == 404:                                   # first time: create the backup branch from the default branch
            _, info = _http("GET", f"https://api.github.com/repos/{repo}", token)
            _, ref = _http("GET", f"https://api.github.com/repos/{repo}/git/ref/heads/{info.get('default_branch', 'main')}", token)
            _http("POST", f"https://api.github.com/repos/{repo}/git/refs", token, {"ref": f"refs/heads/{branch}", "sha": ref["object"]["sha"]})
        _, sha = _remote_get(c)
        body = {"message": "learned data backup", "branch": branch, "content": base64.b64encode(json.dumps(d, ensure_ascii=False, indent=1).encode("utf-8")).decode()}
        if sha:
            body["sha"] = sha
        code, _ = _http("PUT", f"https://api.github.com/repos/{repo}/contents/learned.json", token, body)
        status["last"] = "backed up" if code in (200, 201) else f"backup failed (HTTP {code})"
    except Exception as e:
        status["last"] = f"backup failed ({type(e).__name__})"


def _remote_restore_if_missing():
    c = _cfg()
    if not c or path().exists():
        return
    status["enabled"] = True
    try:
        d, _ = _remote_get(c)
        if d and "drivers" in d:
            p = path(); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            status["last"] = "restored from backup"
    except Exception as e:
        status["last"] = f"restore failed ({type(e).__name__})"


def path():
    return Path(os.environ.get("BT_LEARNED_PATH", str(_DEFAULT)))


def _empty():
    return {"drivers": {}, "manual": {}, "schools": {}, "prices": {}, "seen": []}


def load():
    _remote_restore_if_missing()
    p = path()
    seed_p = Path(__file__).resolve().parent / "learned_seed.json"        # knowledge shipped with the app: always the base
    try:
        key = (str(p), p.stat().st_mtime_ns if p.exists() else 0, seed_p.stat().st_mtime_ns if seed_p.exists() else 0)
    except OSError:
        key = (str(p), 0, 0)
    if _cache["key"] == key:
        return _cache["data"]
    d = _empty()
    for src in (seed_p, p):                                              # the app's own learning on top of the seed
        try:
            x = json.loads(src.read_text(encoding="utf-8"))
        except Exception:
            continue
        d["drivers"].update(x.get("drivers", {})); d["manual"].update(x.get("manual", {}))
        for st_, pm in x.get("prices", {}).items():
            for paid, ag in pm.items():
                for a_, n in ag.items():
                    cur = d["prices"].setdefault(st_, {}).setdefault(paid, {})
                    cur[a_] = max(cur.get(a_, 0), n)
        for k, v in x.get("schools", {}).items():
            for s_, n in v.items():
                d["schools"].setdefault(k, {}); d["schools"][k][s_] = max(d["schools"][k].get(s_, 0), n)
        if src is p:
            d["seen"] = x.get("seen", [])
    _cache.update(key=key, data=d)
    return d


def _save(d):
    p = path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8"); tmp.replace(p)
        _cache["key"] = None
        _remote_put(d)
        return True
    except OSError:
        return False


def drivers():
    return dict(load()["drivers"])


def manual():
    return dict(load()["manual"])


def set_manual(assignments):
    """Driver -> state chosen by the user in the app. Saved for every later week."""
    d = json.loads(json.dumps(load())); d["manual"].update(assignments); return _save(d)


def restore(raw):
    """Load a backup file produced by the app (for hosts that wipe files on restart)."""
    d = json.loads(raw)
    if not isinstance(d, dict) or "drivers" not in d:
        raise ValueError("not a learned-data backup")
    return _save({**_empty(), **d})


def price_map(state):
    """First's habit of paying a fixed lower amount than the agreed price: paid -> agreed price, learned from state reports.
    Only pairs whose agreed price was the same in 90% of the cases are returned."""
    out = {}
    for paid, ag in load()["prices"].get(state, {}).items():
        tot = sum(ag.values()); top = max(ag, key=ag.get)
        if tot >= 1 and ag[top] / tot >= 0.9:
            out[round(float(paid), 2)] = float(top)
    return out


def schools():
    return load()["schools"]


def clear():
    p = path()
    if p.exists():
        p.unlink()
    _cache["key"] = None


def learn(main, state_records, state_hashes):
    """main: classified provider trips; state_records: all uploaded state-report records. Returns (new drivers, new schools) or None."""
    import classification as C
    if not len(state_records) or not state_hashes:
        return None
    sig = hashlib.sha1(("|".join(sorted(state_hashes)) + "|v13").encode()).hexdigest()
    d = json.loads(json.dumps(load()))
    if sig in d["seen"]:
        return None
    new_d = new_s = 0
    for name, sts in C.driver_evidence(state_records).items():
        if len(sts) == 1 and d["drivers"].get(name) != next(iter(sts)):
            d["drivers"][name] = next(iter(sts)); new_d += 1
    trusted = main[main.state_source.isin(TRUST)]
    for _states, _keys in ((trusted.state, trusted.trip_key), (state_records[state_records.trip_key.ne("")].state_hint, state_records[state_records.trip_key.ne("")].trip_key)):
        for s, k in zip(_states, _keys):
            k = C._school_stem(k)
            if k and s and s not in ("Unassigned", "NEEDS REVIEW"):
                if s not in d["schools"].setdefault(k, {}):
                    new_s += 1
                d["schools"][k][s] = d["schools"][k].get(s, 0) + 1
    if "claim_price" in main.columns:                    # Alaska: what First paid vs the price agreed in the state report
        ak = main[(main.state == "AK") & main.claim_price.notna() & main.main_amount.notna()]
        for paid, ag in zip(ak.main_amount.round(2), ak.claim_price.round(2)):
            cell = d["prices"].setdefault("AK", {}).setdefault(f"{paid:g}", {})
            cell[f"{ag:g}"] = cell.get(f"{ag:g}", 0) + 1
    d["seen"] = (d["seen"] + [sig])[-200:]
    _save(d)
    return new_d, new_s
