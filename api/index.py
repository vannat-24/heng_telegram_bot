import html
import sys
from pathlib import Path
from urllib.parse import quote

ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from aiogram import Bot, Dispatcher
from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from config import (
    ABA_INFO,
    ACLEDA_INFO,
    ACLEDA_LINK,
    ADMIN_CONTACT,
    BOT_TOKEN,
    BOT_USERNAME,
    CHANNEL_ID,
    CRON_SECRET,
    PLANS,
    WEBHOOK_SECRET,
    WING_INFO,
)
from database import (
    add_auto_reply,
    add_story,
    delete_auto_reply,
    get_all_stories,
    get_setting,
    get_stats,
    get_user_message,
    init_db,
    list_all_members,
    list_auto_replies,
    list_recent_messages,
    mark_message_replied,
    revoke_subscription,
    set_setting,
)
from fsm_storage import DatabaseStorage
from handlers import admin, user
from scheduler import run_expired_check, run_reminders_check

app = FastAPI(title="VIP Story Bot â€” Telegram Launcher & Auto-Reply Dashboard")
_db_initialized = False

dp = Dispatcher(storage=DatabaseStorage())
dp.include_router(admin.router)
dp.include_router(user.router)


class AutoReplyIn(BaseModel):
    keyword: str
    reply_text: str


class ReplyMessageIn(BaseModel):
    reply_text: str


class StoryIn(BaseModel):
    title: str
    description: str = ""


class SettingsIn(BaseModel):
    bot_token: str | None = None
    bot_username: str | None = None
    gemini_api_key: str | None = None
    ai_enabled: str | None = None
    ai_system_prompt: str | None = None


async def _ensure_db() -> None:
    global _db_initialized
    if not _db_initialized:
        await init_db()
        _db_initialized = True


def _require_admin_secret(x_admin_secret: str | None) -> None:
    if CRON_SECRET and x_admin_secret != CRON_SECRET:
        raise HTTPException(status_code=403, detail="Invalid admin secret")


async def _build_bot() -> Bot:
    token = (await get_setting("bot_token", "")).strip() or BOT_TOKEN
    if not token or token == "YOUR_BOT_TOKEN_HERE":
        raise HTTPException(status_code=500, detail="BOT_TOKEN is not configured")
    return Bot(token=token)


@app.get("/api/admin/members")
async def api_list_members(x_admin_secret: str | None = Header(default=None)) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    stats = await get_stats()
    members = await list_all_members()
    return {"stats": stats, "members": members}


