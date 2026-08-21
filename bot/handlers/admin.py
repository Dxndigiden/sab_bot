import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from loguru import logger

from bot.keyboards import admin_panel_keyboard, delete_team_keyboard
from bot.states import AdminState
from core.config import settings
from database.crud import (
    delete_team_by_id,
    get_all_teams,
    get_stats,
    search_teams,
)
from schemas.team import ManualTeamCreate
from services.team_service import (
    RegistrationClosedError,
    admin_add_team,
    broadcast,
    build_excel,
    send_confirmation_requests,
)

router = Router()

_RU_NAME = re.compile(r'^([а-яёА-ЯЁ]+ ){1,2}[а-яёА-ЯЁ]+$')


def _is_admin(user_id: int) -> bool:
    return user_id in settings.admin_ids


@router.message(F.text == '⚙️ Админ-панель')
async def show_admin_panel(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer('❌ Доступ запрещён.')
        return
    stats = await get_stats()
    await message.answer(
        f'⚙️ <b>Админ-панель</b>\n\n'
        f'📊 Зарегистрировано: <b>{stats["total"]}</b>\n'
        f'✅ Подтверждено: <b>{stats["confirmed"]}</b>\n'
        f'⏳ Ожидает: <b>{stats["pending"]}</b>',
        reply_markup=admin_panel_keyboard(),
        parse_mode='HTML',
    )


@router.callback_query(F.data == 'admin_stats')
async def admin_stats(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    stats = await get_stats()
    await callback.message.edit_text(
        f'📊 <b>Статистика турнира</b>\n\n'
        f'👥 Всего команд: <b>{stats["total"]}</b>\n'
        f'✅ Подтверждено: <b>{stats["confirmed"]}</b>\n'
        f'⏳ Ожидает подтверждения: <b>{stats["pending"]}</b>',
        reply_markup=admin_panel_keyboard(),
        parse_mode='HTML',
    )
    await callback.answer()


@router.callback_query(F.data == 'admin_broadcast')
async def admin_broadcast_start(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    await state.set_state(AdminState.broadcast_text)
    await callback.message.answer(
        '✏️ Введите сообщение для рассылки всем командам:'
    )
    await callback.answer()


@router.message(AdminState.broadcast_text)
async def admin_broadcast_send(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer('⚠️ Текст не может быть пустым.')
        return
    sent, failed = await broadcast(message.bot, message.text)
    logger.info(
        'Рассылка: отправлено={}, не доставлено={} (admin={})',
        sent,
        len(failed),
        message.from_user.id,
    )
    result_text = (
        f'📢 <b>Рассылка завершена</b>\n\n'
        f'✅ Доставлено: <b>{sent}</b>\n'
        f'❌ Не доставлено: <b>{len(failed)}</b>'
    )
    if failed:
        details = '\n'.join(f'• {name} — {reason}' for name, reason in failed)
        result_text += f'\n\n<b>Причины:</b>\n{details}'
    await message.answer(result_text, parse_mode='HTML')
    await state.clear()


@router.callback_query(F.data == 'admin_request_confirm')
async def admin_request_confirm(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    await callback.answer('Отправляю запросы…')
    sent = await send_confirmation_requests(callback.bot)
    logger.info(
        'Запросы подтверждения отправлены: {} команд (admin={})',
        sent,
        callback.from_user.id,
    )
    await callback.message.answer(
        f'📩 Запрос подтверждения отправлен <b>{sent}</b> командам.\n'
        f'(Уже подтверждённые — пропущены)',
        parse_mode='HTML',
    )


@router.callback_query(F.data == 'admin_export_excel')
async def admin_export_excel(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    teams = await get_all_teams()
    if not teams:
        await callback.answer('Нет зарегистрированных команд.', show_alert=True)
        return
    xlsx_bytes = build_excel(teams)
    file = BufferedInputFile(file=xlsx_bytes, filename='teams.xlsx')
    logger.info(
        'Excel выгружен: {} команд (admin={})',
        len(teams),
        callback.from_user.id,
    )
    await callback.message.answer_document(
        file, caption=f'📊 Команд в базе: {len(teams)}'
    )
    await callback.answer()


@router.callback_query(F.data == 'admin_search')
async def admin_search_start(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    await state.set_state(AdminState.search_query)
    await callback.message.answer(
        '🔍 Введите название команды или имя капитана:'
    )
    await callback.answer()


@router.message(AdminState.search_query)
async def admin_search_result(message: Message, state: FSMContext) -> None:
    query = (message.text or '').strip()
    if not query:
        await message.answer('⚠️ Введите запрос.')
        return
    teams = await search_teams(query)
    await state.clear()
    if not teams:
        await message.answer(f'🔍 По запросу «{query}» ничего не найдено.')
        return
    lines = [f'🔍 Найдено команд: {len(teams)}\n']
    for t in teams:
        status = '✅' if t.confirmed else '⏳'
        manual = ' ✍️ вручную' if t.is_manual else ''
        lines.append(
            f'{status} <b>{t.team_name}</b>{manual}\n'
            f'   Капитан: {t.captain_name}\n'
            f'   Телефон: {t.phone}\n'
            f'   @{t.tg_username or "—"}'
        )
    await message.answer('\n\n'.join(lines), parse_mode='HTML')


@router.callback_query(F.data == 'admin_delete_team')
async def admin_delete_team_list(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    teams = await get_all_teams()
    if not teams:
        await callback.answer('Команд нет.', show_alert=True)
        return
    await callback.message.edit_text(
        '🗑 Выберите команду для удаления:',
        reply_markup=delete_team_keyboard(teams),
    )
    await callback.answer()


@router.callback_query(F.data.startswith('delete_team_'))
async def admin_delete_team_confirm(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    team_id = int(callback.data.removeprefix('delete_team_'))
    deleted = await delete_team_by_id(team_id)
    if deleted:
        logger.info(
            'Команда id={} удалена админом (admin={})',
            team_id,
            callback.from_user.id,
        )
        await callback.answer('✅ Команда удалена.', show_alert=True)
    else:
        await callback.answer(
            '⚠️ Команда не найдена — возможно, уже удалена.', show_alert=True
        )
    teams = await get_all_teams()
    if teams:
        await callback.message.edit_reply_markup(
            reply_markup=delete_team_keyboard(teams)
        )
    else:
        await callback.message.edit_text('✅ Все команды удалены.')


@router.callback_query(F.data == 'admin_add_manual')
async def admin_add_manual_start(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not _is_admin(callback.from_user.id):
        return await callback.answer('Нет доступа', show_alert=True)
    await state.set_state(AdminState.manual_phone)
    await callback.message.answer(
        '➕ <b>Ручное добавление команды</b>\n\n'
        'В любой момент отправьте /cancel, чтобы отменить.\n\n'
        '📱 Введите <b>номер телефона</b> капитана (в любом формате):',
        parse_mode='HTML',
    )
    await callback.answer()


async def _manual_cancel_check(message: Message, state: FSMContext) -> bool:
    if (message.text or '').strip() == '/cancel':
        await state.clear()
        await message.answer('❌ Добавление команды отменено.')
        return True
    return False


@router.message(AdminState.manual_phone)
async def admin_manual_phone(message: Message, state: FSMContext) -> None:
    if await _manual_cancel_check(message, state):
        return
    phone = (message.text or '').strip()
    if not (5 <= len(phone) <= 20):
        await message.answer(
            '⚠️ Похоже на некорректный номер. Введите телефон ещё раз:'
        )
        return
    await state.update_data(phone=phone)
    await state.set_state(AdminState.manual_team_name)
    await message.answer(
        '✏️ Введите <b>название команды</b>:', parse_mode='HTML'
    )


@router.message(AdminState.manual_team_name)
async def admin_manual_team_name(message: Message, state: FSMContext) -> None:
    if await _manual_cancel_check(message, state):
        return
    name = (message.text or '').strip()
    if not (2 <= len(name) <= 50):
        await message.answer(
            '⚠️ Название должно быть от 2 до 50 символов. Введите ещё раз:'
        )
        return
    await state.update_data(team_name=name)
    await state.set_state(AdminState.manual_captain_name)
    await message.answer(
        '👤 Введите <b>имя и фамилию капитана</b> (2–3 слова на русском):',
        parse_mode='HTML',
    )


async def _manual_player_step(
    message: Message,
    state: FSMContext,
    field: str,
    next_state,
    next_prompt: str,
) -> None:
    if await _manual_cancel_check(message, state):
        return
    value = (message.text or '').strip()
    if not _RU_NAME.match(value):
        await message.answer(
            '⚠️ Введите 2 или 3 слова на русском языке.\nНапример: Иван Иванов'
        )
        return
    await state.update_data({field: value})
    await state.set_state(next_state)
    await message.answer(next_prompt, parse_mode='HTML')


@router.message(AdminState.manual_captain_name)
async def admin_manual_captain(message: Message, state: FSMContext) -> None:
    await _manual_player_step(
        message,
        state,
        'captain_name',
        AdminState.manual_player2,
        '👥 Введите <b>имя и фамилию Игрока 2</b>:',
    )


@router.message(AdminState.manual_player2)
async def admin_manual_player2(message: Message, state: FSMContext) -> None:
    await _manual_player_step(
        message,
        state,
        'player2',
        AdminState.manual_player3,
        '👥 Введите <b>имя и фамилию Игрока 3</b>:',
    )


@router.message(AdminState.manual_player3)
async def admin_manual_player3(message: Message, state: FSMContext) -> None:
    await _manual_player_step(
        message,
        state,
        'player3',
        AdminState.manual_substitute,
        '🔄 Введите <b>имя и фамилию запасного игрока</b>:',
    )


@router.message(AdminState.manual_substitute)
async def admin_manual_substitute(message: Message, state: FSMContext) -> None:
    if await _manual_cancel_check(message, state):
        return
    value = (message.text or '').strip()
    if not _RU_NAME.match(value):
        await message.answer(
            '⚠️ Введите 2 или 3 слова на русском языке.\nНапример: Иван Иванов'
        )
        return
    await state.update_data(substitute=value)
    await state.set_state(AdminState.manual_tg_username)
    await message.answer(
        '💬 Введите <b>telegram-username</b> капитана без «@»\n'
        '(если неизвестен — отправьте «-»):',
        parse_mode='HTML',
    )


@router.message(AdminState.manual_tg_username)
async def admin_manual_finish(message: Message, state: FSMContext) -> None:
    if await _manual_cancel_check(message, state):
        return
    raw = (message.text or '').strip().lstrip('@')
    tg_username = None if raw in ('', '-') else raw

    data = await state.get_data()
    payload = ManualTeamCreate(
        telegram_id=None,
        tg_username=tg_username,
        phone=data['phone'],
        team_name=data['team_name'],
        captain_name=data['captain_name'],
        player2=data['player2'],
        player3=data['player3'],
        substitute=data['substitute'],
    )

    try:
        team = await admin_add_team(payload, added_by=message.from_user.id)
    except RegistrationClosedError:
        await message.answer(
            '😔 Достигнут лимит команд — сначала увеличьте MAX_TEAMS.'
        )
        await state.clear()
        return

    if team is None:
        await message.answer(
            '❌ Не удалось сохранить — телефон или название команды уже заняты.\n'
            'Попробуйте снова: ➕ Добавить команду вручную.'
        )
        await state.clear()
        return

    logger.info(
        "Команда добавлена вручную: '{}' (admin={})",
        team.team_name,
        message.from_user.id,
    )
    await message.answer(
        f'✅ <b>Команда добавлена вручную</b>\n\n'
        f'🏀 <b>Команда:</b> {team.team_name}\n'
        f'👤 <b>Капитан:</b> {team.captain_name}\n'
        f'👥 <b>Игрок 2:</b> {team.player2}\n'
        f'👥 <b>Игрок 3:</b> {team.player3}\n'
        f'🔄 <b>Запасной:</b> {team.substitute}\n'
        f'📱 <b>Телефон:</b> {team.phone}\n'
        f'💬 <b>Telegram:</b> @{team.tg_username or "—"}\n\n'
        f'✍️ Отметка: внесена вручную — этой команде не будут приходить '
        f'рассылки и запросы подтверждения (бот с ней не переписывался).',
        parse_mode='HTML',
    )
    await state.clear()


@router.callback_query(F.data == 'admin_back')
async def admin_back(callback: CallbackQuery) -> None:
    stats = await get_stats()
    await callback.message.edit_text(
        f'⚙️ <b>Админ-панель</b>\n\n'
        f'📊 Зарегистрировано: <b>{stats["total"]}</b>\n'
        f'✅ Подтверждено: <b>{stats["confirmed"]}</b>\n'
        f'⏳ Ожидает: <b>{stats["pending"]}</b>',
        reply_markup=admin_panel_keyboard(),
        parse_mode='HTML',
    )
    await callback.answer()
