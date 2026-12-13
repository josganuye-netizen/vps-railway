#!/usr/bin/env python3
import json, os, re, secrets, string, subprocess, tempfile, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
RAILWAY_API = "https://backboard.railway.com/graphql/v2"


def gql(token, query, variables=None):
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        RAILWAY_API,
        data=payload,
        headers={
            "Authorization": f"Bearer {token.strip()}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 RailwayVPSPanel/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            if "errors" in res:
                raise RuntimeError(res["errors"][0].get("message", "GraphQL Error"))
            return res.get("data", {})
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Railway HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:200]}")


def get_railway_account(tok):
    me = gql(tok, "query { me { id name email workspaces { id name plan } } }").get("me", {})
    ws_list = me.get("workspaces") or []
    billing_info = []
    for w in ws_list:
        wid = w.get("id")
        wname = w.get("name", "Workspace")
        plan = w.get("plan", "FREE")
        extra = ""
        try:
            bd = gql(
                tok,
                "query($id: String!) { workspace(id: $id) { customer { creditBalance currentUsage } } }",
                {"id": wid},
            )
            cust = (bd.get("workspace") or {}).get("customer") or {}
            parts = []
            if cust.get("creditBalance") is not None:
                bal = cust["creditBalance"]
                parts.append(f"Sisa Kredit: ${bal:.2f}" if isinstance(bal, (int, float)) else f"Kredit: {bal}")
            if cust.get("currentUsage") is not None:
                use = cust["currentUsage"]
                parts.append(f"Terpakai: ${use:.2f}" if isinstance(use, (int, float)) else f"Terpakai: {use}")
            if parts:
                extra = " | " + " • ".join(parts)
        except Exception:
            pass
        billing_info.append(f"{wname} ({plan}{extra})")
    return {
        "name": me.get("name") or me.get("email") or "Railway User",
        "email": me.get("email", ""),
        "summary": " ; ".join(billing_info) if billing_info else "Akun Aktif",
    }


def generate_ed25519(comment="termux-railway"):
    with tempfile.TemporaryDirectory() as d:
        priv = os.path.join(d, "id_ed25519")
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-C", comment, "-f", priv],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return open(priv + ".pub").read().strip(), open(priv).read().strip()


def create_railway_vps(tok, proj_name="", root_pass="", image="ubuntu:22.04", pub_key="", setup_cmd="", extra_port=0):
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
    proj_name = re.sub(r"[^a-z0-9-]", "-", proj_name.lower()).strip("-") or f"vps-{suffix}"
    root_pass = root_pass.strip() or "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(12))

    start_cmd = (
        "bash -c 'apt-get update && "
        "DEBIAN_FRONTEND=noninteractive apt-get install -y dropbear curl wget nano git python3 procps ca-certificates && "
        "mkdir -p /etc/dropbear /root/.ssh && chmod 700 /root/.ssh && "
        "if [ -n \"$SSH_PUBKEY\" ]; then printf \"%s\\n\" \"$SSH_PUBKEY\" > /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys; fi && "
        "echo \"root:$ROOT_PASS\" | chpasswd && "
        "if [ -n \"$SETUP_CMD\" ]; then nohup bash -c \"$SETUP_CMD\" > /var/log/setup.log 2>&1 & fi && "
        "apt-get clean && rm -rf /var/lib/apt/lists/* && "
        "exec dropbear -R -F -E -K 15 -p 22'"
    )

    p_res = gql(tok, "mutation($input: ProjectCreateInput!) { projectCreate(input: $input) { id } }", {"input": {"name": proj_name}})
    proj_id = p_res["projectCreate"]["id"]

    p_info = gql(tok, "query($id: String!) { project(id: $id) { environments { edges { node { id } } } } }", {"id": proj_id})
    env_id = p_info["project"]["environments"]["edges"][0]["node"]["id"]

    s_res = gql(
        tok,
        "mutation($input: ServiceCreateInput!) { serviceCreate(input: $input) { id } }",
        {"input": {"projectId": proj_id, "name": "vps-ssh", "source": {"image": image}}},
    )
    svc_id = s_res["serviceCreate"]["id"]

    env_vars = {"ROOT_PASS": root_pass}
    if pub_key.strip():
        env_vars["SSH_PUBKEY"] = pub_key.strip()
    if setup_cmd.strip():
        env_vars["SETUP_CMD"] = setup_cmd.strip()

    gql(
        tok,
        "mutation($input: VariableCollectionUpsertInput!) { variableCollectionUpsert(input: $input) }",
        {"input": {"projectId": proj_id, "environmentId": env_id, "serviceId": svc_id, "variables": env_vars}},
    )

    gql(
        tok,
        "mutation($serviceId: String!, $environmentId: String!, $input: ServiceInstanceUpdateInput!) { serviceInstanceUpdate(serviceId: $serviceId, environmentId: $environmentId, input: $input) }",
        {"serviceId": svc_id, "environmentId": env_id, "input": {"startCommand": start_cmd}},
    )

    tcp_res = gql(
        tok,
        "mutation($input: TCPProxyCreateInput!) { tcpProxyCreate(input: $input) { domain proxyPort } }",
        {"input": {"serviceId": svc_id, "environmentId": env_id, "applicationPort": 22}},
    )
    host, port = tcp_res["tcpProxyCreate"]["domain"], tcp_res["tcpProxyCreate"]["proxyPort"]

    extra_endpoint = ""
    if extra_port and int(extra_port) > 0 and int(extra_port) != 22:
        try:
            ex_res = gql(
                tok,
                "mutation($input: TCPProxyCreateInput!) { tcpProxyCreate(input: $input) { domain proxyPort } }",
                {"input": {"serviceId": svc_id, "environmentId": env_id, "applicationPort": int(extra_port)}},
            )
            ex_px = ex_res["tcpProxyCreate"]
            extra_endpoint = f"{ex_px['domain']}:{ex_px['proxyPort']} (-> :{extra_port})"
        except Exception:
            pass

    try:
        gql(
            tok,
            "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceDeploy(serviceId: $serviceId, environmentId: $environmentId) }",
            {"serviceId": svc_id, "environmentId": env_id},
        )
    except Exception:
        pass

    return {
        "name": proj_name,
        "host": host,
        "port": port,
        "password": root_pass,
        "has_key": bool(pub_key.strip()),
        "extra_endpoint": extra_endpoint,
    }


