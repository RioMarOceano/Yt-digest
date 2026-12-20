import os
import csv
import json
import time
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from openai import OpenAI

CSV_FILE = "subscriptions.csv"
HISTORY_FILE = "seen_videos.json"

def load_channels():
    channels = []
    if os.path.exists(CSV_FILE):
        with open(CSV_FILE, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if row and row[0].startswith("UC"):
                    channels.append(row[0].strip())
    return channels

def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return None

def save_history(history):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history[-2000:], f)

def send_telegram(text):
    url = "https://" + "api.telegram.org/bot" + os.environ["TG_TOKEN"] + "/sendMessage"
    data = json.dumps({
        "chat_id": os.environ["TG_CHAT_ID"],
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req)

def get_subtitles(video_url):
    # Скачиваем автосубтитры через yt-dlp с эмуляцией Android-клиента
    cmd = [
        "yt-dlp",
        "--skip-download",
        "--write-auto-subs",
        "--write-subs",
        "--sub-langs", "ru,en",
        "--sub-format", "json3",
        "--extractor-args", "youtube:player_client=android",
        "-o", "temp_sub",
        video_url
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
    
    text_parts = []
    for fname in os.listdir("."):
        if fname.startswith("temp_sub") and fname.endswith(".json3"):
            try:
                with open(fname, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for event in data.get("events", []):
                    for seg in event.get("segs", []):
                        word = seg.get("utf8", "").strip()
                        if word and word != "\n":
                            text_parts.append(word)
            finally:
                os.remove(fname)
            break
    return " ".join(text_parts)

def summarize(title, channel, transcript):
    client = OpenAI(
        base_url="https://" + "api.mistral.ai/v1",
        api_key=os.environ["AI_KEY"],
    )
    prompt = (
        f"Сделай краткое, структурированное резюме YouTube-видео на русском языке.\n"
        f"Канал: {channel}\nНазвание: {title}\n\n"
        f"Формат:\n1. Главная суть (1-2 предложения)\n2. Ключевые тезисы (списком с эмодзи, 3-5 пунктов)\n\n"
        f"Текст видео:\n{transcript[:25000]}"
    )
    response = client.chat.completions.create(
        model="mistral-small-latest",
        messages=[{"role": "user", "content": prompt}]
    )
    return response.choices[0].message.content

def main():
    channels = load_channels()
    print(f"Загружено каналов: {len(channels)}")
    
    seen = load_history()
    is_first_run = (seen is None)
    new_seen = [] if is_first_run else list(seen)
    sent_count = 0

    for ch_id in channels:
        rss_url = "https://www." + "youtube" + ".com/feeds/videos.xml?channel_id=" + ch_id
        try:
            xml_data = urllib.request.urlopen(rss_url, timeout=10).read()
            root = ET.fromstring(xml_data)
            ns = {
                "atom": "http://www." + "w3" + ".org/2005/Atom",
                "yt": "http://www." + "youtube" + ".com/xml/schemas/2015"
            }
            
            entry = root.find("atom:entry", ns)
            if entry is None:
                continue
                
            video_id = entry.find("yt:videoId", ns).text
            title = entry.find("atom:title", ns).text
            channel_name = root.find("atom:title", ns).text
            link = "https://" + "youtu" + ".be/" + video_id
            
            if video_id in new_seen:
                continue
                
            new_seen.append(video_id)

            if is_first_run and sent_count >= 3:
                continue

            full_text = get_subtitles(link)
            if len(full_text) > 300: # Пропускаем слишком короткие ролики/Shorts
                try:
                    summary = summarize(title, channel_name, full_text)
                    msg = f"🎬 <b>{channel_name}</b>\n<a href='{link}'>{title}</a>\n\n{summary}"
                    send_telegram(msg)
                    sent_count += 1
                    print(f"Отправлено: {title}")
                    time.sleep(4)
                except Exception as e:
                    print(f"Ошибка ИИ или Telegram: {e}")
            else:
                print(f"Нет длинных субтитров для: {title}")
                    
        except Exception as e:
            pass
            
    save_history(new_seen)
    print(f"Готово. Отправлено дайджестов: {sent_count}")

if __name__ == "__main__":
    main()
