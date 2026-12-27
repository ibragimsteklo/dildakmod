# DildakMod

Модульный Discord-бот на Python (`discord.py`) с системой модерации, защитой от спама и массовых входов (anti-spam / anti-raid), интерактивной формой жалоб (Modal + кнопки), локальным хранением данных в SQLite, JSON-бэкапами структуры сервера и базовым воспроизведением аудиофайлов в голосовых каналах через `ffmpeg`.

## Структура проекта

```text
DildakMod/
├── .github/workflows/ci.yml   # Базовая проверка компиляции при пуше на GitHub
├── cogs/
│   ├── moderation.py          # Команды kick, ban, unban, mute, unmute, warn, warnings, clearwarns, clear
│   ├── reports.py             # Форма жалоб (Modal), панель жалоб и смена статуса жалоб
│   ├── security.py            # Anti-spam, anti-raid, аудит логов, whitelist, setup, protection, backup
│   └── voice_music.py         # Подключение к ГС и воспроизведение локальных треков из папки music/
├── bot.py                     # Точка входа, загрузка модулей (cogs), обработчик ошибок, !help
├── config.py                  # Загрузка настроек из окружения и путей проекта
├── database.py                # Работа с локальной базой SQLite (data/dildakmod.db)
├── utils.py                   # Вспомогательные Embed-карточки, проверка иерархии ролей и отправка логов
├── requirements.txt           # Зависимости Python
├── pyproject.toml             # Конфигурация проекта и линтера
├── .env.example               # Пример файла переменных окружения
└── .gitignore                 # Исключения для Git (.env, .venv, data/, music/, __pycache__)
```

## Быстрый старт (Linux Mint / Ubuntu)

1. **Клонируйте репозиторий и перейдите в папку проекта:**
   ```bash
   git clone <URL_ВАШЕГО_РЕПОЗИТОРИЯ>
   cd DildakMod
   ```

2. **Создайте и активируйте виртуальное окружение:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. **Установите зависимости Python и `ffmpeg` (для голосового канала):**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   sudo apt update && sudo apt install -y ffmpeg
   ```

4. **Настройте `.env`:**
   ```bash
   cp .env.example .env
   nano .env
   ```
   Укажите ваш `DISCORD_TOKEN` (и при необходимости `BOT_PREFIX`).

5. **Включите нужные Intents в Discord Developer Portal:**
   - **Server Members Intent**
   - **Message Content Intent**

6. **Запустите бота:**
   ```bash
   python bot.py
   ```

## Как закинуть на GitHub

```bash
git init
git branch -M main
git add .
git commit -m "Initial commit: DildakMod v2.0"
git remote add origin https://github.com/<ВАШ_ЛОГИН>/<ВАШ_РЕПОЗИТОРИЙ>.git
git push -u origin main
```

Перед отправкой убедитесь, что файл `.env` не добавлен в индекс Git (он уже прописан в `.gitignore`).
