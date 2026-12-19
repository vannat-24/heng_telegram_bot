import asyncio
import logging
from datetime import datetime, timedelta, timezone
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import ADMIN_CONTACT, ADMIN_IDS, CHANNEL_ID, PLANS
from database import (
    add_auto_reply,
    add_story,
    delete_auto_reply,
    get_all_stories,
    get_all_user_ids,
    get_pending_payment,
    get_stats,
    get_user_message,
    grant_subscription,
    list_auto_replies,
    list_pending_payments,
    list_recent_messages,
    mark_message_replied,
    revoke_subscription,
    save_invite_link,
    update_pending_payment_status,
)

logger = logging.getLogger(__name__)
router = Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS))
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))


async def activate_user_subscription(
    bot: Bot, target_id: int, plan_code: str
) -> tuple[datetime | None, str | None, bool]:
    plan = PLANS[plan_code]
    expires_at = await grant_subscription(
        user_id=target_id,
        plan=plan_code,
        days=int(plan["days"]),
        price=float(plan["price"]),
    )

    try:
        await bot.unban_chat_member(
            chat_id=CHANNEL_ID, user_id=target_id, only_if_banned=True
        )
    except Exception as e:
        logger.warning("Failed to unban user %s: %s", target_id, e)

    invite_link: str | None = None
    try:
        invite_exp = datetime.now(timezone.utc) + timedelta(hours=24)
        invite = await bot.create_chat_invite_link(
            chat_id=CHANNEL_ID,
            member_limit=1,
            expire_date=timedelta(hours=24),
        )
        invite_link = invite.invite_link
        await save_invite_link(target_id, invite_link, invite_exp)
    except Exception as e:
        logger.error("Failed to create invite link for %s: %s", target_id, e)

    if expires_at is not None:
        exp_str = expires_at.strftime("%Y-%m-%d %H:%M UTC")
        msg_text = (
            f"🎉 សមាជិកភាព VIP ({plan['label']}) ត្រូវបានបន្តជូនអ្នកហើយ!\n"
            f"📅 ផុតកំណត់ថ្មី៖ {exp_str}\n\n"
            "🔗 ប្រសិនបើមិនទាន់ចូល Group សូមចុចតំណខាងក្រោម (24h)៖\n"
            f"{invite_link or ''}"
        )
    else:
        msg_text = (
            f"🎉 ការបង់ប្រាក់គម្រោង {plan['label']} ត្រូវបានអនុម័តហើយ!\n"
            "📌 <b>សម្គាល់៖</b> ថ្ងៃប្រើប្រាស់ <b>មិនទាន់ចាប់ផ្តើមរាប់ទេ</b> រហូតដល់អ្នកចុចចូល Group!\n\n"
            "🔗 ចុចតំណខាងក្រោមដើម្បីចូល Group (ប្រើបាន ១ នាក់ ផុតកំណត់ក្នុង 24 ម៉ោង)៖\n"
            f"{invite_link or ''}"
        )

    user_notified = False
    if invite_link:
        try:
            await bot.send_message(chat_id=target_id, text=msg_text, parse_mode="HTML")
            user_notified = True
        except Exception as e:
            logger.warning("Failed to notify user %s: %s", target_id, e)

    return expires_at, invite_link, user_notified


@router.callback_query(F.data.startswith("approve_pay:"))
async def cb_approve_payment(callback: CallbackQuery, bot: Bot) -> None:
    payment_id = int(callback.data.split(":", 1)[1])
    payment = await get_pending_payment(payment_id)
    if not payment:
        await callback.answer("❌ រកមិនឃើញសំណើនេះទេ។", show_alert=True)
        return

    updated = await update_pending_payment_status(payment_id, "approved")
    if not updated:
        await callback.answer("⚠️ សំណើនេះត្រូវបានដោះស្រាយរួចហើយ។", show_alert=True)
        return

    target_id = payment["user_id"]
    plan_code = payment["plan"]
    expires_at, invite_link, user_notified = await activate_user_subscription(
        bot, target_id, plan_code
    )
    exp_str = (
        expires_at.strftime("%Y-%m-%d %H:%M UTC")
        if expires_at
        else "រង់ចាំ User ចូល Group ទើបចាប់ផ្តើមរាប់ថ្ងៃ"
    )
    admin_name = callback.from_user.full_name

    new_caption = (
        f"{callback.message.caption or ''}\n\n"
        f"✅ <b>បានអនុម័តដោយ {admin_name}</b>\n"
        f"📅 ផុតកំណត់៖ <code>{exp_str}</code>\n"
        f"📩 User Notified: {'Yes' if user_notified else 'No'}\n"
        f"🔗 Link: {invite_link or 'បង្កើតមិនបាន'}"
    )
    try:
        await callback.message.edit_caption(
            caption=new_caption, parse_mode="HTML", reply_markup=None
        )
    except Exception as e:
        logger.warning("Failed to edit admin caption: %s", e)

    await callback.answer("✅ បានអនុម័តរួចរាល់!")


