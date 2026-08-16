"""
Бизнес-логика бота — между хендлерами и CRUD.
Хендлеры только принимают апдейты и вызывают сервисы.
"""

from aiogram import Bot

from core.config import settings
from database import crud
from schemas.team import TeamCreate, TeamRead, ManualTeamCreate


async def register_team(data: TeamCreate) -> TeamRead | None:
    """
    Регистрирует команду. None — дубликат.
    Если MAX_TEAMS задан и лимит достигнут — тоже None (но отдельный кейс — ниже).
    """
    if settings.MAX_TEAMS and (await crud.get_stats())['total'] >= settings.MAX_TEAMS:
        raise RegistrationClosedError('Достигнут лимит команд')

    team = await crud.create_team(data)
    if team is None:
        return None
    return TeamRead.model_validate(team)


async def admin_add_team(data: ManualTeamCreate, added_by: int) -> TeamRead | None:
    """
    Ручное добавление команды админом (по тем же полям, что и у самостоятельной регистрации).
    None — дубликат по телефону/названию команды.
    Команда помечается is_manual=True — рассылки/запросы подтверждения её пропускают,
    т.к. бот с этим человеком никогда не переписывался и не может писать первым.
    """
    if settings.MAX_TEAMS and (await crud.get_stats())['total'] >= settings.MAX_TEAMS:
        raise RegistrationClosedError('Достигнут лимит команд')

    team = await crud.create_team_manual(data, added_by=added_by)
    if team is None:
        return None
    return TeamRead.model_validate(team)


class RegistrationClosedError(Exception):
    pass


async def send_confirmation_requests(bot: Bot) -> int:
    """
    Рассылает запросы подтверждения только тем, кто ещё не подтвердил.
    Сохраняет confirm_msg_id, чтобы потом удалить сообщение.
    Возвращает количество успешно отправленных.
    """
    from bot.keyboards.inline import confirm_keyboard

    teams = await crud.get_unconfirmed_teams()
    sent = 0
    for team in teams:
        if team.telegram_id is None:
            # Внесена вручную админом — боту с этим человеком писать нельзя,
            # реального диалога с ним никогда не было.
            continue
        try:
            msg = await bot.send_message(
                chat_id=team.telegram_id,
                text=(
                    '🏀 <b>SAB Tournament</b>\n\n'
                    'Подтвердите участие вашей команды <b>{}</b> в турнире.\n'
                    'Если не подтвердите — заявка будет отклонена.'
                ).format(team.team_name),
                reply_markup=confirm_keyboard(),
                parse_mode='HTML',
            )
            await crud.set_confirm_msg_id(team.telegram_id, msg.message_id)
            sent += 1
        except Exception:
            continue
    return sent


async def confirm_participation(telegram_id: int, bot: Bot, chat_id: int, msg_id: int) -> bool:
    """Подтверждает + удаляет сообщение с кнопками."""
    try:
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except Exception:
        pass
    return await crud.confirm_team(telegram_id)


async def decline_participation(telegram_id: int, bot: Bot, chat_id: int, msg_id: int) -> bool:
    """Отказ = удаление команды + удаление сообщения с кнопками."""
    try:
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except Exception:
        pass
    return await crud.delete_team(telegram_id)


async def broadcast(bot: Bot, text: str) -> tuple[int, list[tuple[str, str]]]:
    """Рассылает текст всем командам.

    Возвращает (sent, failed), где failed — список (название_команды, причина).
    Причины: Telegram сообщает точный текст ошибки (например, "bot was
    blocked by the user" или "user is deactivated") — раньше это молча
    проглатывалось, из-за чего не было понятно, кому и почему не дошло.

    Команды, внесённые админом вручную (telegram_id=None), в рассылку не
    попадают вовсе — боту им физически некуда писать, это не ошибка.
    """
    teams = await crud.get_all_teams()
    sent = 0
    failed: list[tuple[str, str]] = []
    for team in teams:
        if team.telegram_id is None:
            continue
        try:
            await bot.send_message(team.telegram_id, text, parse_mode='HTML')
            sent += 1
        except Exception as e:
            failed.append((team.team_name, str(e)))
    return sent, failed


def build_excel(teams) -> bytes:
    """Собирает Excel-файл из списка команд, возвращает bytes."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    import io

    wb = Workbook()
    ws = wb.active
    ws.title = 'Команды'

    headers = [
        '#',
        'Команда',
        'Капитан',
        'Игрок 2',
        'Игрок 3',
        'Запасной',
        'Телефон',
        'Telegram',
        'Подтверждено',
        'Внесено вручную',
    ]
    header_font = Font(bold=True, color='FFFFFF')
    header_fill = PatternFill('solid', fgColor='1F6AA5')

    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal='center')

    for row, t in enumerate(teams, 2):
        ws.append(
            [
                row - 1,
                t.team_name,
                t.captain_name,
                t.player2,
                t.player3,
                t.substitute,
                t.phone,
                f'@{t.tg_username}' if t.tg_username else '—',
                '✅ Да' if t.confirmed else '❌ Нет',
                '✍️ Да' if t.is_manual else '—',
            ]
        )

    # авто-ширина колонок
    for col in ws.columns:
        max_len = max((len(str(c.value or '')) for c in col), default=0)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 2, 12)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
