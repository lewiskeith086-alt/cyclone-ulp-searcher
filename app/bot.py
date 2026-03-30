import asyncio
import logging
import os
import tempfile
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.fsm.context import FSMContext
from sqlalchemy import func

from .config import BOT_TOKEN, BOT_NAME, ADMIN_CONTACT, UNLIMITED_PLAN_CENTS
from .db import get_session
from .init_db import init_db
from .keyboards import user_main_menu, admin_main_menu, search_filter_menu, search_export_menu, back_only_menu, broadcast_confirm_menu, give_credits_confirm_menu, add_balance_confirm_menu, plans_menu
from .states import SearchStates, BroadcastStates, GiveCreditsStates, AddBalanceStates
from .services.user_service import get_or_create_user, deduct_credit, add_credits, apply_referral_bonus, add_wallet_balance, charge_wallet, has_unlimited, activate_unlimited
from .services.search_service import search_records, log_search, build_safe_txt_report, build_safe_csv, fetch_export_records
from .services.pricing_service import calculate_export_price_cents, cents_to_display, pricing_lines, unlimited_expiry
from .models import User, Dataset, SearchLog, WalletTransaction

router = Router()

TOPUP_TEXT = "💰 <b>Top Up</b>\n\nContact admin for manual top-up or plan activation.\n\nAdmin: " + ADMIN_CONTACT + "\n\n" + pricing_lines()

def get_menu_for_user(user):
    return admin_main_menu() if user.is_admin else user_main_menu()

def filter_label(search_type):
    return {"domain": "Domain", "country": "Country", "keyword": "Keyword"}.get(search_type, search_type.title())

def filter_example(search_type):
    return {"domain": "example.com", "country": "Ghana", "keyword": "business"}.get(search_type, "example")

def extract_referral_payload(text):
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2:
        return None
    payload = parts[1].strip()
    return payload[4:] if payload.startswith("ref_") else None

async def require_admin(message_or_callback, state=None):
    db = get_session()
    try:
        fu = message_or_callback.from_user
        user, _ = get_or_create_user(db, fu.id, fu.username, fu.full_name)
        if not user.is_admin:
            if state:
                await state.clear()
            target = message_or_callback.message if hasattr(message_or_callback, "message") and message_or_callback.message else message_or_callback
            await target.answer("❌ Admin-only action.")
            return False
        return True
    finally:
        db.close()

