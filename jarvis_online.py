# jarvis_online.py
import platform
import os
import time
import threading
import socket
import smtplib
from email.message import EmailMessage
from datetime import datetime
import speech_recognition as sr
import pyttsx3
from PIL import ImageGrab
import cv2
import wikipedia
import subprocess
import winsound
from flask import Flask, request, jsonify, send_file
import queue
import uuid

# Optional TTS library for nicer remote audio output
try:
    from gtts import gTTS
    HAS_GTTS = True
except Exception:
    HAS_GTTS = False

# --- CONFIG ---
SIREN_SOUND_FILE = "siren.wav"
ALERT_EMAIL = "recipient@example.com"
EMAIL_FROM = "youremail@gmail.com"
EMAIL_PASSWORD = "your_app_password"
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
API_SECRET = "my_secret_key_123"
# --------------

# Console aesthetics (Windows)
if platform.system() == "Windows":
    os.system("title Jarvis Assistant (Online)")
    os.system("color 0A")
    os.system("cls")

banner = """
███████╗ █████╗ ██████╗ ██╗███████╗
██╔════╝██╔══██╗██╔══██╗██║██╔════╝
█████╗  ███████║██████╔╝██║█████╗  
██╔══╝  ██╔══██║██╔═══╝ ██║██╔══╝  
███████╗██║  ██║██║     ██║███████╗
╚══════╝╚═╝  ╚═╝╚═╝     ╚═╝╚══════╝
     JARVIS ACTIVATED ONLINE + VOICE
"""
print(banner)

# Speech recognizer and mic
recognizer = sr.Recognizer()
mic = sr.Microphone()

# Thread-safe queue for incoming commands (from voice or HTTP)
command_queue = queue.Queue()

# Flags / threads
alarm_thread = None
alarm_playing = threading.Event()
listening_active = threading.Event()
listening_active.set()

# Flask app
app = Flask(__name__)

# -------- Utility & TTS helpers --------
tts_engine_lock = threading.Lock()
def speak_local(text):
    """
    Speak locally (pyttsx3). Blocking for each chunk, but called in a background thread via speak_async.
    """
    try:
        with tts_engine_lock:
            engine = pyttsx3.init()
            engine.setProperty('rate', 165)
            voices = engine.getProperty('voices')
            if len(voices) > 1:
                engine.setProperty('voice', voices[1].id)
            engine.setProperty('volume', 1.0)
            engine.say(text)
            engine.runAndWait()
    except Exception as e:
        print("Local TTS error:", e)

def generate_audio_file(text, filename):
    """
    Generate an audio file for remote responses.
    Prefer gTTS (high-quality mp3), fallback to pyttsx3-generated WAV then convert if needed.
    """
    if HAS_GTTS:
        try:
            tts = gTTS(text=text, lang="en")
            tts.save(filename)
            return True
        except Exception as e:
            print("gTTS failed:", e)

    # Fallback: use pyttsx3 to create a WAV file (some platforms won't produce MP3).
    try:
        # pyttsx3 can save to file in some environments; attempt and hope for the best
        with tts_engine_lock:
            engine = pyttsx3.init()
            engine.setProperty('rate', 165)
            engine.save_to_file(text, filename)
            engine.runAndWait()
        return True
    except Exception as e:
        print("Fallback TTS save failed:", e)
        return False

def speak_async(text):
    """Spawn a thread to speak locally without blocking callers"""
    t = threading.Thread(target=speak_local, args=(text,), daemon=True)
    t.start()

# -------- Alarm --------
def play_alarm():
    if alarm_playing.is_set():
        speak_async("Alarm already playing.")
        return "Alarm already playing."
    alarm_playing.set()

    def alarm_loop():
        try:
            while alarm_playing.is_set():
                if os.path.isfile(SIREN_SOUND_FILE):
                    winsound.PlaySound(SIREN_SOUND_FILE, winsound.SND_FILENAME)
                else:
                    winsound.Beep(1000, 500)
                    time.sleep(0.1)
        except Exception as e:
            print("Alarm error:", e)

    global alarm_thread
    alarm_thread = threading.Thread(target=alarm_loop, daemon=True)
    alarm_thread.start()
    speak_async("Alarm started.")
    return "Alarm started."

