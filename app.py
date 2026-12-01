#!/usr/bin/env python3
import json, os, re, secrets, string, subprocess, tempfile, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RAILWAY_API = "https://backboard.railway.com/graphql/v2"
WOKKU_API = "https://wokku.cloud/api/v1"
WOKKU_TEMPLATE_REPO = os.environ.get("WOKKU_TEMPLATE_REPO", "josganuye-netizen/vps-railway")
PORT = int(os.environ.get("PORT", 8080))
OPENAPI_CACHE = None

def gql(token, query, variables=None):
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        RAILWAY_API, data=payload,
        headers={"Authorization": f"Bearer {token.strip()}", "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 MultiVPS/2.1"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            if "errors" in res:
                raise RuntimeError(res["errors"][0].get("message", "GraphQL Error"))
            return res.get("data", {})
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Railway HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:200]}")

def wokku_req(token, path, method="GET", data=None):
    raw = json.dumps(data).encode("utf-8") if data is not None else None
    headers = {"Authorization": f"Bearer {token.strip()}", "Accept": "application/json", "User-Agent": "Mozilla/5.0 MultiVPS/2.1"}
    if raw is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{WOKKU_API}{path}", data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            txt = resp.read().decode("utf-8").strip()
            return json.loads(txt) if txt else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Wokku HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:220]}")

