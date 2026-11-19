import telebot

bot = telebot.TeleBot("YOUR_NEW_TOKEN")

bot.send_message(
    "6846813893",
    "Hello! Telegram notification is working."
)

print("Message sent!")