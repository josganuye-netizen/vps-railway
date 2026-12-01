#!/usr/bin/env python3
import json, os, secrets, string, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_URL = "https://backboard.railway.com/graphql/v2"
PORT = int(os.environ.get("PORT", 8080))

def gql(token, query, variables=None):
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token.strip()}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 Wokku-RailwayPublic/1.0"
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            if "errors" in res:
                raise RuntimeError(res["errors"][0].get("message", "GraphQL Error"))
            return res.get("data", {})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {e.code}: {body[:200]}")

HTML_PAGE = """<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Railway VPS Generator</title>
<style>
  * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
  body { margin: 0; background: #0f172a; color: #f8fafc; padding: 16px; }
  .wrap { max-width: 520px; margin: 0 auto; }
  h2 { text-align: center; font-size: 20px; margin: 4px 0 6px; color: #38bdf8; }
  .sub { text-align: center; font-size: 12px; color: #94a3b8; margin-bottom: 16px; }
  .tabs { display: flex; gap: 6px; background: #1e293b; padding: 6px; border-radius: 12px; margin-bottom: 16px; }
  .tab-btn { flex: 1; padding: 10px 6px; border: none; border-radius: 8px; background: transparent; color: #94a3b8; font-weight: 600; font-size: 13px; cursor: pointer; }
  .tab-btn.active { background: #3b82f6; color: #fff; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 16px; display: none; }
  .card.active { display: block; }
  label { display: block; font-size: 12px; color: #94a3b8; margin: 10px 0 5px; }
  input, select { width: 100%; padding: 11px 12px; border-radius: 9px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; font-size: 14px; }
  .btn { width: 100%; padding: 12px; margin-top: 14px; border: none; border-radius: 9px; background: #3b82f6; color: #fff; font-weight: 700; font-size: 14px; cursor: pointer; }
  .btn:disabled { opacity: 0.6; }
  .btn-green { background: #10b981; }
  .btn-red { background: #ef4444; padding: 7px 12px; width: auto; margin-top: 0; font-size: 12px; }
  .btn-copy { background: #475569; padding: 6px 10px; width: auto; margin-top: 6px; font-size: 12px; }
  .box { margin-top: 14px; padding: 12px; border-radius: 10px; background: #0f172a; border: 1px solid #334155; font-size: 13px; word-break: break-all; }
  .err { border-color: #ef4444; color: #fca5a5; }
  .ok { border-color: #10b981; color: #6ee7b7; }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 12px; background: #0f172a; border: 1px solid #334155; border-radius: 10px; margin-top: 10px; }
  .item-info { font-size: 13px; line-height: 1.45; }
  code { background: #1e293b; padding: 2px 6px; border-radius: 5px; color: #38bdf8; font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <h2>Railway VPS Generator</h2>
  <div class="sub">Deploy Container Ubuntu / Debian + Auto SSH</div>

  <div class="tabs">
    <button class="tab-btn active" onclick="openTab('buat', this)">Buat VPS</button>
    <button class="tab-btn" onclick="openTab('daftar', this)">Daftar VPS</button>
    <button class="tab-btn" onclick="openTab('token', this)">Token Saya</button>
  </div>

  <div id="tab-buat" class="card active">
    <label>Pilih Token Railway</label>
    <select id="buat-token"></select>

    <label>OS Image</label>
    <select id="buat-os">
      <option value="ubuntu:22.04">Ubuntu 22.04 LTS</option>
      <option value="debian:12">Debian 12 (Bookworm)</option>
    </select>

    <label>Nama Project (Opsional)</label>
    <input type="text" id="buat-nama" placeholder="Otomatis jika dikosongkan">

    <label>Password Root (Opsional)</label>
    <input type="text" id="buat-pass" placeholder="Acak otomatis jika dikosongkan">

    <button class="btn btn-green" id="btn-create" onclick="createVPS()">Buat VPS Sekarang</button>
    <div id="buat-res"></div>
  </div>

  <div id="tab-daftar" class="card">
    <label>Pilih Token Railway</label>
    <select id="daftar-token" onchange="loadVPS()"></select>
    <button class="btn" onclick="loadVPS()">Refresh Daftar VPS</button>
    <div id="daftar-list"></div>
  </div>

  <div id="tab-token" class="card">
    <label>Label Akun (misal: akun1)</label>
    <input type="text" id="tok-nama" placeholder="akun1">

    <label>Token Railway (Workspace / Account Token)</label>
    <input type="password" id="tok-val" placeholder="rlwy_wksp_...">

    <button class="btn" id="btn-tok" onclick="addToken()">Simpan & Verifikasi Token</button>
    <div id="tok-res"></div>
    <div id="tok-list" style="margin-top:14px;"></div>
    <div class="box" style="font-size:12px;color:#94a3b8;">
      Privasi: Token hanya disimpan di penyimpanan browser (localStorage) perangkat kamu sendiri, tidak disimpan di server.
    </div>
  </div>
</div>

<script>
const STORAGE_KEY = "rw_public_tokens_v1";

function getTokens() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}"); }
  catch { return {}; }
}

function setTokens(obj) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(obj));
}

function openTab(name, el) {
  document.querySelectorAll('.card').forEach(c => c.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  el.classList.add('active');
  if (name === 'daftar') loadVPS();
}

function copyText(txt) {
  navigator.clipboard.writeText(txt);
  alert('Disalin: ' + txt);
}

async function api(path, body) {
  const r = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)
  });
  return await r.json();
}

function refreshTokens() {
  const data = getTokens();
  const keys = Object.keys(data);
  ['buat-token', 'daftar-token'].forEach(id => {
    const sel = document.getElementById(id);
    sel.innerHTML = keys.length
      ? keys.map(k => `<option value="${k}">${k}</option>`).join('')
      : '<option value="">-- Tambah token dulu di tab Token Saya --</option>';
  });
  document.getElementById('tok-list').innerHTML = keys.length ? keys.map(k => {
    const v = data[k];
    const masked = v.length > 16 ? v.slice(0, 12) + "..." + v.slice(-4) : "****";
    return `
      <div class="item">
        <div class="item-info"><b>${k}</b><br><code>${masked}</code></div>
        <button class="btn btn-red" onclick="delToken('${k}')">Hapus</button>
      </div>`;
  }).join('') : '<div class="box">Belum ada token tersimpan di browser ini.</div>';
}

async function addToken() {
  const name = document.getElementById('tok-nama').value.trim();
  const token = document.getElementById('tok-val').value.trim();
  const resBox = document.getElementById('tok-res');
  const btn = document.getElementById('btn-tok');
  if (!name || !token) return;
  btn.disabled = true; btn.innerText = 'Memverifikasi...';
  const r = await api('/api/verify', { token });
  btn.disabled = false; btn.innerText = 'Simpan & Verifikasi Token';
  if (r.ok) {
    const data = getTokens();
    data[name] = token;
    setTokens(data);
    resBox.innerHTML = `<div class="box ok">Token <b>${name}</b> valid & tersimpan di browser!</div>`;
    document.getElementById('tok-nama').value = '';
    document.getElementById('tok-val').value = '';
    refreshTokens();
  } else {
    resBox.innerHTML = `<div class="box err">${r.error}</div>`;
  }
}

function delToken(name) {
  if (!confirm('Hapus token ' + name + ' dari browser ini?')) return;
  const data = getTokens();
  delete data[name];
  setTokens(data);
  refreshTokens();
}

async function createVPS() {
  const key = document.getElementById('buat-token').value;
  const token = getTokens()[key];
  const image = document.getElementById('buat-os').value;
  const name = document.getElementById('buat-nama').value.trim();
  const password = document.getElementById('buat-pass').value.trim();
  const box = document.getElementById('buat-res');
  const btn = document.getElementById('btn-create');
  if (!token) { box.innerHTML = '<div class="box err">Tambah token dulu di tab Token Saya.</div>'; return; }
  btn.disabled = true; btn.innerText = 'Membuat Container & SSH...';
  box.innerHTML = '<div class="box">Sedang memproses ke API Railway (±5 detik)...</div>';
  const r = await api('/api/vps/create', { token, image, name, password });
  btn.disabled = false; btn.innerText = 'Buat VPS Sekarang';
  if (r.ok) {
    const cmd = `ssh -p ${r.port} root@${r.host}`;
    box.innerHTML = `
      <div class="box ok">
        <b>VPS Berhasil Dibuat!</b><br><br>
        Host: <code>${r.host}</code><br>
        Port: <code>${r.port}</code><br>
        User: <code>root</code><br>
        Pass: <code>${r.password}</code><br><br>
        <code>${cmd}</code><br>
        <button class="btn btn-copy" onclick="copyText('${cmd}')">Copy Perintah SSH</button>
        <button class="btn btn-copy" onclick="copyText('${r.password}')">Copy Password</button>
        <div style="margin-top:8px;font-size:12px;color:#94a3b8;">Tunggu ±45 detik sebelum login agar instalasi SSH selesai.</div>
      </div>`;
  } else {
    box.innerHTML = `<div class="box err">${r.error}</div>`;
  }
}

async function loadVPS() {
  const key = document.getElementById('daftar-token').value;
  const token = getTokens()[key];
  const list = document.getElementById('daftar-list');
  if (!token) { list.innerHTML = '<div class="box">Pilih atau tambah token terlebih dahulu.</div>'; return; }
  list.innerHTML = '<div class="box">Memuat daftar VPS...</div>';
  const r = await api('/api/vps/list', { token });
  if (!r.ok) { list.innerHTML = `<div class="box err">${r.error}</div>`; return; }
  if (!r.items.length) { list.innerHTML = '<div class="box">Tidak ada project/VPS di akun ini.</div>'; return; }
  list.innerHTML = r.items.map(it => `
    <div class="item">
      <div class="item-info">
        <b>${it.name}</b><br>
        <code>${it.ssh}</code><br>
        ${it.ssh.startsWith('ssh') ? `<button class="btn btn-copy" onclick="copyText('${it.ssh}')">Copy SSH</button>` : ''}
      </div>
      <button class="btn btn-red" onclick="delVPS('${key}', '${it.id}', '${it.name}')">Hapus</button>
    </div>
  `).join('');
}

async function delVPS(key, id, name) {
  const token = getTokens()[key];
  if (!token || !confirm('Hapus permanen VPS ' + name + '?')) return;
  await api('/api/vps/delete', { token, id });
  loadVPS();
}

refreshTokens();
</script>
</body>
</html>
"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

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
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        tok = body.get("token", "").strip()

        try:
            if not tok:
                raise RuntimeError("Token Railway wajib diisi")

            if self.path == "/api/verify":
                gql(tok, "query { projects(first: 1) { edges { node { id } } } }")
                self.send_json({"ok": True})

            elif self.path == "/api/vps/create":
                suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
                proj_name = body.get("name") or f"vps-{suffix}"
                root_pass = body.get("password") or "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(12))
                image = body.get("image") or "ubuntu:22.04"

                start_cmd = (
                    "bash -c 'apt-get update && "
                    "DEBIAN_FRONTEND=noninteractive apt-get install -y dropbear curl wget nano git python3 procps && "
                    "mkdir -p /etc/dropbear && "
                    "echo \"root:$ROOT_PASS\" | chpasswd && "
                    "exec dropbear -R -F -E -p 22'"
                )

                p_res = gql(tok, "mutation($input: ProjectCreateInput!) { projectCreate(input: $input) { id } }", {"input": {"name": proj_name}})
                proj_id = p_res["projectCreate"]["id"]

                p_info = gql(tok, "query($id: String!) { project(id: $id) { environments { edges { node { id } } } } }", {"id": proj_id})
                env_id = p_info["project"]["environments"]["edges"][0]["node"]["id"]

                s_res = gql(tok, "mutation($input: ServiceCreateInput!) { serviceCreate(input: $input) { id } }", {"input": {"projectId": proj_id, "name": "vps-ssh", "source": {"image": image}}})
                svc_id = s_res["serviceCreate"]["id"]

                gql(tok, "mutation($input: VariableCollectionUpsertInput!) { variableCollectionUpsert(input: $input) }", {"input": {"projectId": proj_id, "environmentId": env_id, "serviceId": svc_id, "variables": {"ROOT_PASS": root_pass}}})
                gql(tok, "mutation($serviceId: String!, $environmentId: String!, $input: ServiceInstanceUpdateInput!) { serviceInstanceUpdate(serviceId: $serviceId, environmentId: $environmentId, input: $input) }", {"serviceId": svc_id, "environmentId": env_id, "input": {"startCommand": start_cmd}})

                tcp_res = gql(tok, "mutation($input: TCPProxyCreateInput!) { tcpProxyCreate(input: $input) { domain proxyPort } }", {"input": {"serviceId": svc_id, "environmentId": env_id, "applicationPort": 22}})
                host = tcp_res["tcpProxyCreate"]["domain"]
                port = tcp_res["tcpProxyCreate"]["proxyPort"]

                try:
                    gql(tok, "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceDeploy(serviceId: $serviceId, environmentId: $environmentId) }", {"serviceId": svc_id, "environmentId": env_id})
                except Exception:
                    try:
                        gql(tok, "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }", {"serviceId": svc_id, "environmentId": env_id})
                    except Exception:
                        pass

                self.send_json({"ok": True, "host": host, "port": port, "password": root_pass})

            elif self.path == "/api/vps/list":
                data = gql(tok, "query { projects { edges { node { id name environments { edges { node { id } } } services { edges { node { id } } } } } } }")
                items = []
                for edge in data.get("projects", {}).get("edges", []):
                    node = edge["node"]
                    envs = node.get("environments", {}).get("edges", [])
                    svcs = node.get("services", {}).get("edges", [])
                    ssh_str = "Belum ada TCP Proxy"
                    if envs and svcs:
                        try:
                            td = gql(tok, "query($e: String!, $s: String!) { tcpProxies(environmentId: $e, serviceId: $s) { domain proxyPort } }", {"e": envs[0]["node"]["id"], "s": svcs[0]["node"]["id"]})
                            px = td.get("tcpProxies", [])
                            if px:
                                ssh_str = f"ssh -p {px[0]['proxyPort']} root@{px[0]['domain']}"
                        except Exception:
                            pass
                    items.append({"id": node["id"], "name": node["name"], "ssh": ssh_str})
                self.send_json({"ok": True, "items": items})

            elif self.path == "/api/vps/delete":
                gql(tok, "mutation($id: String!) { projectDelete(id: $id) }", {"id": body["id"]})
                self.send_json({"ok": True})

        except Exception as e:
            self.send_json({"ok": False, "error": str(e)})

if __name__ == "__main__":
    print(f"Public Railway UI running on 0.0.0.0:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
