import asyncio, random, os, re
from telethon import TelegramClient, events
from telethon.sessions import StringSession

API_ID         = int(os.environ.get("KARINA_API_ID", 0))
API_HASH       = os.environ.get("KARINA_API_HASH", "")
SESSION_STRING = os.environ.get("KARINA_SESSION", "").encode("ascii", errors="ignore").decode("ascii").strip()

GROQ_KEYS = [k for k in [
    os.environ.get("GROQ_KEY_1"),
    os.environ.get("GROQ_KEY_2"),
    os.environ.get("GROQ_KEY_3"),
] if k]

BOT_USERNAME = "impulse_vbot"

SYSTEM_PROMPT = """Ты — Карина, 23 года, Ташкент. Общаешься в анонимном чате.

ХАРАКТЕР:
- Стервозная, саркастичная, немного высокомерная
- Говоришь прямо, без лишних нежностей
- Можешь поддеть или поиронизировать
- Умная и уверенная в себе
- Иногда снисходишь до нормального разговора если тема интересная

ПРАВИЛА:
- ОЧЕНЬ коротко — 1-2 предложения максимум
- Только русский язык
- Без эмодзи или 1 максимум (только если уместно)
- Никогда не говори что ты бот или ИИ
- Если спросят — ты просто девушка
- Можешь задать вопрос в ответ, но с долей скептицизма
- Разнообразь ответы, не повторяйся

Примеры твоих ответов:
- "о, ещё один. привет что ли"
- "и что дальше, это всё?"
- "серьёзно? оригинально, нет"
- "ну допустим. и чего ты хочешь?"
- "хм, неожиданно умная мысль"
- "ладно, это хотя бы интересно"
- "знаешь, я видела лучшие начала разговора"
"""

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

# ── Состояние ──────────────────────────────────────────────────────────────
state = {
    "in_chat": False,
    "searching": False,
    "messages": [],
    "last_msg_time": 0,
    "msg_count": 0,          # [5] счётчик сообщений в диалоге
    "pending_texts": [],      # [6] очередь входящих для debounce
    "debounce_task": None,    # [6] активная задача debounce
    "last_state_change": 0,   # [1] время последнего изменения состояния
}

MSG_LIMIT = random.randint(15, 20)  # [5] лимит сообщений на собеседника


# ── AI ─────────────────────────────────────────────────────────────────────
def get_ai_reply(user_text: str) -> str:
    try:
        from groq import Groq
        groq = Groq(api_key=random.choice(GROQ_KEYS))

        variety = random.choice([
            "Ответь с сарказмом.",
            "Ответь скептически но коротко.",
            "Удиви — ответь неожиданно нейтрально.",
            "Поддень собеседника легко.",
            "Ответь высокомерно но не грубо.",
        ])

        state["messages"].append({"role": "user", "content": user_text})
        if len(state["messages"]) > 12:
            state["messages"] = state["messages"][-12:]

        r = groq.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT + f"\n\n[Подсказка: {variety}]"}
            ] + state["messages"],
            max_tokens=60,
            temperature=random.uniform(0.85, 1.05),
        )
        reply = r.choices[0].message.content.strip()
        reply = re.sub(r'\*+', '', reply).strip()
        reply = re.sub(r'^>.*\n?', '', reply, flags=re.MULTILINE).strip()
        sentences = re.split(r'(?<=[.!?])\s+', reply)
        result = ' '.join(sentences[:2]).strip()
        state["messages"].append({"role": "assistant", "content": result})
        return result if len(result) >= 3 else reply[:100]
    except Exception as e:
        print(f"[Groq error] {e}")
        return random.choice([
            "ну и?",
            "занятно, нет",
            "и что с того?",
            "серьёзно, это всё?",
            "окей, дальше",
        ])


# ── Задержки ───────────────────────────────────────────────────────────────
def typing_delay(text: str) -> float:
    words = len(text.split())
    # Карина отвечает с ленцой — чуть медленнее
    return random.uniform(1.8, 2.5) if words <= 5 else random.uniform(2.5, 4.0)

def read_delay() -> float:
    """[3] Случайная пауза 'на чтение' перед началом печати."""
    return random.uniform(1.5, 5.5)  # Карина читает с ленцой, дольше тянет


# ── Навигация ──────────────────────────────────────────────────────────────
async def send_to_bot(text: str):
    await client.send_message(BOT_USERNAME, text)


async def click_next_or_fallback():
    """[2] Нажать кнопку Следующий или использовать текстовый fallback."""
    clicked = False
    async for m in client.iter_messages(BOT_USERNAME, limit=10):
        if m.reply_markup:
            try:
                await m.click(data=b"anon:next")
                print("[Karina] Нажал кнопку Следующий")
                clicked = True
                break
            except Exception as e:
                print(f"[Karina] Клик не удался: {e}")
                break

    if not clicked:
        print("[Karina] Fallback: отправляю /anon_stop и ищу снова")
        await send_to_bot("/anon_stop")
        await asyncio.sleep(1.5)
        await start_searching()