@app.post("/api/admin/members/{user_id}/grant/{plan_code}")
async def api_grant_member(
    user_id: int,
    plan_code: str,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    if plan_code not in PLANS:
        raise HTTPException(status_code=400, detail="Invalid plan code")
    await _ensure_db()
    bot = await _build_bot()
    try:
        expires_at, invite_link, notified = await admin.activate_user_subscription(
            bot, user_id, plan_code
        )
    finally:
        await bot.session.close()
    return {
        "ok": True,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "invite_link": invite_link,
        "notified": notified,
    }


@app.post("/api/admin/members/{user_id}/revoke")
async def api_revoke_member(
    user_id: int,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    await revoke_subscription(user_id)
    bot = await _build_bot()
    try:
        await bot.ban_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        await bot.unban_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
    except Exception:
        pass
    finally:
        await bot.session.close()
    return {"ok": True}


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard() -> HTMLResponse:
    page = """<!DOCTYPE html>
<html lang="km">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Admin Dashboard — គ្រប់គ្រងសមាជិក VIP</title>
  <style>
    :root { --bg:#0b1120; --card:#1e293b; --surface:#111827; --text:#f8fafc; --muted:#94a3b8; --primary:#38bdf8; --green:#22c55e; --amber:#f59e0b; --red:#ef4444; --border:#334155; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); padding:18px; }
    .wrap { max-width:1100px; margin:0 auto; }
    .top { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:18px; }
    h1 { margin:0; font-size:1.25rem; }
    .row { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    input, select { background:var(--surface); color:var(--text); border:1px solid var(--border); border-radius:10px; padding:9px 12px; font-size:0.9rem; }
    .btn { background:var(--primary); color:#0b1120; font-weight:700; border:none; border-radius:10px; padding:9px 14px; cursor:pointer; font-size:0.86rem; }
    .btn-sm { padding:5px 9px; font-size:0.78rem; border-radius:8px; }
    .btn-danger { background:rgba(239,68,68,.18); color:var(--red); border:1px solid rgba(239,68,68,.4); }
    .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin-bottom:18px; }
    .stat { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:14px; }
    .stat-label { color:var(--muted); font-size:0.8rem; }
    .stat-val { font-size:1.4rem; font-weight:800; color:var(--primary); margin-top:4px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:16px; overflow-x:auto; }
    table { width:100%; border-collapse:collapse; font-size:0.88rem; }
    th, td { text-align:left; padding:10px 8px; border-bottom:1px solid var(--border); white-space:nowrap; }
    th { color:var(--muted); font-weight:600; }
    .pill { padding:3px 9px; border-radius:999px; font-size:0.75rem; font-weight:700; }
    .p-active { background:rgba(34,197,94,.16); color:var(--green); }
    .p-pending { background:rgba(245,158,11,.16); color:var(--amber); }
    .p-off { background:rgba(239,68,68,.16); color:var(--red); }
    .p-none { background:rgba(148,163,184,.16); color:var(--muted); }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <h1>📊 Admin Dashboard — សមាជិក Group រឿង VIP</h1>
      <div class="row">
        <input id="secret" type="password" placeholder="Admin Secret (CRON_SECRET)..." />
        <button class="btn" onclick="saveAndLoad()">ផ្ទុកទិន្នន័យ</button>
      </div>
    </div>

    <div class="stats" id="stats"></div>

    <div class="card">
      <div class="row" style="margin-bottom:12px;">
        <input id="search" placeholder="ស្វែងរក User ID / ឈ្មោះ / Username..." oninput="renderTable()" style="flex:1;min-width:220px;" />
        <select id="filter" onchange="renderTable()">
          <option value="all">ទាំងអស់</option>
          <option value="active">🟢 កំពុងដំណើរការ (Active)</option>
          <option value="pending_join">⏳ រង់ចាំចូល Group</option>
          <option value="off">🔴 ផុតកំណត់ / ដកសិទ្ធិ</option>
        </select>
      </div>
      <table>
        <thead>
          <tr>
            <th>User ID</th>
            <th>ឈ្មោះ / Username</th>
            <th>គម្រោង</th>
            <th>ស្ថានភាព</th>
            <th>ចាប់ផ្តើម</th>
            <th>ផុតកំណត់</th>
            <th>សកម្មភាព</th>
          </tr>
        </thead>
        <tbody id="tbody"><tr><td colspan="7" style="color:#94a3b8;">សូមបញ្ចូល Admin Secret ដើម្បីមើលព័ត៌មានសមាជិក។</td></tr></tbody>
      </table>
    </div>
  </div>

  <script>
    let allMembers = [];
    const secEl = document.getElementById('secret');
    secEl.value = localStorage.getItem('story_bot_admin_secret') || '';

    function esc(s) {
      return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    function fmtDate(iso) {
      if (!iso) return '—';
      return iso.replace('T', ' ').slice(0, 16);
    }

    function getStatusKey(m) {
      if (!m.plan) return 'none';
      if (m.status === 'pending_join') return 'pending_join';
      if (m.is_active === 1 && m.expires_at && new Date(m.expires_at) > new Date()) return 'active';
      return 'off';
    }

    async function saveAndLoad() {
      const s = secEl.value.trim();
      localStorage.setItem('story_bot_admin_secret', s);
      const res = await fetch('/api/admin/members', { headers: { 'X-Admin-Secret': s } });
      if (!res.ok) {
        document.getElementById('tbody').innerHTML = '<tr><td colspan="7" style="color:#ef4444;">❌ Admin Secret មិនត្រឹមត្រូវទេ។</td></tr>';
        return;
      }
      const data = await res.json();
      allMembers = data.members || [];
      const pendingJoinCount = allMembers.filter(m => getStatusKey(m) === 'pending_join').length;
      const st = data.stats || {};
      document.getElementById('stats').innerHTML = `
        <div class="stat"><div class="stat-label">👥 Users សរុប</div><div class="stat-val">${st.total_users || 0}</div></div>
        <div class="stat"><div class="stat-label">🟢 កំពុង Active</div><div class="stat-val">${st.active_subs || 0}</div></div>
        <div class="stat"><div class="stat-label">⏳ រង់ចាំចូល Group</div><div class="stat-val">${pendingJoinCount}</div></div>
        <div class="stat"><div class="stat-label">🔔 ជិតផុត (3 ថ្ងៃ)</div><div class="stat-val">${st.expiring_soon || 0}</div></div>
        <div class="stat"><div class="stat-label">💰 ចំណូលសរុប</div><div class="stat-val">$${Number(st.revenue || 0).toFixed(2)}</div></div>
      `;
      renderTable();
    }

    function renderTable() {
      const q = (document.getElementById('search').value || '').toLowerCase();
      const f = document.getElementById('filter').value;
      const rows = allMembers.filter(m => {
        const sk = getStatusKey(m);
        if (f !== 'all' && sk !== f) return false;
        const hay = `${m.user_id} ${m.full_name || ''} ${m.username || ''}`.toLowerCase();
        return hay.includes(q);
      });
      if (!rows.length) {
        document.getElementById('tbody').innerHTML = '<tr><td colspan="7" style="color:#94a3b8;">មិនមានទិន្នន័យសមាជិកទេ។</td></tr>';
        return;
      }
      document.getElementById('tbody').innerHTML = rows.map(m => {
        const sk = getStatusKey(m);
        const badge = sk === 'active' ? '<span class="pill p-active">🟢 Active</span>'
          : sk === 'pending_join' ? '<span class="pill p-pending">⏳ រង់ចាំចូល</span>'
          : sk === 'off' ? '<span class="pill p-off">🔴 ផុត/ដកសិទ្ធិ</span>'
          : '<span class="pill p-none">មិនទាន់ទិញ</span>';
        const name = `${esc(m.full_name || '—')} ${m.username ? '(@' + esc(m.username) + ')' : ''}`;
        return `<tr>
          <td><code>${m.user_id}</code></td>
          <td>${name}</td>
          <td>${esc(m.plan || '—')}</td>
          <td>${badge}</td>
          <td>${fmtDate(m.started_at)}</td>
          <td>${fmtDate(m.expires_at)}</td>
          <td>
            <button class="btn btn-sm" onclick="grantMember(${m.user_id}, '1m')">+1m</button>
            <button class="btn btn-sm" onclick="grantMember(${m.user_id}, '3m')">+3m</button>
            <button class="btn btn-sm btn-danger" onclick="revokeMember(${m.user_id})">Kick</button>
          </td>
        </tr>`;
      }).join('');
    }

    async function grantMember(uid, plan) {
      const s = secEl.value.trim();
      await fetch(`/api/admin/members/${uid}/grant/${plan}`, { method: 'POST', headers: { 'X-Admin-Secret': s } });
      saveAndLoad();
    }

    async function revokeMember(uid) {
      if (!confirm('ដកសិទ្ធិ និង Kick សមាជិកនេះមែនទេ?')) return;
      const s = secEl.value.trim();
      await fetch(`/api/admin/members/${uid}/revoke`, { method: 'POST', headers: { 'X-Admin-Secret': s } });
      saveAndLoad();
    }

    if (secEl.value) saveAndLoad();
  </script>
</body>
</html>"""
    return HTMLResponse(content=page)


@app.get("/api/admin/replies")
async def api_list_replies(x_admin_secret: str | None = Header(default=None)) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    return {"items": await list_auto_replies()}


@app.post("/api/admin/replies")
async def api_add_reply(
    payload: AutoReplyIn,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    rule_id = await add_auto_reply(payload.keyword, payload.reply_text)
    return {"ok": True, "id": rule_id}


@app.delete("/api/admin/replies/{rule_id}")
async def api_delete_reply(
    rule_id: int,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    ok = await delete_auto_reply(rule_id)
    return {"ok": ok}


@app.get("/api/admin/messages")
async def api_list_messages(x_admin_secret: str | None = Header(default=None)) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    return {"items": await list_recent_messages(limit=30)}


@app.post("/api/admin/messages/{msg_id}/reply")
async def api_reply_message(
    msg_id: int,
    payload: ReplyMessageIn,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    record = await get_user_message(msg_id)
    if not record:
        raise HTTPException(status_code=404, detail="Message not found")

    bot = await _build_bot()
    try:
        await bot.send_message(
            chat_id=record["user_id"],
            text=f"ðŸ’¬ <b>áž€áž¶ážšáž†áŸ’áž›áž¾áž™ážáž”áž–áž¸ AdmináŸ–</b>\n\n{payload.reply_text}",
            parse_mode="HTML",
        )
    finally:
        await bot.session.close()

    await mark_message_replied(msg_id, payload.reply_text)
    return {"ok": True}


@app.post("/api/admin/stories")
async def api_add_story(
    payload: StoryIn,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    story_id = await add_story(payload.title, payload.description)
    return {"ok": True, "id": story_id}


def _mask_secret(val: str) -> str:
    if len(val) <= 6:
        return "â€¢â€¢â€¢â€¢"
    return "â€¢â€¢â€¢â€¢" + val[-4:]


@app.get("/api/admin/settings")
async def api_get_settings(x_admin_secret: str | None = Header(default=None)) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    bot_token = (await get_setting("bot_token", "")).strip() or BOT_TOKEN
    gemini_key = (await get_setting("gemini_api_key", "")).strip()
    return {
        "bot_token_configured": bool(bot_token),
        "bot_token_masked": _mask_secret(bot_token) if bot_token else "",
        "bot_username": (await get_setting("bot_username", "")).strip() or BOT_USERNAME,
        "gemini_configured": bool(gemini_key),
        "gemini_masked": _mask_secret(gemini_key) if gemini_key else "",
        "ai_enabled": await get_setting("ai_enabled", "1"),
        "ai_system_prompt": await get_setting("ai_system_prompt", ""),
    }


@app.post("/api/admin/settings")
async def api_save_settings(
    payload: SettingsIn,
    x_admin_secret: str | None = Header(default=None),
) -> dict:
    _require_admin_secret(x_admin_secret)
    await _ensure_db()
    if payload.bot_token:
        await set_setting("bot_token", payload.bot_token.strip())
    if payload.bot_username is not None:
        await set_setting("bot_username", payload.bot_username.strip().lstrip("@"))
    if payload.gemini_api_key:
        await set_setting("gemini_api_key", payload.gemini_api_key.strip())
    if payload.ai_enabled in ("0", "1"):
        await set_setting("ai_enabled", payload.ai_enabled)
    if payload.ai_system_prompt is not None:
        await set_setting("ai_system_prompt", payload.ai_system_prompt.strip())
    return {"ok": True}


@app.post("/api/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    if WEBHOOK_SECRET and x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    await _ensure_db()
    payload = await request.json()
    update = Update.model_validate(payload)

    bot = await _build_bot()
    try:
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()
    return {"ok": True}


@app.api_route("/api/cron", methods=["GET", "POST"])
async def cron_job(
    authorization: str | None = Header(default=None),
    secret: str | None = Query(default=None),
) -> dict[str, int | bool]:
    if CRON_SECRET:
        bearer_ok = authorization == f"Bearer {CRON_SECRET}"
        query_ok = secret == CRON_SECRET
        if not (bearer_ok or query_ok):
            raise HTTPException(status_code=403, detail="Invalid cron secret")

    await _ensure_db()
    bot = await _build_bot()
    try:
        expired_count = await run_expired_check(bot)
        reminded_count = await run_reminders_check(bot)
    finally:
        await bot.session.close()

    return {
        "ok": True,
        "expired_kicked": expired_count,
        "reminders_sent": reminded_count,
    }


@app.get("/api/set-webhook")
async def register_webhook(
    request: Request,
    secret: str | None = Query(default=None),
) -> dict[str, str | bool]:
    if CRON_SECRET and secret != CRON_SECRET:
        raise HTTPException(status_code=403, detail="Invalid secret")

    await _ensure_db()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    proto = request.headers.get("x-forwarded-proto", "https")
    webhook_url = f"{proto}://{host}/api/webhook"

    bot = await _build_bot()
    try:
        await bot.set_webhook(
            url=webhook_url,
            secret_token=WEBHOOK_SECRET or None,
            allowed_updates=["message", "callback_query", "chat_member"],
            drop_pending_updates=True,
        )
    finally:
        await bot.session.close()

    return {"ok": True, "webhook_url": webhook_url}