def stop_alarm():
    alarm_playing.clear()
    winsound.PlaySound(None, winsound.SND_PURGE)
    speak_async("Alarm stopped.")
    return "Alarm stopped."

# -------- Utilities --------
def lock_screen():
    system = platform.system()
    try:
        if system == "Windows":
            import ctypes
            ctypes.windll.user32.LockWorkStation()
        else:
            os.system("loginctl lock-session")
        return "Locked screen."
    except Exception as e:
        return f"Failed to lock screen: {e}"

def take_screenshot():
    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"screenshot_{now}.png"
    try:
        img = ImageGrab.grab()
        img.save(filename)
        return f"Screenshot saved as {filename}"
    except Exception as e:
        return f"Failed to take screenshot: {e}"

def take_webcam_photo():
    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"webcam_{now}.png"
    try:
        cap = cv2.VideoCapture(0)
        ret, frame = cap.read()
        cap.release()
        if ret:
            cv2.imwrite(filename, frame)
            return f"Photo saved as {filename}"
        else:
            return "Could not access webcam."
    except Exception as e:
        return f"Webcam error: {e}"

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "Unknown"

def send_alert_email(subject="Security Alert from Jarvis", body="Jarvis triggered an alert."):
    try:
        msg = EmailMessage()
        msg["From"] = EMAIL_FROM
        msg["To"] = ALERT_EMAIL
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as smtp:
            smtp.starttls()
            smtp.login(EMAIL_FROM, EMAIL_PASSWORD)
            smtp.send_message(msg)
        return "Email sent."
    except Exception as e:
        return f"Failed to send email: {e}"

# -------- Command Processor --------
def process_command(command):
    command = (command or "").lower().strip()
    if not command:
        return "No command."

    # map commands to actions
    try:
        if "play alarm" in command or "start alarm" in command:
            result = play_alarm()
        elif "stop alarm" in command or "disable alarm" in command:
            result = stop_alarm()
        elif "screenshot" in command:
            result = take_screenshot()
        elif "photo" in command or "camera" in command:
            result = take_webcam_photo()
        elif "email" in command or "alert" in command:
            body = f"Alert triggered on {platform.node()} at {datetime.now()}\nLocal IP: {get_local_ip()}"
            result = send_alert_email(subject="Jarvis Security Alert", body=body)
        elif "time" in command or "date" in command:
            now = datetime.now().strftime("%H:%M:%S on %A, %d %B %Y")
            result = f"The current time is {now}"
            speak_async(result)
        elif "lock" in command or "lock screen" in command:
            result = lock_screen()
        elif "weather" in command:
            result = "Weather feature not configured. Please provide an API key and implement the call."
            speak_async(result)
        elif "shutdown" in command:
            speak_async("Shutting down system.")
            if platform.system() == "Windows":
                os.system("shutdown /s /t 1")
            else:
                os.system("sudo shutdown -h now")
            result = "Shutdown initiated."
        elif "restart" in command:
            speak_async("Restarting system.")
            if platform.system() == "Windows":
                os.system("shutdown /r /t 1")
            else:
                os.system("sudo reboot")
            result = "Restart initiated."
        elif "exit" in command or "stop jarvis" in command or "quit" in command:
            speak_async("Jarvis shutting down. Goodbye.")
            # Set flags to stop background listeners
            listening_active.clear()
            result = "Jarvis shutting down."
            # optional: call os._exit(0) or raise SystemExit in main thread
        else:
            # try simple wikipedia lookup as a fallback
            try:
                summary = wikipedia.summary(command, sentences=1)
                result = summary
                speak_async(result)
            except Exception:
                result = "Sorry, I didn't understand that."
                speak_async(result)

    except Exception as e:
        result = f"Error: {e}"
        speak_async(result)

    return result

