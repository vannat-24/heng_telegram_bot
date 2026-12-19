import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    URLInputFile,
)

from ai_reply import generate_ai_reply
from config import ABA_INFO, ACLEDA_INFO, ACLEDA_LINK, ADMIN_CONTACT, ADMIN_IDS, CHANNEL_ID, PLANS, WING_INFO
from database import (
    activate_pending_join,
    create_pending_payment,
    find_auto_reply,
    get_all_stories,
    get_subscription,
    log_user_message,
    mark_message_replied,
    save_invite_link,
    upsert_user,
)

logger = logging.getLogger(__name__)
router = Router()


class PaymentState(StatesGroup):
    waiting_for_screenshot = State()


MAIN_MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🎬 មើលរឿង"), KeyboardButton(text="💳 បង់ប្រាក់")],
        [KeyboardButton(text="📊 ស្ថានភាព"), KeyboardButton(text="❓ ជំនួយ")],
    ],
    resize_keyboard=True,
)


def build_plan_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=f"📦 {info['label']} — ${info['price']}",
                callback_data=f"pay_plan:{code}",
            )
        ]
        for code, info in PLANS.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def build_payment_methods_text() -> str:
    lines = []
    if ACLEDA_INFO:
        lines.append(f"• ACLEDA: <code>{ACLEDA_INFO}</code>")
    if ABA_INFO:
        lines.append(f"• ABA: <code>{ABA_INFO}</code>")
    if WING_INFO:
        lines.append(f"• Wing: <code>{WING_INFO}</code>")
    if ACLEDA_LINK.startswith(("http://", "https://")):
        lines.append(f"• ACLEDA Link: {ACLEDA_LINK}")
    return "\n".join(lines) if lines else "• សូមទាក់ទង Admin ដើម្បីទទួលព័ត៌មានបង់ប្រាក់"


async def send_status_info(message: Message) -> None:
    user_id = message.from_user.id
    sub = await get_subscription(user_id)
    now = datetime.now(timezone.utc)

    if sub and sub.get("status") == "pending_join":
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔗 ស្នើសុំ Link ចូលក្រុបថ្មី (24h)", callback_data="relink_invite")]
            ]
        )
        await message.answer(
            f"⏳ <b>ស្ថានភាព៖ រង់ចាំការចូល Group</b>\n"
            f"📦 គម្រោង៖ <code>{sub['plan']}</code> ({sub.get('days', 30)} ថ្ងៃ)\n"
            "📌 ថ្ងៃប្រើប្រាស់ <b>មិនទាន់ចាប់ផ្តើមកាត់ទេ</b> រហូតដល់អ្នកចុច Invite Link ចូល Group!\n"
            "បើ Link ចាស់ផុតកំណត់ 24h ហើយ សូមចុចប៊ូតុងខាងក្រោមដើម្បីយក Link ថ្មី៖",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    if not sub or sub["is_active"] == 0 or not sub.get("expires_at"):
        await message.answer("❌ ស្ថានភាព៖ មិនទាន់មានសមាជិកភាព VIP ទេ។")
        return

    expires_at = datetime.fromisoformat(sub["expires_at"])
    if expires_at <= now:
        await message.answer("⚠️ ស្ថានភាព៖ សមាជិកភាពរបស់អ្នកបានផុតកំណត់ហើយ។")
        return

    days_left = (expires_at - now).days
    exp_str = expires_at.strftime("%Y-%m-%d %H:%M UTC")
    await message.answer(
        f"✅ <b>ស្ថានភាព៖ កំពុងដំណើរការ (Active)</b>\n"
        f"📦 គម្រោង៖ <code>{sub['plan']}</code>\n"
        f"📅 ផុតកំណត់៖ <code>{exp_str}</code>\n"
        f"⏳ នៅសល់៖ <b>{days_left} ថ្ងៃ</b>",
        parse_mode="HTML",
    )


def get_qr_image_url() -> str | None:
    payload = ACLEDA_LINK or ACLEDA_INFO
    if not payload:
        return None
    return f"https://api.qrserver.com/v1/create-qr-code/?size=420x420&data={quote(payload, safe='')}"


def build_faq_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💰 តម្លៃគម្រោង", callback_data="faq:price"),
                InlineKeyboardButton(text="📱 របៀបបង់ & QR", callback_data="faq:pay"),
            ],
            [
                InlineKeyboardButton(text="🔗 របៀបចូល Channel", callback_data="faq:channel"),
                InlineKeyboardButton(text="⏳ ពិនិត្យសុពលភាព", callback_data="faq:status"),
            ],
            [
                InlineKeyboardButton(text="👨‍💻 ទាក់ទង Admin", callback_data="faq:admin"),
            ],
        ]
    )