@router.callback_query(F.data.startswith("reject_pay:"))
async def cb_reject_payment(callback: CallbackQuery, bot: Bot) -> None:
    payment_id = int(callback.data.split(":", 1)[1])
    payment = await get_pending_payment(payment_id)
    if not payment:
        await callback.answer("❌ រកមិនឃើញសំណើនេះទេ។", show_alert=True)
        return

    updated = await update_pending_payment_status(payment_id, "rejected")
    if not updated:
        await callback.answer("⚠️ សំណើនេះត្រូវបានដោះស្រាយរួចហើយ។", show_alert=True)
        return

    try:
        await bot.send_message(
            chat_id=payment["user_id"],
            text=(
                f"❌ វិក្កយបត្រ (#{payment_id}) របស់អ្នកត្រូវបានបដិសេធ។\n"
                f"សូមទាក់ទង Admin ({ADMIN_CONTACT}) ប្រសិនបើមានចម្ងល់ ឬផ្ញើវិក្កយបត្រត្រឹមត្រូវម្តងទៀត។"
            ),
        )
    except Exception as e:
        logger.warning("Failed to notify rejected user %s: %s", payment["user_id"], e)

    admin_name = callback.from_user.full_name
    new_caption = (
        f"{callback.message.caption or ''}\n\n"
        f"❌ <b>បានបដិសេធដោយ {admin_name}</b>"
    )
    try:
        await callback.message.edit_caption(
            caption=new_caption, parse_mode="HTML", reply_markup=None
        )
    except Exception as e:
        logger.warning("Failed to edit admin caption: %s", e)

    await callback.answer("❌ បានបដិសេធរួចរាល់!")