def get_wokku_spec():
    global OPENAPI_CACHE
    if OPENAPI_CACHE is not None:
        return OPENAPI_CACHE
    try:
        req = urllib.request.Request(f"{WOKKU_API}/openapi.yaml", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            OPENAPI_CACHE = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        OPENAPI_CACHE = ""
    return OPENAPI_CACHE

def deploy_wokku_vps(tok, app_name, root_pass):
    servers_res = wokku_req(tok, "/servers")
    servers = servers_res if isinstance(servers_res, list) else servers_res.get("servers") or servers_res.get("data") or []
    server_id = servers[0].get("id", "") if servers and isinstance(servers[0], dict) else ""
    create_payload = {"name": app_name}
    if server_id:
        create_payload["server_id"] = server_id
    wokku_req(tok, "/apps", method="POST", data=create_payload)

    env_dict = {"CONTAINER_MODE": "vps", "WEB_USER": "root", "WEB_PASS": root_pass}
    for cfg_path, cfg_body in [
        (f"/apps/{app_name}/config", env_dict),
        (f"/apps/{app_name}/config", {"config": env_dict}),
        (f"/apps/{app_name}/env", env_dict),
    ]:
        try:
            wokku_req(tok, cfg_path, method="POST", data=cfg_body)
            break
        except Exception:
            try:
                wokku_req(tok, cfg_path, method="PATCH", data=cfg_body)
                break
            except Exception:
                pass

    spec = get_wokku_spec()
    gh_candidates = [
        m.replace("{id}", app_name).replace("{name}", app_name).replace("{app}", app_name)
        for m in re.findall(r"(/apps/\{[^}]+\}/[a-zA-Z0-9_/-]+)", spec)
        if any(k in m for k in ("github", "git", "repo", "deploy", "source"))
    ]
    default_paths = [f"/apps/{app_name}/github", f"/apps/{app_name}/github_repo", f"/apps/{app_name}/deploy", f"/apps/{app_name}"]
    for p in list(dict.fromkeys(gh_candidates + default_paths)):
        for method in ("POST", "PATCH", "PUT"):
            for payload in (
                {"github_repo": WOKKU_TEMPLATE_REPO, "branch": "main"},
                {"repo": WOKKU_TEMPLATE_REPO, "branch": "main"},
                {"repository": WOKKU_TEMPLATE_REPO, "branch": "main"},
            ):
                try:
                    wokku_req(tok, p, method=method, data=payload)
                    return True
                except Exception:
                    pass
    return False

def generate_ed25519(comment="vps-panel"):
    with tempfile.TemporaryDirectory() as d:
        priv_path = os.path.join(d, "id_ed25519")
        subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-C", comment, "-f", priv_path], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return open(priv_path + ".pub").read().strip(), open(priv_path).read().strip()

HTML_PAGE = """<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>VPS Cloud Generator</title>
<style>
  * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
  body { margin: 0; background: #0f172a; color: #f8fafc; padding: 14px; }
  .wrap { max-width: 540px; margin: 0 auto; }
  h2 { text-align: center; font-size: 20px; margin: 4px 0; color: #38bdf8; }
  .sub { text-align: center; font-size: 12px; color: #94a3b8; margin-bottom: 14px; }
  .tabs { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; background: #1e293b; padding: 5px; border-radius: 12px; margin-bottom: 14px; }
  .tab-btn { padding: 9px 4px; border: none; border-radius: 8px; background: transparent; color: #94a3b8; font-weight: 600; font-size: 12px; cursor: pointer; }
  .tab-btn.active { background: #3b82f6; color: #fff; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 16px; display: none; }
  .card.active { display: block; }
  .sec-title { font-size: 14px; font-weight: 700; color: #38bdf8; margin: 14px 0 6px; border-top: 1px solid #334155; padding-top: 12px; }
  .sec-title:first-child { margin-top: 0; border-top: none; padding-top: 0; }
  label { display: block; font-size: 12px; color: #94a3b8; margin: 10px 0 5px; }
  input, select, textarea { width: 100%; padding: 10px 12px; border-radius: 9px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; font-size: 13px; }
  textarea { font-family: monospace; font-size: 11px; resize: vertical; }
  .btn { width: 100%; padding: 11px; margin-top: 12px; border: none; border-radius: 9px; background: #3b82f6; color: #fff; font-weight: 700; font-size: 13px; cursor: pointer; display: inline-block; text-align: center; text-decoration: none; }
  .btn:disabled { opacity: 0.6; }
  .btn-green { background: #10b981; }
  .btn-purple { background: #8b5cf6; }
  .btn-red { background: #ef4444; padding: 7px 11px; width: auto; margin-top: 0; font-size: 12px; }
  .btn-copy { background: #475569; padding: 6px 10px; width: auto; margin-top: 6px; font-size: 12px; margin-right: 4px; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
  .box { margin-top: 12px; padding: 12px; border-radius: 10px; background: #0f172a; border: 1px solid #334155; font-size: 12.5px; word-break: break-all; line-height: 1.5; }
  .err { border-color: #ef4444; color: #fca5a5; }
  .ok { border-color: #10b981; color: #6ee7b7; }
  .warn { border-color: #f59e0b; color: #fcd34d; }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 11px; background: #0f172a; border: 1px solid #334155; border-radius: 10px; margin-top: 10px; }
  .item-info { font-size: 12.5px; line-height: 1.45; }
  .badge { display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 10px; font-weight: 700; margin-right: 6px; }
  .b-rw { background: #1d4ed8; color: #dbeafe; }
  .b-wk { background: #047857; color: #d1fae5; }
  code { background: #1e293b; padding: 2px 6px; border-radius: 5px; color: #38bdf8; font-size: 11.5px; }
</style>
</head>
<body>
<div class="wrap">
  <h2>VPS Cloud Generator</h2>
  <div class="sub">Railway (SSH) &bull; Wokku Cloud (Web Terminal) &bull; SSH Key</div>
  <div class="tabs">
    <button class="tab-btn active" onclick="openTab('buat', this)">Buat VPS</button>
    <button class="tab-btn" onclick="openTab('daftar', this)">List VPS</button>
    <button class="tab-btn" onclick="openTab('token', this)">Token</button>
    <button class="tab-btn" onclick="openTab('akun', this)">Daftar & Key</button>
  </div>
  <div id="tab-buat" class="card active">
    <label>Pilih Provider Cloud</label>
    <select id="buat-prov" onchange="onProvChange()">
      <option value="railway">VPS Railway (Ubuntu/Debian + SSH TCP)</option>
      <option value="wokku">VPS Wokku Cloud (Debian + Web Terminal)</option>
    </select>
    <label>Pilih Token Akun</label>
    <select id="buat-token"></select>
    <div id="wrap-os">
      <label>OS Image</label>
      <select id="buat-os">
        <option value="ubuntu:22.04">Ubuntu 22.04 LTS</option>
        <option value="debian:12">Debian 12 (Bookworm)</option>
      </select>
    </div>
    <label>Nama VPS / Project (Opsional)</label>
    <input type="text" id="buat-nama" placeholder="Otomatis jika dikosongkan">
    <label>Password Root (Opsional)</label>
    <input type="text" id="buat-pass" placeholder="Acak otomatis jika dikosongkan">
    <button class="btn btn-green" id="btn-create" onclick="createVPS()">Buat VPS Sekarang</button>
    <div id="buat-res"></div>
  </div>
  <div id="tab-daftar" class="card">
    <label>Pilih Provider Cloud</label>
    <select id="daftar-prov" onchange="refreshTokens(); loadVPS();">
      <option value="railway">VPS Railway</option>
      <option value="wokku">VPS Wokku Cloud</option>
    </select>
    <label>Pilih Token Akun</label>
    <select id="daftar-token" onchange="loadVPS()"></select>
    <button class="btn" onclick="loadVPS()">Refresh Daftar VPS</button>
    <div id="daftar-list"></div>
  </div>
  <div id="tab-token" class="card">
    <label>Provider Cloud</label>
    <select id="tok-prov" onchange="updateTokenHint()">
      <option value="railway">Railway</option>
      <option value="wokku">Wokku Cloud</option>
    </select>
    <label>Label Akun (misal: akun1)</label>
    <input type="text" id="tok-nama" placeholder="akun1">
    <label id="tok-lbl">Token Railway (Workspace / Account Token)</label>
    <input type="password" id="tok-val" placeholder="rlwy_wksp_...">
    <button class="btn" id="btn-tok" onclick="addToken()">Simpan & Verifikasi Token</button>
    <div id="tok-res"></div>
    <div id="tok-list" style="margin-top:14px;"></div>
  </div>
  <div id="tab-akun" class="card">
    <div class="sec-title">1. Daftar Akun & Ambil API Token</div>
    <div class="box" style="margin-top:6px;">
      <b>Wokku Cloud (Gratis 3 App):</b><br>
      Daftar akun lalu ambil API Token dan simpan di tab <b>Token</b>.
      <div class="grid-2">
        <a class="btn btn-green" style="margin-top:4px;" href="https://wokku.cloud" target="_blank">Daftar Wokku</a>
        <a class="btn" style="margin-top:4px;" href="https://wokku.cloud/dashboard/profile" target="_blank">Ambil Token Wokku</a>
      </div>
    </div>
    <div class="box">
      <b>Railway (Trial Kredit):</b><br>
      Daftar akun (disarankan via GitHub) lalu buat <b>Workspace Token</b> dan simpan di tab <b>Token</b>.
      <div class="grid-2">
        <a class="btn btn-purple" style="margin-top:4px;" href="https://railway.com" target="_blank">Daftar Railway</a>
        <a class="btn" style="margin-top:4px;" href="https://railway.com/account/tokens" target="_blank">Ambil Token Railway</a>
      </div>
    </div>
    <div class="sec-title">2. Generator Key SSH (Ed25519)</div>
    <label>Nama / Label Key SSH</label>
    <input type="text" id="ssh-label" value="termux-hp">
    <label>Otomatis Pasang Public Key ke Akun Wokku (Opsional)</label>
    <select id="ssh-wokku-tok"></select>
    <button class="btn btn-green" id="btn-genkey" onclick="genSSHKey()">Generate Key SSH Sekarang</button>
    <div id="ssh-res"></div>
  </div>
</div>
<script>
const STORAGE_KEY = "multivps_tokens_v2";
function getTokens() {
  try {
    let raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (!raw) {
      const old = JSON.parse(localStorage.getItem("rw_public_tokens_v1") || "{}");
      raw = { railway: old, wokku: {} };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(raw));
    }
    raw.railway = raw.railway || {}; raw.wokku = raw.wokku || {};
    return raw;
  } catch { return { railway: {}, wokku: {} }; }
}
function setTokens(obj) { localStorage.setItem(STORAGE_KEY, JSON.stringify(obj)); }
function openTab(name, el) {
  document.querySelectorAll('.card').forEach(c => c.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  el.classList.add('active');
  refreshTokens();
  if (name === 'daftar') loadVPS();
}
function onProvChange() {
  document.getElementById('wrap-os').style.display = document.getElementById('buat-prov').value === 'railway' ? 'block' : 'none';
  refreshTokens();
}
function updateTokenHint() {
  const prov = document.getElementById('tok-prov').value;
  document.getElementById('tok-lbl').innerText = prov === 'railway' ? 'Token Railway (Workspace / Account Token)' : 'API Token Wokku (wokku.cloud/dashboard/profile)';
  document.getElementById('tok-val').placeholder = prov === 'railway' ? 'rlwy_wksp_...' : 'Tempel Wokku API Token';
}
function copyText(txt) { navigator.clipboard.writeText(txt); alert('Berhasil disalin!'); }
async function api(path, body) {
  const r = await fetch(path, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
  return await r.json();
}
function refreshTokens() {
  const all = getTokens();
  const bProv = document.getElementById('buat-prov').value;
  const dProv = document.getElementById('daftar-prov').value;
  const bKeys = Object.keys(all[bProv] || {});
  document.getElementById('buat-token').innerHTML = bKeys.length ? bKeys.map(k => `<option value="${k}">${k}</option>`).join('') : `<option value="">-- Tambah token ${bProv.toUpperCase()} di tab Token --</option>`;
  const dKeys = Object.keys(all[dProv] || {});
  document.getElementById('daftar-token').innerHTML = dKeys.length ? dKeys.map(k => `<option value="${k}">${k}</option>`).join('') : `<option value="">-- Belum ada token ${dProv.toUpperCase()} --</option>`;
  const wKeys = Object.keys(all.wokku || {});
  document.getElementById('ssh-wokku-tok').innerHTML = '<option value="">-- Hanya Generate (Jangan Upload) --</option>' + wKeys.map(k => `<option value="${k}">Upload ke Wokku: ${k}</option>`).join('');
  let html = "";
  for (const prov of ['railway', 'wokku']) {
    for (const [k, v] of Object.entries(all[prov] || {})) {
      const masked = v.length > 14 ? v.slice(0, 10) + "..." + v.slice(-4) : "****";
      const badge = prov === 'railway' ? '<span class="badge b-rw">RAILWAY</span>' : '<span class="badge b-wk">WOKKU</span>';
      html += `<div class="item"><div class="item-info">${badge}<b>${k}</b><br><code>${masked}</code></div><button class="btn btn-red" onclick="delToken('${prov}', '${k}')">Hapus</button></div>`;
    }
  }
  document.getElementById('tok-list').innerHTML = html || '<div class="box">Belum ada token tersimpan di browser ini.</div>';
}
async function addToken() {
  const provider = document.getElementById('tok-prov').value;
  const name = document.getElementById('tok-nama').value.trim();
  const token = document.getElementById('tok-val').value.trim();
  const resBox = document.getElementById('tok-res');
  const btn = document.getElementById('btn-tok');
  if (!name || !token) return;
  btn.disabled = true; btn.innerText = 'Memverifikasi...';
  const r = await api('/api/verify', { provider, token });
  btn.disabled = false; btn.innerText = 'Simpan & Verifikasi Token';
  if (r.ok) {
    const all = getTokens(); all[provider][name] = token; setTokens(all);
    resBox.innerHTML = `<div class="box ok">Token ${provider.toUpperCase()} <b>${name}</b> valid & tersimpan!</div>`;
    document.getElementById('tok-nama').value = ''; document.getElementById('tok-val').value = '';
    refreshTokens();
  } else { resBox.innerHTML = `<div class="box err">${r.error}</div>`; }
}
function delToken(provider, name) {
  if (!confirm('Hapus token ' + name + '?')) return;
  const all = getTokens(); delete all[provider][name]; setTokens(all); refreshTokens();
}
async function genSSHKey() {
  const label = document.getElementById('ssh-label').value.trim() || 'termux-hp';
  const wKey = document.getElementById('ssh-wokku-tok').value;
  const wokkuToken = wKey ? (getTokens().wokku || {})[wKey] : '';
  const box = document.getElementById('ssh-res');
  const btn = document.getElementById('btn-genkey');
  btn.disabled = true; btn.innerText = 'Membuat Key SSH...';
  const r = await api('/api/ssh-key/generate', { label, wokku_token: wokkuToken });
  btn.disabled = false; btn.innerText = 'Generate Key SSH Sekarang';
  if (r.ok) {
    window._lastPub = r.public_key; window._lastPriv = r.private_key;
    window._lastTermux = `mkdir -p ~/.ssh && cat << 'EOF' > ~/.ssh/id_ed25519\n${r.private_key}\nEOF\nchmod 600 ~/.ssh/id_ed25519`;
    const st = wKey ? (r.wokku_uploaded ? `<div style="color:#6ee7b7;margin-bottom:8px;"><b>[OK]</b> Public Key terpasang di Wokku <b>${wKey}</b>!</div>` : `<div style="color:#fcd34d;margin-bottom:8px;"><b>[Info]</b> Gagal auto-upload (${r.wokku_error}), tempel manual.</div>`) : '';
    box.innerHTML = `<div class="box ok">${st}<b>Public Key:</b><textarea rows="2" readonly>${r.public_key}</textarea><button class="btn btn-copy" onclick="copyText(window._lastPub)">Copy Public Key</button><label style="margin-top:8px;">Private Key:</label><textarea rows="4" readonly>${r.private_key}</textarea><button class="btn btn-copy" onclick="copyText(window._lastPriv)">Copy Private Key</button><button class="btn btn-copy" onclick="copyText(window._lastTermux)">Copy Perintah Termux</button></div>`;
  } else { box.innerHTML = `<div class="box err">${r.error}</div>`; }
}
async function createVPS() {
  const provider = document.getElementById('buat-prov').value;
  const key = document.getElementById('buat-token').value;
  const token = (getTokens()[provider] || {})[key];
  const image = document.getElementById('buat-os').value;
  const name = document.getElementById('buat-nama').value.trim();
  const password = document.getElementById('buat-pass').value.trim();
  const box = document.getElementById('buat-res');
  const btn = document.getElementById('btn-create');
  if (!token) { box.innerHTML = `<div class="box err">Tambah token ${provider.toUpperCase()} dulu di tab Token.</div>`; return; }
  btn.disabled = true; btn.innerText = 'Memproses Deploy VPS...';
  box.innerHTML = `<div class="box">Sedang membuat container di ${provider.toUpperCase()}...</div>`;
  const r = await api('/api/vps/create', { provider, token, image, name, password });
  btn.disabled = false; btn.innerText = 'Buat VPS Sekarang';
  if (r.ok && provider === 'railway') {
    const cmd = `ssh -o ServerAliveInterval=15 -p ${r.port} root@${r.host}`;
    box.innerHTML = `<div class="box ok"><b>VPS Railway Berhasil Dibuat!</b><br><br>Host: <code>${r.host}</code><br>Port: <code>${r.port}</code><br>User: <code>root</code><br>Pass: <code>${r.password}</code><br><br><code>${cmd}</code><br><button class="btn btn-copy" onclick="copyText('${cmd}')">Copy Perintah SSH</button><button class="btn btn-copy" onclick="copyText('${r.password}')">Copy Password</button><div style="margin-top:8px;font-size:12px;color:#94a3b8;">Tunggu ±45 detik sebelum login agar instalasi SSH selesai.</div></div>`;
  } else if (r.ok && provider === 'wokku') {
    const note = r.auto_deployed ? 'Tunggu ±60 detik sampai Wokku selesai build, lalu buka URL di atas.' : `App <b>${r.app_name}</b> & password sudah dibuat! Jika build belum jalan otomatis, hubungkan repo <code>${r.repo}</code> di dashboard Wokku.`;
    box.innerHTML = `<div class="box ${r.auto_deployed ? 'ok' : 'warn'}"><b>VPS Wokku Berhasil Dibuat!</b><br><br>Web Terminal: <a href="${r.url}" target="_blank" style="color:#38bdf8;">${r.url}</a><br>User: <code>root</code><br>Pass: <code>${r.password}</code><br><br><button class="btn btn-copy" onclick="copyText('${r.url}')">Copy URL</button><button class="btn btn-copy" onclick="copyText('${r.password}')">Copy Password</button><div style="margin-top:8px;font-size:12px;color:#94a3b8;">${note}</div></div>`;
  } else { box.innerHTML = `<div class="box err">${r.error}</div>`; }
}
async function loadVPS() {
  const provider = document.getElementById('daftar-prov').value;
  const key = document.getElementById('daftar-token').value;
  const token = (getTokens()[provider] || {})[key];
  const list = document.getElementById('daftar-list');
  if (!token) { list.innerHTML = '<div class="box">Pilih atau tambah token terlebih dahulu.</div>'; return; }
  list.innerHTML = '<div class="box">Memuat daftar VPS...</div>';
  const r = await api('/api/vps/list', { provider, token });
  if (!r.ok) { list.innerHTML = `<div class="box err">${r.error}</div>`; return; }
  if (!r.items.length) { list.innerHTML = '<div class="box">Tidak ada VPS/App di akun ini.</div>'; return; }
  list.innerHTML = r.items.map(it => `<div class="item"><div class="item-info"><b>${it.name}</b><br><code>${it.access}</code><br><button class="btn btn-copy" onclick="copyText('${it.access}')">Copy Akses</button></div><button class="btn btn-red" onclick="delVPS('${provider}', '${key}', '${it.id}', '${it.name}')">Hapus</button></div>`).join('');
}
async function delVPS(provider, key, id, name) {
  const token = (getTokens()[provider] || {})[key];
  if (!token || !confirm('Hapus permanen ' + name + '?')) return;
  await api('/api/vps/delete', { provider, token, id }); loadVPS();
}
refreshTokens();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args): pass
    def send_json(self, data, status=200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if self.path == "/":
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        prov = body.get("provider", "railway")
        tok = body.get("token", "").strip()
        try:
            if self.path == "/api/ssh-key/generate":
                label = re.sub(r"[^a-zA-Z0-9._@-]", "-", body.get("label", "termux-hp")) or "termux-hp"
                pub, priv = generate_ed25519(label)
                wtok = body.get("wokku_token", "").strip()
                w_ok, w_err = False, ""
                if wtok:
                    for payload in ({"name": label, "public_key": pub}, {"title": label, "key": pub}, {"public_key": pub}):
                        try:
                            wokku_req(wtok, "/ssh-keys", method="POST", data=payload)
                            w_ok = True; break
                        except Exception as e:
                            w_err = str(e)
                self.send_json({"ok": True, "public_key": pub, "private_key": priv, "wokku_uploaded": w_ok, "wokku_error": w_err})
                return
            if not tok:
                raise RuntimeError("Token wajib diisi")
            if self.path == "/api/verify":
                wokku_req(tok, "/apps") if prov == "wokku" else gql(tok, "query { projects(first: 1) { edges { node { id } } } }")
                self.send_json({"ok": True})
            elif self.path == "/api/vps/create":
                suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
                raw_name = re.sub(r"[^a-z0-9-]", "-", (body.get("name") or "").lower()).strip("-")
                proj_name = raw_name or f"vps-{suffix}"
                root_pass = body.get("password") or "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(12))
                if prov == "wokku":
                    auto_ok = deploy_wokku_vps(tok, proj_name, root_pass)
                    self.send_json({"ok": True, "app_name": proj_name, "url": f"https://{proj_name}.wokku.app", "password": root_pass, "auto_deployed": auto_ok, "repo": WOKKU_TEMPLATE_REPO})
                    return
                image = body.get("image") or "ubuntu:22.04"
                start_cmd = "bash -c 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y dropbear curl wget nano git python3 procps && mkdir -p /etc/dropbear && echo \"root:$ROOT_PASS\" | chpasswd && apt-get clean && rm -rf /var/lib/apt/lists/* && exec dropbear -R -F -E -K 15 -p 22'"
                p_res = gql(tok, "mutation($input: ProjectCreateInput!) { projectCreate(input: $input) { id } }", {"input": {"name": proj_name}})
                proj_id = p_res["projectCreate"]["id"]
                p_info = gql(tok, "query($id: String!) { project(id: $id) { environments { edges { node { id } } } } }", {"id": proj_id})
                env_id = p_info["project"]["environments"]["edges"][0]["node"]["id"]
                s_res = gql(tok, "mutation($input: ServiceCreateInput!) { serviceCreate(input: $input) { id } }", {"input": {"projectId": proj_id, "name": "vps-ssh", "source": {"image": image}}})
                svc_id = s_res["serviceCreate"]["id"]
                gql(tok, "mutation($input: VariableCollectionUpsertInput!) { variableCollectionUpsert(input: $input) }", {"input": {"projectId": proj_id, "environmentId": env_id, "serviceId": svc_id, "variables": {"ROOT_PASS": root_pass}}})
                gql(tok, "mutation($serviceId: String!, $environmentId: String!, $input: ServiceInstanceUpdateInput!) { serviceInstanceUpdate(serviceId: $serviceId, environmentId: $environmentId, input: $input) }", {"serviceId": svc_id, "environmentId": env_id, "input": {"startCommand": start_cmd}})
                tcp_res = gql(tok, "mutation($input: TCPProxyCreateInput!) { tcpProxyCreate(input: $input) { domain proxyPort } }", {"input": {"serviceId": svc_id, "environmentId": env_id, "applicationPort": 22}})
                host, port = tcp_res["tcpProxyCreate"]["domain"], tcp_res["tcpProxyCreate"]["proxyPort"]
                try:
                    gql(tok, "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceDeploy(serviceId: $serviceId, environmentId: $environmentId) }", {"serviceId": svc_id, "environmentId": env_id})
                except Exception:
                    try:
                        gql(tok, "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }", {"serviceId": svc_id, "environmentId": env_id})
                    except Exception:
                        pass
                self.send_json({"ok": True, "host": host, "port": port, "password": root_pass})
            elif self.path == "/api/vps/list":
                if prov == "wokku":
                    res = wokku_req(tok, "/apps")
                    apps = res if isinstance(res, list) else res.get("apps") or res.get("data") or []
                    self.send_json({"ok": True, "items": [{"id": a.get("name") or a.get("id"), "name": a.get("name") or a.get("id"), "access": a.get("url") or f"https://{a.get('name') or a.get('id')}.wokku.app"} for a in apps]})
                    return
                data = gql(tok, "query { projects { edges { node { id name environments { edges { node { id } } } services { edges { node { id } } } } } } }")
                items = []
                for edge in data.get("projects", {}).get("edges", []):
                    node = edge["node"]
                    envs, svcs = node.get("environments", {}).get("edges", []), node.get("services", {}).get("edges", [])
                    ssh_str = "Belum ada TCP Proxy"
                    if envs and svcs:
                        try:
                            td = gql(tok, "query($e: String!, $s: String!) { tcpProxies(environmentId: $e, serviceId: $s) { domain proxyPort } }", {"e": envs[0]["node"]["id"], "s": svcs[0]["node"]["id"]})
                            px = td.get("tcpProxies", [])
                            if px:
                                ssh_str = f"ssh -o ServerAliveInterval=15 -p {px[0]['proxyPort']} root@{px[0]['domain']}"
                        except Exception:
                            pass
                    items.append({"id": node["id"], "name": node["name"], "access": ssh_str})
                self.send_json({"ok": True, "items": items})
            elif self.path == "/api/vps/delete":
                wokku_req(tok, f"/apps/{body['id']}", method="DELETE") if prov == "wokku" else gql(tok, "mutation($id: String!) { projectDelete(id: $id) }", {"id": body["id"]})
                self.send_json({"ok": True})
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)})

if __name__ == "__main__":
    print(f"Multi-Cloud VPS UI running on 0.0.0.0:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