async def send_help_info(message: Message) -> None:
    await message.answer(
        "❓ <b>ជំនួយ និងសំណួរញឹកញាប់ (FAQ)</b>\n\n"
        "• ចុច «💳 បង់ប្រាក់» ដើម្បីជ្រើសរើសគម្រោង ទទួល QR និងផ្ញើវិក្កយបត្រ។\n"
        "• ចុច «📊 ស្ថានភាព» ឬ /status ដើម្បីពិនិត្យថ្ងៃផុតកំណត់។\n"
        "• ចុច «🎬 មើលរឿង» ដើម្បីមើលបញ្ជីរឿង និងព័ត៌មាន Channel។\n"
        "• អ្នកក៏អាចសរសេរសំណួរមកទីនេះផ្ទាល់បានដែរ!\n\n"
        f"📞 ទំនាក់ទំនង Admin៖ {ADMIN_CONTACT}",
        parse_mode="HTML",
        reply_markup=build_faq_keyboard(),
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await upsert_user(user.id, user.username, user.full_name)

    await message.answer(
        "សួស្តី! សូមស្វាគមន៍មកកាន់ Bot លក់រឿង VIP 🎬\n"
        "សូមជ្រើសរើសម៉ឺនុយខាងក្រោម៖",
        reply_markup=MAIN_MENU,
    )


@router.message(F.text == "🎬 មើលរឿង")
async def menu_watch(message: Message) -> None:
    user_id = message.from_user.id
    sub = await get_subscription(user_id)
    now = datetime.now(timezone.utc)

    if sub and sub.get("status") == "pending_join":
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔗 ស្នើសុំ Link ចូលក្រុបថ្មី (24h)", callback_data="relink_invite")]
            ]
        )
        await message.answer(
            "⏳ អ្នកបានបង់ប្រាក់រួចហើយ ប៉ុន្តែមិនទាន់ចូល Group នៅឡើយទេ។\n"
            "ថ្ងៃប្រើប្រាស់មិនទាន់កាត់ទេ រហូតដល់អ្នកចុច Invite Link ចូល Group!",
            reply_markup=kb,
        )
        return

    if sub and sub["is_active"] == 1 and sub.get("expires_at"):
        expires_at = datetime.fromisoformat(sub["expires_at"])
        if expires_at > now:
            stories = await get_all_stories()
            if stories:
                story_lines = "\n".join(
                    f"• #{s['id']} — {s['title']}" for s in stories[:20]
                )
                stories_block = f"\n\n📚 <b>បញ្ជីរឿងថ្មីៗ៖</b>\n{story_lines}"
            else:
                stories_block = ""

            await message.answer(
                "✅ គណនីរបស់អ្នកកំពុងដំណើរការ!\n"
                "សូមចូលទៅកាន់ Private Channel តាមរយៈ Invite Link ដែល Bot បានផ្ញើជូន។"
                f"{stories_block}",
                parse_mode="HTML",
            )
            return

    await message.answer(
        "🔒 អ្នកមិនទាន់មានសមាជិកភាព VIP នៅឡើយទេ ឬបានផុតកំណត់ហើយ។\n"
        "សូមចុច «💳 បង់ប្រាក់» ដើម្បីចុះឈ្មោះចូលមើលរឿង។"
    )


@router.message(F.text == "💳 បង់ប្រាក់")
async def menu_payment(message: Message, state: FSMContext) -> None:
    await state.clear()
    plans_text = "\n".join(
        f"• <b>{code}</b>: {info['label']} — <b>${info['price']}</b>"
        for code, info in PLANS.items()
    )
    await message.answer(
        "💳 <b>តារាងតម្លៃសមាជិក VIP</b>\n"
        f"{plans_text}\n\n"
        "🏦 <b>ព័ត៌មានបង់ប្រាក់៖</b>\n"
        f"{build_payment_methods_text()}\n\n"
        "👇 សូមជ្រើសរើសគម្រោងខាងក្រោម រួចផ្ញើរូបភាពវិក្កយបត្រ (Screenshot) មកទីនេះ៖",
        parse_mode="HTML",
        reply_markup=build_plan_keyboard(),
    )