@router.message(Command("grant"))
async def cmd_grant(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer(
            "ទម្រង់ប្រើ៖ <code>/grant &lt;user_id&gt; &lt;1m|3m|1y&gt;</code>",
            parse_mode="HTML",
        )
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("❌ user_id ត្រូវតែជាលេខ។")
        return

    plan_code = parts[2].lower()
    if plan_code not in PLANS:
        await message.answer("❌ គម្រោងត្រូវតែជា 1m, 3m ឬ 1y។")
        return

    expires_at, invite_link, user_notified = await activate_user_subscription(
        bot, target_id, plan_code
    )
    exp_str = (
        expires_at.strftime("%Y-%m-%d %H:%M UTC")
        if expires_at
        else "រង់ចាំ User ចូល Group ទើបចាប់ផ្តើមរាប់ថ្ងៃ"
    )
    status_note = (
        "បានផ្ញើទៅ User រួចរាល់"
        if user_notified
        else "មិនអាចផ្ញើផ្ទាល់ទៅ User បានទេ (User មិនទាន់ /start ឬ block bot)"
    )
    await message.answer(
        f"✅ បានផ្តល់សិទ្ធិជូន <code>{target_id}</code> ({plan_code})\n"
        f"📅 ផុតកំណត់៖ <code>{exp_str}</code>\n"
        f"📩 {status_note}\n"
        f"🔗 Invite Link: {invite_link or 'បង្កើតមិនបាន (ពិនិត្យសិទ្ធិ Bot ក្នុង Channel)'}",
        parse_mode="HTML",
    )


@router.message(Command("revoke"))
async def cmd_revoke(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("ទម្រង់ប្រើ៖ <code>/revoke &lt;user_id&gt;</code>", parse_mode="HTML")
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("❌ user_id ត្រូវតែជាលេខ។")
        return

    await revoke_subscription(target_id)
    try:
        await bot.ban_chat_member(chat_id=CHANNEL_ID, user_id=target_id)
        await bot.unban_chat_member(chat_id=CHANNEL_ID, user_id=target_id)
    except Exception as e:
        logger.warning("Failed to kick user %s in revoke: %s", target_id, e)
        await message.answer(f"⚠️ ដកសិទ្ធិក្នុង DB រួច តែមានបញ្ហាក្នុង Channel៖ {e}")
        return

    try:
        await bot.send_message(
            target_id, "⛔ សមាជិកភាព VIP របស់អ្នកត្រូវបានដកសិទ្ធិដោយ Admin។"
        )
    except Exception as e:
        logger.warning("Failed to notify revoked user %s: %s", target_id, e)

    await message.answer(
        f"✅ បានដកសិទ្ធិ user <code>{target_id}</code> រួចរាល់។", parse_mode="HTML"
    )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    stats = await get_stats()
    await message.answer(
        "📊 <b>ស្ថិតិប្រព័ន្ធ</b>\n"
        f"👥 អ្នកប្រើប្រាស់សរុប៖ <b>{stats['total_users']}</b>\n"
        f"⭐ សមាជិកកំពុងដំណើរការ៖ <b>{stats['active_subs']}</b>\n"
        f"⏳ ជិតផុតកំណត់ (ក្នុង ៣ ថ្ងៃ)៖ <b>{stats['expiring_soon']}</b>\n"
        f"🧾 វិក្កយបត្ររង់ចាំអនុម័ត៖ <b>{stats['pending_count']}</b>\n"
        f"💰 ចំណូលសរុប៖ <b>${stats['revenue']:.2f}</b>",
        parse_mode="HTML",
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, bot: Bot) -> None:
    text = (message.text or "").partition(" ")[2].strip()
    if not text:
        await message.answer("ទម្រង់ប្រើ៖ <code>/broadcast &lt;សារ&gt;</code>", parse_mode="HTML")
        return

    user_ids = await get_all_user_ids()
    sent, failed = 0, 0

    for uid in user_ids:
        try:
            await bot.send_message(
                uid, f"📢 <b>សេចក្តីជូនដំណឹង</b>\n\n{text}", parse_mode="HTML"
            )
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await message.answer(f"✅ ផ្ញើសាររួចរាល់៖ ជោគជ័យ {sent} / បរាជ័យ {failed}")


@router.message(Command("addstory"))
async def cmd_addstory(message: Message) -> None:
    raw = (message.text or "").partition(" ")[2].strip()
    if not raw:
        await message.answer(
            "ទម្រង់ប្រើ៖ <code>/addstory &lt;ចំណងជើង&gt;</code>\n"
            "ឬ <code>/addstory &lt;ចំណងជើង&gt; | &lt;ការពិពណ៌នា&gt;</code>",
            parse_mode="HTML",
        )
        return

    if "|" in raw:
        title, description = [part.strip() for part in raw.split("|", 1)]
    else:
        title, description = raw, ""

    story_id = await add_story(title=title, description=description)
    await message.answer(
        f"✅ បានបង្កើតរឿងថ្មីរួចរាល់!\n"
        f"🆔 Story ID: <code>{story_id}</code>\n"
        f"🎬 ចំណងជើង៖ <b>{title}</b>",
        parse_mode="HTML",
    )


@router.message(Command("stories"))
async def cmd_stories(message: Message) -> None:
    stories = await get_all_stories()
    if not stories:
        await message.answer("📭 មិនទាន់មានរឿងក្នុងប្រព័ន្ធនៅឡើយទេ។")
        return

    lines = []
    for s in stories:
        desc = f" — {s['description']}" if s["description"] else ""
        lines.append(f"• <code>#{s['id']}</code> <b>{s['title']}</b>{desc}")

    await message.answer(
        "📚 <b>បញ្ជីរឿងទាំងអស់</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
    )


@router.message(Command("pending"))
async def cmd_pending(message: Message) -> None:
    pending_list = await list_pending_payments()
    if not pending_list:
        await message.answer("✅ មិនមានវិក្កយបត្ររង់ចាំការអនុម័តទេ។")
        return

    await message.answer(f"🧾 មានវិក្កយបត្ររង់ចាំចំនួន <b>{len(pending_list)}</b>៖", parse_mode="HTML")
    for p in pending_list:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ អនុម័ត",
                        callback_data=f"approve_pay:{p['id']}",
                    ),
                    InlineKeyboardButton(
                        text="❌ បដិសេធ",
                        callback_data=f"reject_pay:{p['id']}",
                    ),
                ]
            ]
        )
        caption = (
            f"🧾 <b>សំណើ #{p['id']}</b>\n"
            f"🆔 User ID: <code>{p['user_id']}</code>\n"
            f"📦 គម្រោង: <b>{p['plan']}</b>\n"
            f"🕒 ផ្ញើនៅ: <code>{p['created_at']}</code>"
        )
        try:
            await message.answer_photo(
                photo=p["photo_file_id"],
                caption=caption,
                parse_mode="HTML",
                reply_markup=kb,
            )
        except Exception as e:
            logger.warning("Failed to send pending payment #%s: %s", p["id"], e)
            await message.answer(caption, parse_mode="HTML", reply_markup=kb)