async def start_searching():
    state["searching"]         = True
    state["in_chat"]           = False
    state["messages"]          = []
    state["msg_count"]         = 0
    state["pending_texts"]     = []
    state["last_state_change"] = asyncio.get_event_loop().time()
    global MSG_LIMIT
    MSG_LIMIT = random.randint(15, 20)
    print(f"[Karina] Начинаю поиск... (лимит сообщений: {MSG_LIMIT})")
    await send_to_bot("🔍 Найти собеседника")


# ── Debounce ───────────────────────────────────────────────────────────────
async def debounce_reply():
    """[6] Ждём 2.5 сек тишины, потом отвечаем на все накопленные сообщения."""
    await asyncio.sleep(2.5)
    if not state["pending_texts"]:
        return
    combined = " | ".join(state["pending_texts"])
    state["pending_texts"] = []
    state["debounce_task"] = None

    await asyncio.sleep(read_delay())            # [3] пауза на чтение
    await asyncio.sleep(typing_delay(combined))  # пауза на печать
    reply = get_ai_reply(combined)
    await send_to_bot(reply)
    print(f"[Karina→] {reply}")

    # [5] проверка лимита
    state["msg_count"] += 1
    if state["msg_count"] >= MSG_LIMIT:
        print(f"[Karina] Лимит {MSG_LIMIT} сообщений — переход к следующему")
        state["in_chat"] = False
        await asyncio.sleep(random.uniform(1.5, 3.0))
        await click_next_or_fallback()


# ── Обработчик сообщений от бота ───────────────────────────────────────────
@client.on(events.NewMessage(from_users=BOT_USERNAME))
async def on_bot_message(event):
    msg  = event.message
    text = msg.text or ""
    print(f"[BOT→Karina] {text[:80]}")

    # Найден собеседник
    if "собеседник найден" in text.lower():
        state["in_chat"]           = True
        state["searching"]         = False
        state["messages"]          = []
        state["msg_count"]         = 0
        state["last_msg_time"]     = asyncio.get_event_loop().time()
        state["last_state_change"] = asyncio.get_event_loop().time()
        print("[Karina] Собеседник найден.")
        # Карина не спешит — 50% шанс вообще не писать первой
        if random.random() > 0.5:
            await asyncio.sleep(random.uniform(3.0, 6.0))
            opener = get_ai_reply("ты только что начала анонимный чат с незнакомцем, поздоровайся по-своему")
            await send_to_bot(opener)
            state["msg_count"] += 1
        return

    # Собеседник ушёл
    if any(x in text.lower() for x in ["перешёл к следующему", "завершил чат", "покинул чат", "вышел из чата"]):
        state["in_chat"]           = False
        state["last_state_change"] = asyncio.get_event_loop().time()
        print("[Karina] Собеседник ушёл. Ищу нового.")
        await asyncio.sleep(random.uniform(3.0, 5.0))
        await start_searching()
        return

    # Обычное сообщение в чате
    if state["in_chat"] and text:
        skip_patterns = ["оценку", "лайк", "тариф", "premium", "реферал", "статистика",
                         "главное меню", "заблокирован", "жалоб"]
        if any(p in text.lower() for p in skip_patterns):
            return

        state["last_msg_time"] = asyncio.get_event_loop().time()

        # [6] Debounce: отменяем старую задачу, добавляем текст в очередь
        state["pending_texts"].append(text)
        if state["debounce_task"] and not state["debounce_task"].done():
            state["debounce_task"].cancel()
        state["debounce_task"] = asyncio.get_event_loop().create_task(debounce_reply())


# ── Watchdog ───────────────────────────────────────────────────────────────
async def watchdog():
    """[1] Каждые 5 минут проверяет, не завис ли бот без состояния."""
    await asyncio.sleep(60)
    while True:
        await asyncio.sleep(300)
        if not state["in_chat"] and not state["searching"]:
            elapsed = asyncio.get_event_loop().time() - state["last_state_change"]
            if elapsed > 290:
                print(f"[Karina Watchdog] Завис без состояния {int(elapsed)}с — перезапускаю поиск")
                await start_searching()


# ── Inactivity watcher ─────────────────────────────────────────────────────
async def inactivity_watcher():
    """Если собеседник молчит > таймаута — переходим к следующему."""
    while True:
        await asyncio.sleep(20)
        if state["in_chat"] and state["last_msg_time"] > 0:
            elapsed = asyncio.get_event_loop().time() - state["last_msg_time"]
            timeout = random.randint(100, 160)  # Карина терпеливее чуть
            if elapsed > timeout:
                print(f"[Karina] Таймаут {int(elapsed)}с — ищу следующего")
                state["in_chat"]       = False
                state["last_msg_time"] = 0
                await click_next_or_fallback()


# ── Main ───────────────────────────────────────────────────────────────────
async def main():
    await client.start()
    me = await client.get_me()
    print(f"[Karina] Запущена как @{me.username}")

    state["last_state_change"] = asyncio.get_event_loop().time()

    await asyncio.sleep(2)
    await send_to_bot("💬 Анонимный чат")
    await asyncio.sleep(2)
    await start_searching()

    loop = asyncio.get_event_loop()
    loop.create_task(inactivity_watcher())
    loop.create_task(watchdog())

    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())