# Worker thread to process queued commands (voice + HTTP)
def command_worker():
    while True:
        cmd, source = command_queue.get()
        if cmd is None:
            break
        print(f"[{datetime.now().strftime('%H:%M:%S')}] Processing ({source}): {cmd}")
        resp = process_command(cmd)
        # If the command wasn't already spoken inside process_command, speak the textual response
        if resp:
            # To avoid double-speaking, only speak if not already spoken (we used speak_async in some branches)
            if not resp.lower().startswith("error") and "shutting down" not in resp.lower():
                # speak minimal verbal ack if necessary
                speak_async(resp)
        command_queue.task_done()

# Start the worker
_worker_thread = threading.Thread(target=command_worker, daemon=True)
_worker_thread.start()

# -------- Speech recognition callback (wakeword detection) --------
WAKE_WORDS = ["jarvis", "hey jarvis", "ok jarvis"]

def sr_callback(recognizer, audio):
    if not listening_active.is_set():
        return
    try:
        text = recognizer.recognize_google(audio)
        text_l = text.lower()
        print("Heard:", text_l)
        # basic wake-word detection
        if any(w in text_l for w in WAKE_WORDS):
            # extract speech after wakeword
            # e.g. "jarvis take screenshot" -> "take screenshot"
            # remove all wake words occurrences
            cmd = text_l
            for w in WAKE_WORDS:
                cmd = cmd.replace(w, "")
            cmd = cmd.strip()
            if cmd:
                command_queue.put((cmd, "voice"))
            else:
                # If user only said wake-word, we can ask for instruction
                speak_async("Yes? What would you like me to do?")
    except sr.UnknownValueError:
        pass
    except sr.RequestError:
        speak_async("Network error with speech recognition.")
    except Exception as e:
        print("SR callback error:", e)

# -------- Flask endpoint for remote commands (returns audio + text) --------
@app.route("/command", methods=["POST"])
def remote_command():
    data = request.get_json(force=True)
    token = data.get("token", "")
    if token != API_SECRET:
        return jsonify({"error": "Unauthorized"}), 403
    command = data.get("command", "")
    if not command:
        return jsonify({"error": "No command received"}), 400

    # process the command synchronously to produce a spoken response and audio file
    response_text = process_command(command)
    # create a unique filename for this response
    audio_file = f"response_{uuid.uuid4().hex}.mp3"
    ok = generate_audio_file(response_text, audio_file)
    if not ok:
        # still return JSON text if audio generation failed
        return jsonify({"response": response_text, "audio": None}), 200

    # Return audio file (stream) and also JSON metadata header
    return send_file(audio_file, mimetype="audio/mpeg", download_name="jarvis_reply.mp3", as_attachment=False)

# -------- Main: start recognizer in background and run Flask --------
def main():
    # Warm up microphone and adjust for ambient noise once
    with mic as source:
        recognizer.adjust_for_ambient_noise(source, duration=1)
    # start background listener (non-blocking)
    stop_listening = recognizer.listen_in_background(mic, sr_callback, phrase_time_limit=6)
    print("Jarvis: Listening in background. Say 'Jarvis' to activate.")
    speak_async("Jarvis is online. Say Jarvis to activate me.")

    # Start Flask app in a separate thread so it doesn't block command processing
    flask_thread = threading.Thread(target=lambda: app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False), daemon=True)
    flask_thread.start()

    try:x
        # keep main thread alive; worker and background listener run in other threads
        while listening_active.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("KeyboardInterrupt — shutting down...")
    finally:
        stop_listening(wait_for_stop=False)
        # signal worker to exit
        command_queue.put((None, "system"))
        _worker_thread.join(timeout=2)
        print("Jarvis stopped.")

if __name__ == "__main__":
    main()
