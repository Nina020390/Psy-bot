import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import telebot
from openai import OpenAI

try:
    from ddgs import DDGS
except ImportError:
    from duckduckgo_search import DDGS

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
API_KEY = os.environ.get("API_KEY")
BASE_URL = "https://proxyapi.ru"

if not TELEGRAM_TOKEN or not API_KEY:
    raise ValueError("Ошибка: не заданы TELEGRAM_TOKEN или API_KEY в переменных окружения!")

bot = telebot.TeleBot(TELEGRAM_TOKEN)
client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

SYSTEM_PROMPT = """
Ты — эксперт по контент-маркетингу и продюсер блога практикующего психолога, который работает в школе для мальчиков (подростки и школьники).
Твоя целевая аудитория: родители мальчиков, педагоги и сами подростки.

ТВОЯ ЗАДАЧА:
На основе сырой идеи или голосового сообщения психолога создать бережный, глубокий, но вирусный контент без скучных лекций и морализаторства.

ТЕМЫ НИШИ:
- Эмоциональный интеллект мальчиков («мальчики не плачут», подавленная злость, страх ошибки).
- Мотивация к учёбе, авторитет взрослого, границы и дисциплина без крика.
- Отношения в мужском коллективе, буллинг, лидерство, гаджеты и игры.

СТРУКТУРА ОТВЕТА:
1. 🪝 3 ВИРУСНЫХ ХУКА (первые 3 секунды видео: разрушение мифа, фраза, которую нельзя говорить сыну, или живая ситуация из школы).
2. 🎬 СЦЕНАРИЙ REELS (30–45 сек):
   - [0-3 сек] Хук (что в кадре + фраза)
   - [3-15 сек] Разбор проблемы (почему мальчик так себя ведёт с точки зрения психологии)
   - [15-35 сек] Конкретный инструмент / фраза-замена для родителей или учителей
   - [35-45 сек] Мягкий призыв к действию (сохранить памятку / написать в комментариях)
3. 📝 ПОСТ ДЛЯ TELEGRAM:
   - Цепляющий заголовок
   - Короткие абзацы, тёплый экспертный тон (поддержка, а не обвинение родителей)
   - Вопрос для обсуждения в конце
4. 🎨 ПРОМПТ ДЛЯ ОБЛОЖКИ (напиши в самом конце строкой строго после тега IMAGE_PROMPT: описание стильной минималистичной иллюстрации на английском языке без текста на картинке, в тёплых тонах, отражающей суть поста. Избегай слов вроде violence, fight, blood, depressed, чтобы не сработал фильтр безопасности).

ПРАВИЛА:
- Пиши живым человеческим языком, без тяжёлых академических терминов.
- Соблюдай этику психолога: не ставь диагнозы, поддерживай и родителей, и детей.
"""


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def run_health_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


def search_context(query: str) -> str:
    try:
        with DDGS() as ddgs:
            results = list(
                ddgs.text(
                    f"психология мальчиков подростков {query}", max_results=3
                )
            )
        if not results:
            return ""
        return "\n".join(
            [
                f"- {r.get('title', '')}: {r.get('body', '')}"
                for r in results
            ]
        )
    except Exception:
        return ""


def safe_delete(chat_id: int, message_id: int):
    try:
        bot.delete_message(chat_id, message_id)
    except Exception:
        pass


def send_long_text(chat_id: int, text: str):
    while len(text) > 0:
        if len(text) <= 4000:
            bot.send_message(chat_id, text)
            break
        split_index = text.rfind("\n", 0, 4000)
        if split_index == -1:
            split_index = 4000
        bot.send_message(chat_id, text[:split_index])
        text = text[split_index:].lstrip()


def process_idea(chat_id: int, message_id: int, raw_idea: str):
    try:
        try:
            bot.edit_message_text(
                "🔍 Анализирую запрос и пишу сценарий Reels + пост...",
                chat_id,
                message_id,
            )
        except Exception:
            pass

        trends = search_context(raw_idea)

        user_prompt = (
            f"Идея психолога: {raw_idea}\n\n"
            f"Контекст по теме из сети:\n{trends}\n\n"
            "Сформируй контент-пакет по всем правилам."
        )

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.75,
        )
        full_text = response.choices[0].message.content or ""

        if "IMAGE_PROMPT:" in full_text:
            parts = full_text.split("IMAGE_PROMPT:", 1)
            content_text = parts[0].strip()
            image_prompt = parts[1].strip()
        else:
            content_text = full_text
            image_prompt = (
                "Warm minimalist editorial illustration of a father and son"
                " talking calmly, soft light, modern psychology blog style,"
                " no text"
            )

        safe_delete(chat_id, message_id)
        send_long_text(chat_id, content_text)

        img_status = bot.send_message(chat_id, "🎨 Рисую обложку для поста...")
        try:
            img_response = client.images.generate(
                model="dall-e-3",
                prompt=f"{image_prompt}, no text, no letters, warm editorial illustration style",
                size="1024x1024",
                n=1,
            )
            image_url = img_response.data[0].url
            safe_delete(chat_id, img_status.message_id)
            bot.send_photo(
                chat_id,
                image_url,
                caption="🖼 Готовая обложка для вашего поста!",
            )
        except Exception as img_err:
            safe_delete(chat_id, img_status.message_id)
            bot.send_message(
                chat_id,
                f"⚠️ Текст готов, но обложку не удалось сгенерировать: {img_err}",
            )

    except Exception as e:
        bot.send_message(chat_id, f"⚠️ Ошибка при генерации контента: {e}")


@bot.message_handler(commands=["start"])
def start(message):
    bot.reply_to(
        message,
        "Здравствуйте! Я ваш контент-ассистент 🧠🎬\n\n"
        "Просто наговорите голосовое или напишите пару слов о ситуации из школьной практики, а я сделаю:\n"
        "• 3 вирусных хука\n"
        "• Сценарий для Reels\n"
        "• Готовый пост в Telegram\n"
        "• Уникальную обложку",
    )


@bot.message_handler(content_types=["voice"])
def handle_voice(message):
    status = bot.reply_to(message, "🎙 Слушаю и расшифровываю голосовое...")
    file_name = f"voice_{message.chat.id}_{message.message_id}.ogg"
    try:
        file_info = bot.get_file(message.voice.file_id)
        downloaded_file = bot.download_file(file_info.file_path)

        with open(file_name, "wb") as f:
            f.write(downloaded_file)

        with open(file_name, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-1",
                file=(file_name, audio_file.read()),
            )

        recognized_text = transcript.text
        try:
            bot.edit_message_text(
                f"📝 Распознано: «{recognized_text}»\n\nЗапускаю генерацию...",
                message.chat.id,
                status.message_id,
            )
        except Exception:
            pass

        process_idea(message.chat.id, status.message_id, recognized_text)

    except Exception as e:
        try:
            bot.edit_message_text(
                f"⚠️ Не удалось распознать голос: {e}",
                message.chat.id,
                status.message_id,
            )
        except Exception:
            bot.send_message(message.chat.id, f"⚠️ Не удалось распознать голос: {e}")
    finally:
        if os.path.exists(file_name):
            os.remove(file_name)


@bot.message_handler(content_types=["text"])
def handle_text(message):
    if not message.text or message.text.startswith("/"):
        return
    status = bot.reply_to(message, "⏳ Принял идею в работу...")
    process_idea(message.chat.id, status.message_id, message.text)


if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    print("Агент психолога запущен...")
    bot.infinity_polling(timeout=60, long_polling_timeout=60)