@router.callback_query(F.data.startswith("pay_plan:"))
async def cb_select_plan(callback: CallbackQuery, state: FSMContext) -> None:
    plan_code = callback.data.split(":", 1)[1]
    if plan_code not in PLANS:
        await callback.answer("❌ គម្រោងមិនត្រឹមត្រូវទេ។", show_alert=True)
        return

    plan = PLANS[plan_code]
    await state.update_data(plan=plan_code)
    await state.set_state(PaymentState.waiting_for_screenshot)

    pay_kb = None
    if ACLEDA_LINK.startswith(("http://", "https://")):
        pay_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔗 បង់ប្រាក់តាម ACLEDA", url=ACLEDA_LINK)]
            ]
        )

    caption = (
        f"📦 អ្នកបានជ្រើសរើស៖ <b>{plan['label']} (${plan['price']})</b>\n\n"
        "🏦 សូមស្កេន QR ឬវេរប្រាក់ទៅ៖\n"
        f"{build_payment_methods_text()}\n\n"
        "📸 បន្ទាប់មក សូមផ្ញើ <b>រូបភាពវិក្កយបត្រ (Screenshot)</b> មកក្នុង Chat នេះឥឡូវនេះ!"
    )
    qr_url = get_qr_image_url()
    if qr_url:
        try:
            await callback.message.answer_photo(
                photo=URLInputFile(qr_url),
                caption=caption,
                parse_mode="HTML",
                reply_markup=pay_kb,
            )
            await callback.answer()
            return
        except Exception as e:
            logger.warning("Failed to send QR photo: %s", e)

    await callback.message.answer(caption, parse_mode="HTML", reply_markup=pay_kb)
    await callback.answer()


@router.message(F.photo)
async def handle_payment_screenshot(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    plan_code = data.get("plan")

    if not plan_code or plan_code not in PLANS:
        await message.answer(
            "⚠️ សូមចុច «💳 បង់ប្រាក់» ហើយជ្រើសរើសគម្រោងជាមុនសិន មុននឹងផ្ញើវិក្កយបត្រ!"
        )
        return

    user = message.from_user
    await upsert_user(user.id, user.username, user.full_name)

    photo_file_id = message.photo[-1].file_id
    payment_id = await create_pending_payment(user.id, plan_code, photo_file_id)
    await state.clear()

    await message.answer(
        f"✅ បានទទួលវិក្កយបត្រ (#{payment_id}) រួចរាល់!\n"
        "⏳ សូមរង់ចាំ Admin ពិនិត្យ និងអនុម័តក្នុងពេលឆាប់ៗ។"
    )

    plan = PLANS[plan_code]
    username_str = f"@{user.username}" if user.username else "គ្មាន Username"
    caption = (
        f"🧾 <b>សំណើបង់ប្រាក់ថ្មី #{payment_id}</b>\n"
        f"👤 User: {user.full_name} ({username_str})\n"
        f"🆔 User ID: <code>{user.id}</code>\n"
        f"📦 គម្រោង: <b>{plan_code}</b> ({plan['label']} — ${plan['price']})"
    )
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ អនុម័ត",
                    callback_data=f"approve_pay:{payment_id}",
                ),
                InlineKeyboardButton(
                    text="❌ បដិសេធ",
                    callback_data=f"reject_pay:{payment_id}",
                ),
            ]
        ]
    )

    for admin_id in ADMIN_IDS:
        try:
            await bot.send_photo(
                chat_id=admin_id,
                photo=photo_file_id,
                caption=caption,
                parse_mode="HTML",
                reply_markup=admin_kb,
            )
        except Exception as e:
            logger.warning("Failed to forward screenshot to admin %s: %s", admin_id, e)


@router.message(Command("status"))
@router.message(F.text == "📊 ស្ថានភាព")
async def menu_status(message: Message) -> None:
    await send_status_info(message)


