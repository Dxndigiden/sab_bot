from aiogram.fsm.state import StatesGroup, State


class RegistrationState(StatesGroup):
    phone = State()
    team_name = State()
    captain_name = State()
    player2 = State()
    player3 = State()
    substitute = State()


class AdminState(StatesGroup):
    broadcast_text = State()  # ждём текст рассылки
    search_query = State()  # ждём поисковый запрос
    delete_confirm = State()  # ждём выбора команды для удаления

    # Ручное добавление команды админом — та же анкета, что и при самостоятельной
    # регистрации, но без обмена сообщениями с ботом от лица участника.
    manual_phone = State()
    manual_team_name = State()
    manual_captain_name = State()
    manual_player2 = State()
    manual_player3 = State()
    manual_substitute = State()
    manual_tg_username = State()