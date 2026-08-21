from aiogram.fsm.state import State, StatesGroup


class RegistrationState(StatesGroup):
    phone = State()
    team_name = State()
    captain_name = State()
    player2 = State()
    player3 = State()
    substitute = State()


class AdminState(StatesGroup):
    broadcast_text = State()
    search_query = State()
    delete_confirm = State()

    manual_phone = State()
    manual_team_name = State()
    manual_captain_name = State()
    manual_player2 = State()
    manual_player3 = State()
    manual_substitute = State()
    manual_tg_username = State()