@router.message(Command("help"))
@router.message(F.text == "❓ ជំនួយ")
async def menu_help(message: Message) -> None:
    await send_help_info(message)


@router.callback_query(F.data.startswith("faq:"))
async def cb_faq(callback: CallbackQuery) -> None:
    topic = callback.data.split(":", 1)[1]
    answers = {
        "price": (
            "💰 <b>តម្លៃគម្រោង VIP</b>\n"
            + "\n".join(f"• {info['label']} — <b>${info['price']}</b>" for info in PLANS.values())
        ),
        "pay": (
            "📱 <b>របៀបបង់ប្រាក់ និងស្កេន QR</b>\n"
            "1. ចុច «💳 បង់ប្រាក់» រួចរើសគម្រោង\n"
            "2. ស្កេន QR Code ឬវេរតាមគណនីដែល Bot ផ្ញើជូន\n"
            "3. ផ្ញើរូបភាពវិក្កយបត្រ (Screenshot) មកក្នុង Chat នេះ ដើម្បីឱ្យ Admin អនុម័តភ្លាមៗ។"
        ),
        "channel": (
            "🔗 <b>របៀបចូល Private Channel</b>\n"
            "ក្រោយ Admin អនុម័តវិក្កយបត្រ Bot នឹងផ្ញើ Invite Link ផ្ទាល់ខ្លួនឱ្យអ្នក (ប្រើបាន ១ នាក់ និងមានសុពលភាព ២៤ ម៉ោង)។"
        ),
        "status": (
            "⏳ <b>ការពិនិត្យសុពលភាព</b>\n"
            "ចុច «📊 ស្ថានភាព» ឬវាយ /status ដើម្បីមើលថ្ងៃផុតកំណត់។ Bot ក៏ជូនដំណឹង ៣ ថ្ងៃមុនផុតកំណត់ផងដែរ។"
        ),
        "admin": f"👨‍💻 សូមទំនាក់ទំនង Admin ដោយផ្ទាល់តាម៖ {ADMIN_CONTACT}",
    }
    text = answers.get(topic, "សូមជ្រើសរើសប្រធានបទខាងក្រោម៖")
    await callback.message.answer(text, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "relink_invite")