@router.message(CommandStart())
async def start_handler(message: Message):
    db = get_session()
    try:
        user, created = get_or_create_user(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
        payload_code = extract_referral_payload(message.text or "")
        referral_msg = ""
        if created and payload_code and apply_referral_bonus(db, user, payload_code):
            referral_msg = "\n🎁 Referral applied successfully."
        await message.answer(
            f"🔎 <b>{BOT_NAME}</b>\n\nWelcome, {message.from_user.full_name or 'User'}.\nFree credits: <b>{user.credits}</b>\nWallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\nAdmin contact: {ADMIN_CONTACT}{referral_msg}",
            reply_markup=get_menu_for_user(user),
            parse_mode="HTML",
        )
    finally:
        db.close()

@router.message(F.text == "🔎 Search")
async def search_menu_handler(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🔎 <b>Search</b>\n\nTap the buttons below to choose your search filter.", reply_markup=search_filter_menu(), parse_mode="HTML")

@router.callback_query(F.data.startswith("filter:"))
async def filter_select_handler(callback: CallbackQuery, state: FSMContext):
    search_type = callback.data.split(":", 1)[1]
    await state.update_data(search_type=search_type)
    await state.set_state(SearchStates.waiting_for_query)
    await callback.message.answer(f"🔎 <b>Search</b>\n\nType your <b>{filter_label(search_type).lower()}</b> search query\nExample: <code>{filter_example(search_type)}</code>", reply_markup=back_only_menu(), parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "search:back_to_filters")
async def back_to_filters_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("🔎 <b>Search</b>\n\nTap the buttons below to choose your search filter.", reply_markup=search_filter_menu(), parse_mode="HTML")
    await callback.answer()

@router.message(SearchStates.waiting_for_query)
async def capture_query_handler(message: Message, state: FSMContext):
    query = (message.text or "").strip()
    if not query:
        await message.answer("Please type a valid search query.")
        return
    await state.update_data(query=query)
    db = get_session()
    try:
        user, _ = get_or_create_user(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
        credits_used = 0
        if user.credits > 0:
            deduct_credit(db, user, 1)
            credits_used = 1
        data = await state.get_data()
        result = search_records(db, data.get("search_type", "keyword"), query)
        export_price_cents = calculate_export_price_cents(result["total"])
        await state.update_data(result_count=result["total"], export_price_cents=export_price_cents)
        log_search(db, user.telegram_id, data.get("search_type", "keyword"), query, result["total"], credits_used, 0)
        await message.answer(
            "✅ <b>Search complete!</b>\n\n"
            f"🍀 Results found: <b>{result['total']}</b>\n"
            f"⏳ Time: <b>{result['elapsed']:.3f}s</b>\n"
            f"💵 Export price: <b>{cents_to_display(export_price_cents)}</b>\n"
            f"💳 Wallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\n"
            f"♾️ Unlimited active: <b>{'Yes' if has_unlimited(user) else 'No'}</b>\n\n"
            "Choose an export format.",
            reply_markup=search_export_menu(),
            parse_mode="HTML",
        )
    finally:
        db.close()

@router.callback_query(F.data == "search:back")
async def search_back_handler(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    st = data.get("search_type", "keyword")
    await state.set_state(SearchStates.waiting_for_query)
    await callback.message.answer(f"🔎 <b>Search</b>\n\nType your <b>{filter_label(st).lower()}</b> search query\nExample: <code>{filter_example(st)}</code>", reply_markup=back_only_menu(), parse_mode="HTML")
    await callback.answer()

async def _run_export(callback: CallbackQuery, state: FSMContext, file_kind: str):
    data = await state.get_data()
    search_type = data.get("search_type", "keyword")
    query = data.get("query", "").strip()
    if not query:
        await callback.message.answer("Missing search data. Please search again.")
        await state.clear()
        await callback.answer()
        return
    db = get_session()
    temp_path = None
    try:
        user, _ = get_or_create_user(db, callback.from_user.id, callback.from_user.username, callback.from_user.full_name)
        records = fetch_export_records(db, search_type, query)
        total = len(records)
        export_price_cents = calculate_export_price_cents(total)
        wallet_used = 0
        if not has_unlimited(user):
            if user.wallet_balance_cents < export_price_cents:
                await callback.message.answer(
                    "❌ <b>Insufficient wallet balance.</b>\n\n"
                    f"Needed: <b>{cents_to_display(export_price_cents)}</b>\n"
                    f"Current wallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\n\n{TOPUP_TEXT}",
                    parse_mode="HTML",
                )
                await callback.answer()
                return
            charge_wallet(db, user, export_price_cents, "export_charge", f"{file_kind.upper()} export for {query}")
            wallet_used = export_price_cents

        safe_name = query.replace("/", "_").replace("\\", "_").replace(" ", "_").replace(".", "_").lower() or "search"
        if file_kind == "txt":
            content = build_safe_txt_report(query, search_type, total, records)
            suffix = ".txt"
            filename = f"{safe_name}_safe_results.txt"
        else:
            content = build_safe_csv(records)
            suffix = ".csv"
            filename = f"{safe_name}_safe_results.csv"

        with tempfile.NamedTemporaryFile("w", delete=False, suffix=suffix, encoding="utf-8", newline="") as tmp:
            tmp.write(content)
            temp_path = tmp.name

        log_search(db, user.telegram_id, search_type, query, total, 0, wallet_used)
        await callback.message.answer_document(
            FSInputFile(temp_path, filename=filename),
            caption=f"Query: {query}\nRows exported: {total}\nCharge: {cents_to_display(wallet_used)}\nWallet left: {cents_to_display(user.wallet_balance_cents)}",
        )
    finally:
        db.close()
        await callback.answer()
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

@router.callback_query(F.data == "export:txt")
async def export_txt_handler(callback: CallbackQuery, state: FSMContext):
    await _run_export(callback, state, "txt")

@router.callback_query(F.data == "export:csv")
async def export_csv_handler(callback: CallbackQuery, state: FSMContext):
    await _run_export(callback, state, "csv")

@router.message(F.text == "📦 Plans")
async def plans_handler(message: Message):
    await message.answer(pricing_lines(), reply_markup=plans_menu(), parse_mode="HTML")

@router.callback_query(F.data == "plan:unlimited")
async def buy_unlimited_handler(callback: CallbackQuery):
    db = get_session()
    try:
        user, _ = get_or_create_user(db, callback.from_user.id, callback.from_user.username, callback.from_user.full_name)
        if user.wallet_balance_cents < UNLIMITED_PLAN_CENTS:
            await callback.message.answer(
                "❌ <b>Not enough balance for unlimited plan.</b>\n\n"
                f"Needed: <b>{cents_to_display(UNLIMITED_PLAN_CENTS)}</b>\n"
                f"Current wallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\n\n{TOPUP_TEXT}",
                parse_mode="HTML",
            )
            await callback.answer()
            return
        charge_wallet(db, user, UNLIMITED_PLAN_CENTS, "unlimited_plan", "Unlimited plan purchase")
        activate_unlimited(db, user, unlimited_expiry())
        await callback.message.answer(f"✅ <b>Unlimited plan activated.</b>\n\nActive until: <b>{user.unlimited_until}</b>", parse_mode="HTML")
    finally:
        db.close()
        await callback.answer()

@router.message(F.text == "💰 Top Up")
async def topup_handler(message: Message):
    await message.answer(TOPUP_TEXT, parse_mode="HTML")

@router.message(F.text == "🎁 Referral")
async def referral_handler(message: Message):
    db = get_session()
    try:
        user, _ = get_or_create_user(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
        me = await message.bot.get_me()
        await message.answer(f"🎁 <b>Your Referral Link</b>\n\n<code>https://t.me/{me.username}?start=ref_{user.referral_code}</code>\n\nBonus: 2 free credits for each successful referral.", parse_mode="HTML")
    finally:
        db.close()

@router.message(F.text == "📊 Admin Stats")
async def admin_stats_handler(message: Message):
    if not await require_admin(message):
        return
    db = get_session()
    try:
        total_users = db.query(func.count(User.id)).scalar() or 0
        total_wallet = db.query(func.coalesce(func.sum(User.wallet_balance_cents), 0)).scalar() or 0
        active_unlimited = db.query(func.count(User.id)).filter(User.unlimited_until.is_not(None)).scalar() or 0
        total_datasets = db.query(func.count(Dataset.id)).scalar() or 0
        total_searches = db.query(func.count(SearchLog.id)).scalar() or 0
        total_transactions = db.query(func.count(WalletTransaction.id)).scalar() or 0
        await message.answer(f"📊 <b>Admin Stats</b>\n\nUsers: <b>{total_users}</b>\nWallet total: <b>{cents_to_display(total_wallet)}</b>\nUnlimited users: <b>{active_unlimited}</b>\nDatasets: <b>{total_datasets}</b>\nSearches logged: <b>{total_searches}</b>\nWallet txns: <b>{total_transactions}</b>", parse_mode="HTML")
    finally:
        db.close()

@router.message(F.text == "➕ Give Credits")
async def give_credits_entry_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    await state.set_state(GiveCreditsStates.waiting_for_target)
    await message.answer("➕ <b>Give Credits</b>\n\nSend target Telegram ID.", parse_mode="HTML")

@router.message(GiveCreditsStates.waiting_for_target)
async def give_credits_target_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("Please send a valid numeric Telegram ID.")
        return
    await state.update_data(target_telegram_id=int(text))
    await state.set_state(GiveCreditsStates.waiting_for_amount)
    await message.answer("Now send the credit amount to add.")

@router.message(GiveCreditsStates.waiting_for_amount)
async def give_credits_amount_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) <= 0:
        await message.answer("Please send a valid positive whole number.")
        return
    await state.update_data(amount=int(text))
    data = await state.get_data()
    await message.answer(f"➕ <b>Give Credits Preview</b>\n\nTarget Telegram ID: <code>{data['target_telegram_id']}</code>\nAmount: <b>{data['amount']}</b>", reply_markup=give_credits_confirm_menu(), parse_mode="HTML")

@router.callback_query(F.data == "credits:cancel")
async def credits_cancel_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Credit action cancelled.")
    await callback.answer()

@router.callback_query(F.data == "credits:apply")
async def credits_apply_handler(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback, state):
        await callback.answer()
        return
    data = await state.get_data()
    db = get_session()
    try:
        user = add_credits(db, int(data["target_telegram_id"]), int(data["amount"]))
        if not user:
            await callback.message.answer("User not found.")
        else:
            await callback.message.answer(f"✅ Credits added. New credits: {user.credits}")
    finally:
        db.close()
        await state.clear()
        await callback.answer()

@router.message(F.text == "💵 Add Balance")
async def add_balance_entry_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    await state.set_state(AddBalanceStates.waiting_for_target)
    await message.answer("💵 <b>Add Balance</b>\n\nSend target Telegram ID.", parse_mode="HTML")

@router.message(AddBalanceStates.waiting_for_target)
async def add_balance_target_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("Please send a valid numeric Telegram ID.")
        return
    await state.update_data(target_telegram_id=int(text))
    await state.set_state(AddBalanceStates.waiting_for_amount)
    await message.answer("Now send the amount in dollars, e.g. 15 or 25.50")

@router.message(AddBalanceStates.waiting_for_amount)
async def add_balance_amount_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    text = (message.text or "").strip().replace("$", "")
    try:
        amount_cents = int(round(float(text) * 100))
    except ValueError:
        await message.answer("Please send a valid dollar amount.")
        return
    if amount_cents <= 0:
        await message.answer("Amount must be greater than zero.")
        return
    await state.update_data(amount_cents=amount_cents)
    data = await state.get_data()
    await message.answer(f"💵 <b>Add Balance Preview</b>\n\nTarget Telegram ID: <code>{data['target_telegram_id']}</code>\nAmount: <b>{cents_to_display(amount_cents)}</b>", reply_markup=add_balance_confirm_menu(), parse_mode="HTML")

@router.callback_query(F.data == "balanceadd:cancel")
async def add_balance_cancel_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Balance action cancelled.")
    await callback.answer()

@router.callback_query(F.data == "balanceadd:apply")
async def add_balance_apply_handler(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback, state):
        await callback.answer()
        return
    data = await state.get_data()
    db = get_session()
    try:
        user = add_wallet_balance(db, int(data["target_telegram_id"]), int(data["amount_cents"]), "admin_manual_topup")
        if not user:
            await callback.message.answer("User not found.")
        else:
            await callback.message.answer(f"✅ <b>Balance added</b>\n\nTarget: <code>{user.telegram_id}</code>\nAdded: <b>{cents_to_display(int(data['amount_cents']))}</b>\nNew wallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>", parse_mode="HTML")
    finally:
        db.close()
        await state.clear()
        await callback.answer()

@router.message(F.text == "📢 Broadcast")
async def broadcast_entry_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    await state.set_state(BroadcastStates.waiting_for_message)
    await message.answer("📢 <b>Broadcast</b>\n\nSend the message you want to broadcast to all users.", parse_mode="HTML")

@router.message(BroadcastStates.waiting_for_message)
async def broadcast_capture_handler(message: Message, state: FSMContext):
    if not await require_admin(message, state):
        return
    text = (message.text or "").strip()
    if not text:
        await message.answer("Please send a valid broadcast message.")
        return
    await state.update_data(broadcast_text=text)
    await message.answer(f"📢 <b>Broadcast Preview</b>\n\n{text}\n\nSend this to all users?", reply_markup=broadcast_confirm_menu(), parse_mode="HTML")

@router.callback_query(F.data == "broadcast:cancel")
async def broadcast_cancel_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Broadcast cancelled.")
    await callback.answer()

@router.callback_query(F.data == "broadcast:send")
async def broadcast_send_handler(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback, state):
        await callback.answer()
        return
    data = await state.get_data()
    text = (data.get("broadcast_text") or "").strip()
    if not text:
        await state.clear()
        await callback.message.answer("No broadcast message found.")
        await callback.answer()
        return
    db = get_session()
    try:
        users = db.query(User).all()
        sent = failed = 0
        for target in users:
            try:
                await callback.bot.send_message(chat_id=target.telegram_id, text=f"📢 Broadcast\n\n{text}")
                sent += 1
            except Exception:
                failed += 1
        await callback.message.answer(f"✅ <b>Broadcast complete</b>\n\nSent: <b>{sent}</b>\nFailed: <b>{failed}</b>", parse_mode="HTML")
    finally:
        db.close()
        await state.clear()
        await callback.answer()

@router.message(F.text == "📤 Upload")
async def upload_prompt_handler(message: Message):
    if not await require_admin(message):
        return
    await message.answer("Open the web uploader:\n\nhttp://127.0.0.1:8000/ui")

@router.message(F.text == "👤 Account")
async def account_handler(message: Message):
    db = get_session()
    try:
        user, _ = get_or_create_user(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
        text = f"👤 <b>Account</b>\n\nName: {user.full_name or '-'}\nUsername: @{user.username if user.username else '-'}\nTelegram ID: <code>{user.telegram_id}</code>\nFree credits: <b>{user.credits}</b>\nWallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\nUnlimited active: <b>{'Yes' if has_unlimited(user) else 'No'}</b>"
        if user.is_admin:
            text += "\nAdmin: Yes"
        await message.answer(text, parse_mode="HTML")
    finally:
        db.close()

@router.message(F.text == "💳 Balance")
async def balance_handler(message: Message):
    db = get_session()
    try:
        user, _ = get_or_create_user(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
        await message.answer(f"💳 <b>Balance</b>\n\nFree credits: <b>{user.credits}</b>\nWallet: <b>{cents_to_display(user.wallet_balance_cents)}</b>\nUnlimited active: <b>{'Yes' if has_unlimited(user) else 'No'}</b>\n\n{pricing_lines()}", parse_mode="HTML")
    finally:
        db.close()

@router.message(F.text == "ℹ️ Information")
async def info_handler(message: Message):
    await message.answer(f"ℹ️ <b>{BOT_NAME}</b>\n\nThis platform supports safe search previews and masked TXT/CSV exports for authorized datasets only.\nAdmin contact: {ADMIN_CONTACT}", parse_mode="HTML")

async def main():
    init_db()
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