@router.message(Command("addreply"))
async def cmd_addreply(message: Message) -> None:
    raw = (message.text or "").partition(" ")[2].strip()
    if "|" not in raw:
        await message.answer(
            "ទម្រង់ប្រើ៖ <code>/addreply ពាក្យគន្លឹះ | សារឆ្លើយតប</code>\n"
            "ឧទាហរណ៍៖ <code>/addreply សួស្តី | សួស្តីបង! ចុច 💳 បង់ប្រាក់ ដើម្បីចូល VIP</code>",
            parse_mode="HTML",
        )
        return

    keyword, reply_text = [x.strip() for x in raw.split("|", 1)]
    if not keyword or not reply_text:
        await message.answer("❌ សូមបំពេញទាំងពាក្យគន្លឹះ និងសារឆ្លើយតប។")
        return

    rule_id = await add_auto_reply(keyword, reply_text)
    await message.answer(
        f"✅ បានបន្ថែម Auto-Reply #{rule_id}\n"
        f"🔑 Keyword: <code>{keyword}</code>\n"
        f"💬 Reply: {reply_text}",
        parse_mode="HTML",
    )


@router.message(Command("replies"))
async def cmd_replies(message: Message) -> None:
    rules = await list_auto_replies()
    if not rules:
        await message.answer("📭 មិនទាន់មាន Auto-Reply rules នៅឡើយទេ។ ប្រើ /addreply ដើម្បីបន្ថែម។")
        return

    lines = [
        f"• <b>#{r['id']}</b> [<code>{r['keyword']}</code>] → {r['reply_text']}"
        for r in rules
    ]
    await message.answer(
        "🤖 <b>បញ្ជី Auto-Reply Rules</b>\n\n"
        + "\n".join(lines)
        + "\n\nលុបតាម៖ <code>/delreply &lt;id&gt;</code>",
        parse_mode="HTML",
    )


@router.message(Command("delreply"))
async def cmd_delreply(message: Message) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("ទម្រង់ប្រើ៖ <code>/delreply &lt;id&gt;</code>", parse_mode="HTML")
        return

    ok = await delete_auto_reply(int(parts[1]))
    if ok:
        await message.answer(f"🗑️ បានលុប Auto-Reply #{parts[1]} រួចរាល់។")
    else:
        await message.answer("❌ រកមិនឃើញ Auto-Reply ID នេះទេ។")


@router.message(Command("messages"))
async def cmd_messages(message: Message) -> None:
    msgs = await list_recent_messages(limit=15)
    if not msgs:
        await message.answer("📭 មិនទាន់មានសារពី User នៅឡើយទេ។")
        return

    lines = []
    for m in msgs:
        badge = "🟢 Replied" if m["status"] == "replied" else "🟡 Open"
        uname = f"@{m['username']}" if m.get("username") else m.get("full_name") or str(m["user_id"])
        snippet = (m["message_text"] or "")[:80]
        lines.append(
            f"<b>#{m['id']}</b> {badge} | {uname} (<code>{m['user_id']}</code>)\n"
            f"   📝 {snippet}"
        )

    await message.answer(
        "💬 <b>សាររបស់ User ថ្មីៗ</b>\n\n"
        + "\n".join(lines)
        + "\n\n👉 ឆ្លើយតប៖ <code>/reply &lt;msg_id&gt; &lt;សារ&gt;</code>",
        parse_mode="HTML",
    )


@router.message(Command("reply"))
async def cmd_reply(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        await message.answer(
            "ទម្រង់ប្រើ៖ <code>/reply &lt;msg_id&gt; &lt;សារឆ្លើយតប&gt;</code>",
            parse_mode="HTML",
        )
        return

    msg_id = int(parts[1])
    reply_text = parts[2].strip()
    record = await get_user_message(msg_id)
    if not record:
        await message.answer(f"❌ រកមិនឃើញសារ #{msg_id} ទេ។")
        return

    try:
        await bot.send_message(
            chat_id=record["user_id"],
            text=f"💬 <b>ការឆ្លើយតបពី Admin៖</b>\n\n{reply_text}",
            parse_mode="HTML",
        )
    except Exception as e:
        await message.answer(f"❌ មិនអាចផ្ញើទៅ User {record['user_id']} បានទេ៖ {e}")
        return

    await mark_message_replied(msg_id, reply_text)
    await message.answer(
        f"✅ បានឆ្លើយតបសារ #{msg_id} ទៅ <code>{record['user_id']}</code> រួចរាល់!",
        parse_mode="HTML",
    )