def list_railway_vps(tok):
    data = gql(tok, "query { projects { edges { node { id name environments { edges { node { id } } } services { edges { node { id } } } } } } }")
    items = []
    for edge in data.get("projects", {}).get("edges", []):
        node = edge["node"]
        envs = node.get("environments", {}).get("edges", [])
        svcs = node.get("services", {}).get("edges", [])
        env_id = envs[0]["node"]["id"] if envs else ""
        svc_id = svcs[0]["node"]["id"] if svcs else ""
        ssh_cmd, status, rw_pass, dep_id, proxies = "Belum ada TCP Proxy", "UNKNOWN", "", "", []
        if env_id and svc_id:
            try:
                td = gql(
                    tok,
                    "query($e: String!, $s: String!) { tcpProxies(environmentId: $e, serviceId: $s) { id domain proxyPort applicationPort } }",
                    {"e": env_id, "s": svc_id},
                )
                proxies = td.get("tcpProxies", [])
                for p in proxies:
                    if int(p.get("applicationPort", 0)) == 22:
                        ssh_cmd = f"ssh -o ServerAliveInterval=15 -p {p['proxyPort']} root@{p['domain']}"
                        break
                if ssh_cmd == "Belum ada TCP Proxy" and proxies:
                    ssh_cmd = f"ssh -o ServerAliveInterval=15 -p {proxies[0]['proxyPort']} root@{proxies[0]['domain']}"
            except Exception:
                pass
            try:
                dd = gql(
                    tok,
                    "query($p: String!, $e: String!, $s: String!) { deployments(first: 1, input: { projectId: $p, environmentId: $e, serviceId: $s }) { edges { node { id status } } } }",
                    {"p": node["id"], "e": env_id, "s": svc_id},
                )
                deps = dd.get("deployments", {}).get("edges", [])
                if deps:
                    dep_id = deps[0]["node"].get("id", "")
                    status = str(deps[0]["node"].get("status", "UNKNOWN")).upper()
            except Exception:
                pass
            try:
                vd = gql(
                    tok,
                    "query($p: String!, $e: String!, $s: String!) { variables(projectId: $p, environmentId: $e, serviceId: $s) }",
                    {"p": node["id"], "e": env_id, "s": svc_id},
                )
                vmap = vd.get("variables") or {}
                if isinstance(vmap, dict):
                    rw_pass = vmap.get("ROOT_PASS", "")
            except Exception:
                pass
        items.append({
            "id": node["id"],
            "name": node["name"],
            "ssh": ssh_cmd,
            "status": status,
            "pass": rw_pass,
            "env_id": env_id,
            "svc_id": svc_id,
            "dep_id": dep_id,
            "proxies": proxies,
        })
    return items


