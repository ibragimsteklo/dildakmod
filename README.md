# DildakMod — Discord Модератор, Антикраш и Бэкап-бот

## Что входит в архив
- `bot.py` — основной код бота (антикраш, антиспам, аудит, бэкапы, восстановление, предупреждения).
- `database.py` — работа с базой данных SQLite (`data/dildakmod.db`) и сохранение JSON-снимков серверов (`data/backups/`).
- `config.py` — загрузка `.env`, лимиты антикраша и настройки по умолчанию.
- `.env.example` — шаблон переменных окружения (переименуйте в `.env` и вставьте токен).
- `requirements.txt` — зависимости Python.
- `data/dildakmod.db` — готовая база данных с таблицами `whitelist`, `guild_settings`, `audit_logs`, `warnings`, `backups`.
- `data/backups/` — директория для резервных копий серверов в формате JSON.

## Быстрый запуск
1. Установите зависимости:
   ```bash
   pip install -r requirements.txt
   ```
2. Скопируйте `.env.example` в `.env` и укажите свой `DISCORD_TOKEN`.
3. В Discord Developer Portal включите **Privileged Gateway Intents** (`Server Members Intent`, `Message Content Intent`).
4. Поставьте роль бота выше ролей модераторов/участников и запустите:
   ```bash
   python bot.py
   ```
5. На сервере выполните `!setup`.