async def cb_relink_invite(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    sub = await get_subscription(user_id)
    if not sub or sub.get("status") != "pending_join":
        await callback.answer("❌ អ្នកមិនមានគម្រោងរង់ចាំចូល Group ទេ។", show_alert=True)
        return

    try:
        await bot.unban_chat_member(chat_id=CHANNEL_ID, user_id=user_id, only_if_banned=True)
    except Exception:
        pass

    try:
        invite_exp = datetime.now(timezone.utc) + timedelta(hours=24)
        invite = await bot.create_chat_invite_link(
            chat_id=CHANNEL_ID,
            member_limit=1,
            expire_date=timedelta(hours=24),
        )
        await save_invite_link(user_id, invite.invite_link, invite_exp)
        await callback.message.answer(
            "🔗 <b>នេះជា Invite Link ថ្មីរបស់អ្នក (ផុតកំណត់ 24 ម៉ោង / ចូលបាន ១ នាក់)៖</b>\n"
            f"{invite.invite_link}\n\n"
            "📌 ថ្ងៃប្រើប្រាស់នឹងចាប់ផ្តើមរាប់នៅពេលអ្នកចុចចូល Group!",
            parse_mode="HTML",
        )
        await callback.answer()
    except Exception as e:
        logger.error("Failed to recreate invite link for %s: %s", user_id, e)
        await callback.answer("❌ មិនអាចបង្កើត Link បានទេ សូមទាក់ទង Admin។", show_alert=True)


@router.chat_member()
async def on_chat_member_update(event: ChatMemberUpdated, bot: Bot) -> None:
    if event.chat.id != CHANNEL_ID:
        return
    old_status = event.old_chat_member.status
    new_status = event.new_chat_member.status
    if old_status in ("left", "kicked") and new_status in ("member", "administrator", "restricted"):
        user = event.new_chat_member.user
        await upsert_user(user.id, user.username, user.full_name)
        sub = await activate_pending_join(user.id)
        if sub and sub.get("expires_at"):
            exp_str = datetime.fromisoformat(sub["expires_at"]).strftime("%Y-%m-%d %H:%M UTC")
            try:
                await bot.send_message(
                    chat_id=user.id,
                    text=(
                        f"🎉 ស្វាគមន៍ការចូល Group រឿង VIP!\n"
                        f"📦 គម្រោង៖ <code>{sub['plan']}</code> ({sub.get('days', 30)} ថ្ងៃ)\n"
                        f"📅 ចាប់ផ្តើមរាប់ថ្ងៃពីឥឡូវនេះ រហូតដល់៖ <code>{exp_str}</code>"
                    ),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.warning("Failed to send join welcome to %s: %s", user.id, e)


@router.message(F.text)
async def handle_user_question(message: Message, state: FSMContext, bot: Bot) -> None:
    text = (message.text or "").strip()
    user = message.from_user
    if user:
        await upsert_user(user.id, user.username, user.full_name)
        msg_id = await log_user_message(user.id, user.username, user.full_name, text)
    else:
        msg_id = 0

    custom_reply = await find_auto_reply(text)
    if custom_reply:
        await message.answer(custom_reply)
        if msg_id:
            await mark_message_replied(msg_id, custom_reply)
        return

    ai_text = await generate_ai_reply(text, user.full_name if user else "")
    if ai_text:
        await message.answer(ai_text)
        if msg_id:
            await mark_message_replied(msg_id, f"[AI] {ai_text}")
        return

    q = text.lower()
    if any(k in q for k in ("តម្លៃ", "ប៉ុន្មាន", "price", "plan", "ខែ", "ឆ្នាំ")):
        reply = (
            "💰 <b>តម្លៃគម្រោង VIP</b>\n"
            + "\n".join(f"• {info['label']} — <b>${info['price']}</b>" for info in PLANS.values())
            + "\n\nចុច «💳 បង់ប្រាក់» ដើម្បីទទួល QR Code បង់ប្រាក់!"
        )
        await message.answer(reply, parse_mode="HTML")
        if msg_id:
            await mark_message_replied(msg_id, reply)
    elif any(k in q for k in ("qr", "បង់", "pay", "aba", "acleda", "wing", "khqr", "វេរ")):
        await menu_payment(message, state)
        if msg_id:
            await mark_message_replied(msg_id, "[auto:payment_menu]")
    elif any(k in q for k in ("link", "channel", "ចូល", "រឿង", "មើល")):
        reply = (
            "🔗 ក្រោយបង់ប្រាក់ និង Admin អនុម័តរួច Bot នឹងផ្ញើ Invite Link ចូល Private Channel ជូនអ្នកដោយស្វ័យប្រវត្តិ។\n"
            "ចុច «🎬 មើលរឿង» ឬ «📊 ស្ថានភាព» ដើម្បីពិនិត្យសិទ្ធិរបស់អ្នក!"
        )
        await message.answer(reply)
        if msg_id:
            await mark_message_replied(msg_id, reply)
    elif any(k in q for k in ("status", "ស្ថានភាព", "ផុត", "ថ្ងៃ")):
        await send_status_info(message)
        if msg_id:
            await mark_message_replied(msg_id, "[auto:status]")
    else:
        await message.answer(
            "🤖 អរគុណសម្រាប់សាររបស់អ្នក! Admin បានទទួលសារហើយ នឹងឆ្លើយតបឆាប់ៗ។\n"
            "អ្នកក៏អាចជ្រើសរើសប្រធានបទខាងក្រោម ឬទំនាក់ទំនង Admin ផ្ទាល់៖ "
            f"{ADMIN_CONTACT}",
            reply_markup=build_faq_keyboard(),
        )
        if user:
            uname = f"@{user.username}" if user.username else "គ្មាន Username"
            for admin_id in ADMIN_IDS:
                try:
                    await bot.send_message(
                        admin_id,
                        f"💬 <b>សារថ្មី #{msg_id}</b>\n"
                        f"👤 {user.full_name} ({uname}) | <code>{user.id}</code>\n"
                        f"📝 {text}\n\n"
                        f"👉 ឆ្លើយតប៖ <code>/reply {msg_id} សាររបស់អ្នក</code>",
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.warning("Failed to notify admin %s of message: %s", admin_id, e)