HTML = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Railway VPS Pro Panel</title>
<style>
  :root { --bg:#0b1120; --card:#131c31; --inp:#1e293b; --txt:#f1f5f9; --mut:#94a3b8; --pri:#3b82f6; --grn:#10b981; --red:#ef4444; --amb:#f59e0b; }
  * { box-sizing:border-box; font-family:system-ui,-apple-system,sans-serif; }
  body { margin:0; background:var(--bg); color:var(--txt); padding:14px; }
  .wrap { max-width:560px; margin:0 auto; }
  h1 { font-size:20px; text-align:center; margin:6px 0 4px; color:#60a5fa; }
  .sub { text-align:center; font-size:12px; color:var(--mut); margin-bottom:14px; }
  .tabs { display:flex; gap:6px; margin-bottom:14px; background:var(--card); padding:5px; border-radius:10px; }
  .tab { flex:1; border:none; background:transparent; color:var(--mut); padding:9px 4px; border-radius:7px; font-weight:600; font-size:12px; cursor:pointer; }
  .tab.active { background:var(--pri); color:#fff; }
  .card { background:var(--card); padding:15px; border-radius:12px; border:1px solid #1e293b; margin-bottom:12px; }
  .hidden { display:none; }
  label { display:block; font-size:12px; color:var(--mut); margin:10px 0 4px; font-weight:600; }
  input, select, textarea { width:100%; padding:10px; border-radius:8px; border:1px solid #334155; background:var(--inp); color:var(--txt); font-size:13px; }
  textarea { min-height:70px; font-family:monospace; font-size:12px; }
  .btn { width:100%; padding:11px; border:none; border-radius:8px; font-weight:700; font-size:13px; cursor:pointer; margin-top:12px; }
  .btn-pri { background:var(--pri); color:#fff; }
  .btn-grn { background:var(--grn); color:#fff; }
  .btn-amb { background:var(--amb); color:#111; }
  .btn-red { background:var(--red); color:#fff; width:auto; padding:6px 10px; margin:0; font-size:11px; }
  .btn-sm { width:auto; padding:6px 10px; margin:0; font-size:11px; background:#334155; color:#fff; }
  .btn:disabled { opacity:0.6; cursor:not-allowed; }
  .box { margin-top:12px; padding:12px; border-radius:8px; background:#090d16; border:1px solid #334155; font-size:12px; word-break:break-all; line-height:1.5; }
  .ok { border-color:var(--grn); color:#6ee7b7; }
  .err { border-color:var(--red); color:#fca5a5; }
  .item { padding:11px; border-radius:8px; background:var(--inp); margin-top:10px; border:1px solid #334155; }
  .item-top { display:flex; justify-content:space-between; align-items:center; gap:6px; }
  .badge { font-size:10px; padding:2px 7px; border-radius:99px; font-weight:700; background:#334155; color:#e2e8f0; }
  .b-ok { background:#065f46; color:#6ee7b7; }
  .b-warn { background:#78350f; color:#fcd34d; }
  .b-err { background:#7f1d1d; color:#fca5a5; }
  .code { display:block; background:#090d16; padding:7px 9px; border-radius:6px; font-family:monospace; font-size:11px; margin-top:6px; color:#38bdf8; }
  .btn-row { display:flex; gap:6px; margin-top:8px; flex-wrap:wrap; }
  .px-tag { display:inline-block; background:#0f172a; border:1px solid #334155; padding:3px 7px; border-radius:6px; font-family:monospace; font-size:11px; color:#a7f3d0; margin:4px 4px 0 0; cursor:pointer; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Railway VPS Pro Panel</h1>
  <div class="sub">Auto SSH • Extra TCP Port • Auto Setup • Credit Monitor</div>

  <div class="tabs">
    <button class="tab active" onclick="showTab('create',this)">Buat VPS</button>
    <button class="tab" onclick="showTab('list',this)">List VPS</button>
    <button class="tab" onclick="showTab('token',this)">Token & Saldo</button>
    <button class="tab" onclick="showTab('key',this)">SSH Key</button>
  </div>

  <!-- TAB BUAT VPS -->
  <div id="tab-create" class="card">
    <label>Pilih Token Akun Railway</label>
    <select id="c-token"></select>

    <label>OS Image</label>
    <select id="c-image">
      <option value="ubuntu:22.04">Ubuntu 22.04 LTS</option>
      <option value="debian:12">Debian 12 (Bookworm)</option>
    </select>

    <label>Preset Auto-Setup (Opsional)</label>
    <select id="c-preset" onchange="applyPreset()">
      <option value="">-- Hanya SSH Root (Default) --</option>
      <option value="cf">Install Cloudflared Tunnel</option>
      <option value="xray">Install Xray-core Terbaru</option>
      <option value="custom">Tulis Perintah Bash Sendiri</option>
    </select>
    <textarea id="c-setup" class="hidden" placeholder="Contoh: apt-get install -y tmux htop"></textarea>

    <label>Buka Port TCP Tambahan (Opsional, misal: 443 atau 8443)</label>
    <input id="c-port" type="number" placeholder="Kosongkan jika hanya butuh port 22 SSH">

    <label>SSH Public Key (Opsional - Login Tanpa Password)</label>
    <input id="c-pubkey" placeholder="ssh-ed25519 AAAA... (otomatis terisi jika generate)">

    <label>Nama Project VPS (Opsional)</label>
    <input id="c-name" placeholder="Otomatis jika dikosongkan">

    <label>Password Root (Opsional)</label>
    <input id="c-pass" placeholder="Acak otomatis jika dikosongkan">

    <button class="btn btn-grn" id="btn-create" onclick="createVPS()">Buat VPS Sekarang</button>
    <div id="create-res"></div>
  </div>

  <!-- TAB LIST VPS -->
  <div id="tab-list" class="card hidden">
    <label>Pilih Token Akun Railway</label>
    <select id="l-token"></select>
    <button class="btn btn-pri" id="btn-list" onclick="loadVPS()">Refresh Daftar VPS</button>
    <div id="list-res"></div>
  </div>

  <!-- TAB TOKEN & SALDO -->
  <div id="tab-token" class="card hidden">
    <label>Label Akun (misal: akun1)</label>
    <input id="tok-nama" placeholder="Nama bebas">
    <label>Railway Account API Token</label>
    <input id="tok-val" type="password" placeholder="Tempel token dari railway.com/account/tokens">
    <button class="btn btn-pri" id="btn-tok" onclick="addToken()">Simpan & Cek Saldo Akun</button>
    <div id="tok-res"></div>
    <div id="tok-list" style="margin-top:12px;"></div>
  </div>

  <!-- TAB SSH KEY -->
  <div id="tab-key" class="card hidden">
    <p style="font-size:12px;color:var(--mut);margin-top:0;">Generate SSH Key Ed25519 untuk login ke semua VPS Railway dari Termux tanpa mengetik password.</p>
    <button class="btn btn-pri" onclick="genKey()">Generate SSH Key Baru</button>
    <div id="key-res"></div>
  </div>
</div>

<script>
const LS_TOK = 'rw_pro_tokens_v1';
const LS_PUB = 'rw_pro_pubkey_v1';

function getTokens() {
  try { return JSON.parse(localStorage.getItem(LS_TOK)) || {}; } catch { return {}; }
}
function setTokens(o) { localStorage.setItem(LS_TOK, JSON.stringify(o)); }

function showTab(name, el) {
  ['create','list','token','key'].forEach(t => document.getElementById('tab-'+t).classList.add('hidden'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-'+name).classList.remove('hidden');
  el.classList.add('active');
  if (name === 'list' && document.getElementById('l-token').value) loadVPS();
}

function applyPreset() {
  const v = document.getElementById('c-preset').value;
  const box = document.getElementById('c-setup');
  if (!v) { box.classList.add('hidden'); box.value = ''; return; }
  box.classList.remove('hidden');
  if (v === 'cf') box.value = 'curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared';
  else if (v === 'xray') box.value = 'bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install';
  else box.value = '';
}

function refreshTokens() {
  const all = getTokens();
  const keys = Object.keys(all);
  ['c-token','l-token'].forEach(id => {
    const sel = document.getElementById(id);
    sel.innerHTML = keys.length
      ? keys.map(k => `<option value="${k}">${k} — ${all[k].summary || 'Aktif'}</option>`).join('')
      : `<option value="">-- Tambah token di tab Token & Saldo --</option>`;
  });
  const listDiv = document.getElementById('tok-list');
  if (!keys.length) {
    listDiv.innerHTML = '<div class="box" style="color:var(--mut)">Belum ada token Railway tersimpan.</div>';
    return;
  }
  listDiv.innerHTML = keys.map(k => `
    <div class="item">
      <div class="item-top">
        <b>${k}</b>
        <div class="btn-row" style="margin:0;">
          <button class="btn btn-sm" onclick="recheckToken('${k}')">Cek Saldo</button>
          <button class="btn btn-red" onclick="delToken('${k}')">Hapus</button>
        </div>
      </div>
      <div style="font-size:11px;color:#6ee7b7;margin-top:4px;">${all[k].summary || 'Token tersimpan'}</div>
    </div>`).join('');
}

async function api(url, body) {
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), 30000);
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
      signal: ctrl.signal
    });
    return await r.json();
  } finally {
    clearTimeout(tid);
  }
}

async function addToken() {
  const name = document.getElementById('tok-nama').value.trim();
  const token = document.getElementById('tok-val').value.trim();
  const resBox = document.getElementById('tok-res');
  const btn = document.getElementById('btn-tok');
  if (!name || !token) return;
  btn.disabled = true; btn.innerText = 'Memeriksa Token & Saldo...';
  try {
    const r = await api('/api/verify', { token });
    if (r.ok) {
      const all = getTokens();
      all[name] = { token, summary: r.summary, user: r.name };
      setTokens(all);
      resBox.innerHTML = `<div class="box ok"><b>${r.name}</b> valid!<br>${r.summary}</div>`;
      document.getElementById('tok-nama').value = '';
      document.getElementById('tok-val').value = '';
      refreshTokens();
    } else {
      resBox.innerHTML = `<div class="box err">${r.error}</div>`;
    }
  } catch (e) {
    resBox.innerHTML = `<div class="box err">Gagal terhubung: ${e.message}</div>`;
  } finally {
    btn.disabled = false; btn.innerText = 'Simpan & Cek Saldo Akun';
  }
}

async function recheckToken(name) {
  const all = getTokens();
  if (!all[name]) return;
  const resBox = document.getElementById('tok-res');
  resBox.innerHTML = `<div class="box">Mengecek ulang saldo <b>${name}</b>...</div>`;
  try {
    const r = await api('/api/verify', { token: all[name].token });
    if (r.ok) {
      all[name].summary = r.summary;
      setTokens(all);
      refreshTokens();
      resBox.innerHTML = `<div class="box ok"><b>${name}</b>: ${r.summary}</div>`;
    } else {
      resBox.innerHTML = `<div class="box err">${r.error}</div>`;
    }
  } catch (e) {
    resBox.innerHTML = `<div class="box err">${e.message}</div>`;
  }
}

function delToken(name) {
  const all = getTokens();
  delete all[name];
  setTokens(all);
  refreshTokens();
}

function copyText(txt, msg) {
  navigator.clipboard.writeText(txt);
  alert(msg || 'Disalin!');
}

async function createVPS() {
  const tname = document.getElementById('c-token').value;
  const all = getTokens();
  const resBox = document.getElementById('create-res');
  if (!tname || !all[tname]) {
    resBox.innerHTML = '<div class="box err">Pilih atau tambahkan token Railway terlebih dahulu!</div>';
    return;
  }
  const btn = document.getElementById('btn-create');
  btn.disabled = true; btn.innerText = 'Membuat VPS & Membuka Port...';
  resBox.innerHTML = '<div class="box">Menyiapkan project, container & TCP proxy...</div>';
  try {
    const r = await api('/api/create', {
      token: all[tname].token,
      image: document.getElementById('c-image').value,
      pubkey: document.getElementById('c-pubkey').value,
      name: document.getElementById('c-name').value,
      password: document.getElementById('c-pass').value,
      setup_cmd: document.getElementById('c-setup').value,
      extra_port: parseInt(document.getElementById('c-port').value || '0', 10)
    });
    if (r.ok) {
      const d = r.data;
      const ssh = `ssh -o ServerAliveInterval=15 -p ${d.port} root@${d.host}`;
      const exHtml = d.extra_endpoint ? `<br><b>Port Tambahan:</b> <code>${d.extra_endpoint}</code>` : '';
      resBox.innerHTML = `<div class="box ok">
        <b>VPS Railway Berhasil Dibuat!</b><br>
        Project: <code>${d.name}</code> | Pass: <code>${d.password}</code>${exHtml}
        <span class="code">${ssh}</span>
        <div class="btn-row">
          <button class="btn btn-sm" onclick="copyText('${ssh}','Command SSH disalin!')">Copy SSH</button>
          <button class="btn btn-sm" onclick="copyText('${d.password}','Password disalin!')">Copy Password</button>
        </div>
        <div style="margin-top:6px;color:var(--mut);font-size:11px;">Tunggu ±45 detik sampai install dropbear selesai sebelum login SSH.</div>
      </div>`;
    } else {
      resBox.innerHTML = `<div class="box err">${r.error}</div>`;
    }
  } catch (e) {
    resBox.innerHTML = `<div class="box err">${e.message}</div>`;
  } finally {
    btn.disabled = false; btn.innerText = 'Buat VPS Sekarang';
  }
}

async function loadVPS() {
  const tname = document.getElementById('l-token').value;
  const all = getTokens();
  const resBox = document.getElementById('list-res');
  if (!tname || !all[tname]) {
    resBox.innerHTML = '<div class="box err">Belum ada token Railway dipilih.</div>';
    return;
  }
  const btn = document.getElementById('btn-list');
  btn.disabled = true; btn.innerText = 'Memuat...';
  try {
    const r = await api('/api/list', { token: all[tname].token });
    if (r.ok) {
      if (!r.items.length) {
        resBox.innerHTML = '<div class="box">Tidak ada VPS aktif di akun ini.</div>';
      } else {
        resBox.innerHTML = r.items.map(it => {
          const bCls = it.status === 'SUCCESS' ? 'b-ok' : (it.status === 'CRASHED' || it.status === 'FAILED' ? 'b-err' : 'b-warn');
          const pxHtml = (it.proxies || []).map(p =>
            `<span class="px-tag" onclick="copyText('${p.domain}:${p.proxyPort}','Endpoint port ${p.applicationPort} disalin!')">:${p.applicationPort} → ${p.domain}:${p.proxyPort}</span>`
          ).join('');
          return `<div class="item">
            <div class="item-top">
              <div><b>${it.name}</b> <span class="badge ${bCls}">${it.status}</span></div>
              <button class="btn btn-red" onclick="delVPS('${it.id}')">Hapus</button>
            </div>
            <span class="code">${it.ssh}</span>
            <div>${pxHtml}</div>
            <div class="btn-row">
              <button class="btn btn-sm" onclick="copyText('${it.ssh}','Command SSH disalin!')">Copy SSH</button>
              ${it.pass ? `<button class="btn btn-sm" onclick="copyText('${it.pass}','Password disalin!')">Copy Pass</button>` : ''}
              <button class="btn btn-sm" onclick="openExtraPort('${it.env_id}','${it.svc_id}')">+ Port TCP</button>
              <button class="btn btn-sm" onclick="actVPS('restart','${it.dep_id}','${it.env_id}','${it.svc_id}')">Restart</button>
              <button class="btn btn-sm" onclick="actVPS('redeploy','${it.dep_id}','${it.env_id}','${it.svc_id}')">Redeploy</button>
            </div>
          </div>`;
        }).join('');
      }
    } else {
      resBox.innerHTML = `<div class="box err">${r.error}</div>`;
    }
  } catch (e) {
    resBox.innerHTML = `<div class="box err">${e.message}</div>`;
  } finally {
    btn.disabled = false; btn.innerText = 'Refresh Daftar VPS';
  }
}

async function openExtraPort(envId, svcId) {
  const p = prompt('Masukkan nomor port internal kontainer yang ingin dibuka (contoh: 443, 8080, 8443):');
  if (!p || isNaN(parseInt(p, 10))) return;
  const tname = document.getElementById('l-token').value;
  const token = getTokens()[tname].token;
  const r = await api('/api/open-port', { token, env_id: envId, svc_id: svcId, port: parseInt(p, 10) });
  if (r.ok) {
    copyText(`${r.domain}:${r.proxyPort}`, `Port ${p} dibuka di ${r.domain}:${r.proxyPort} (sudah disalin)!`);
    loadVPS();
  } else {
    alert('Gagal buka port: ' + r.error);
  }
}

async function actVPS(action, depId, envId, svcId) {
  const tname = document.getElementById('l-token').value;
  const token = getTokens()[tname].token;
  const r = await api('/api/action', { token, action, dep_id: depId, env_id: envId, svc_id: svcId });
  if (r.ok) { alert('Berhasil memicu ' + action); loadVPS(); }
  else alert('Gagal: ' + r.error);
}

async function delVPS(id) {
  if (!confirm('Hapus permanen project VPS ini?')) return;
  const tname = document.getElementById('l-token').value;
  const token = getTokens()[tname].token;
  const r = await api('/api/delete', { token, id });
  if (r.ok) loadVPS(); else alert('Gagal hapus: ' + r.error);
}

async function genKey() {
  const resBox = document.getElementById('key-res');
  resBox.innerHTML = '<div class="box">Membuat pasangan SSH Key Ed25519...</div>';
  const r = await api('/api/keygen', {});
  if (r.ok) {
    localStorage.setItem(LS_PUB, r.pub);
    document.getElementById('c-pubkey').value = r.pub;
    const cmd = `mkdir -p ~/.ssh && cat << 'EOF' > ~/.ssh/id_ed25519\n${r.priv}\nEOF\nchmod 600 ~/.ssh/id_ed25519`;
    resBox.innerHTML = `<div class="box ok">
      <b>SSH Key Dibuat & Otomatis Dipasang di Form Buat VPS!</b>
      <span class="code">${r.pub}</span>
      <div style="margin-top:8px;color:var(--txt);">Jalankan perintah ini di Termux sekali saja:</div>
      <textarea readonly style="margin-top:4px;height:110px;">${cmd}</textarea>
      <button class="btn btn-sm" style="margin-top:6px;" onclick="copyText(\`${cmd.replace(/`/g,'\\`')}\`,'Command Termux disalin!')">Copy Command Termux</button>
    </div>`;
  } else {
    resBox.innerHTML = `<div class="box err">${r.error}</div>`;
  }
}

refreshTokens();
const savedPub = localStorage.getItem(LS_PUB);
if (savedPub) document.getElementById('c-pubkey').value = savedPub;
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def send_json(self, obj, status=200):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        raw = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            tok = body.get("token", "").strip()

            if self.path == "/api/verify":
                info = get_railway_account(tok)
                self.send_json({"ok": True, **info})

            elif self.path == "/api/create":
                data = create_railway_vps(
                    tok,
                    proj_name=body.get("name", ""),
                    root_pass=body.get("password", ""),
                    image=body.get("image", "ubuntu:22.04"),
                    pub_key=body.get("pubkey", ""),
                    setup_cmd=body.get("setup_cmd", ""),
                    extra_port=body.get("extra_port", 0),
                )
                self.send_json({"ok": True, "data": data})

            elif self.path == "/api/list":
                self.send_json({"ok": True, "items": list_railway_vps(tok)})

            elif self.path == "/api/open-port":
                res = gql(
                    tok,
                    "mutation($input: TCPProxyCreateInput!) { tcpProxyCreate(input: $input) { domain proxyPort } }",
                    {"input": {"serviceId": body["svc_id"], "environmentId": body["env_id"], "applicationPort": int(body["port"])}},
                )
                px = res["tcpProxyCreate"]
                self.send_json({"ok": True, "domain": px["domain"], "proxyPort": px["proxyPort"]})

            elif self.path == "/api/action":
                act = body.get("action")
                if act == "restart" and body.get("dep_id"):
                    gql(tok, "mutation($id: String!) { deploymentRestart(id: $id) }", {"id": body["dep_id"]})
                else:
                    gql(
                        tok,
                        "mutation($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }",
                        {"serviceId": body["svc_id"], "environmentId": body["env_id"]},
                    )
                self.send_json({"ok": True})

            elif self.path == "/api/delete":
                gql(tok, "mutation($id: String!) { projectDelete(id: $id) }", {"id": body["id"]})
                self.send_json({"ok": True})

            elif self.path == "/api/keygen":
                pub, priv = generate_ed25519()
                self.send_json({"ok": True, "pub": pub, "priv": priv})

            else:
                self.send_json({"ok": False, "error": "Endpoint tidak ditemukan"}, 404)
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 200)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Railway VPS Pro Panel running on 0.0.0.0:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
