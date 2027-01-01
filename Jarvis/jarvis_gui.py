"""A small graphical window for Jarvis: an animated orb, the conversation, a text box and a push-to-talk button.

Run with:  python jarvis.py --gui   (add --text if you don't have a microphone)
"""

import math
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox

import hotkeys
import jarvis

BACKGROUND = "#0b1220"
PANEL = "#111a2e"
TEXT = "#e6edf7"
MUTED = "#8a9bb8"
STATE_COLORS = {"idle": "#1f8ef1", "listening": "#2ecc71", "thinking": "#f5a623", "speaking": "#00d4ff"}
STATE_LABELS = {"idle": "Ready", "listening": "Listening...", "thinking": "Thinking...", "speaking": "Speaking..."}


def save_settings(
    config,
    assistant_name,
    user_name,
    language,
    city,
    voice_rate,
    *,
    ai_enabled=None,
    ai_base_url=None,
    ai_model=None,
    ai_api_key=None,
    voice_id_enabled=None,
    voice_id_threshold=None,
):
    assistant_name = assistant_name.strip()
    if not assistant_name:
        raise ValueError("Assistant name cannot be blank.")
    if language not in jarvis.STRINGS:
        raise ValueError("Choose a supported language.")
    try:
        voice_rate = int(voice_rate)
    except (TypeError, ValueError):
        raise ValueError("Speech rate must be a number between 80 and 300.") from None
    if not 80 <= voice_rate <= 300:
        raise ValueError("Speech rate must be between 80 and 300.")

    ai = dict(config.get("ai", {}))
    if ai_enabled is not None:
        ai["enabled"] = bool(ai_enabled)
    if ai_base_url is not None:
        url = ai_base_url.strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            raise ValueError("Proxy / Base URL must start with http:// or https://.")
        ai["base_url"] = url
    if ai_model is not None:
        ai["model"] = ai_model.strip()
    if ai_api_key is not None:
        ai["api_key"] = ai_api_key.strip()
    if ai.get("enabled") and not ai.get("base_url"):
        raise ValueError("Proxy / Base URL cannot be blank when AI is enabled.")

    vid = dict(config.get("voice_id", {}))
    if voice_id_enabled is not None:
        vid["enabled"] = bool(voice_id_enabled)
    if voice_id_threshold is not None:
        try:
            thresh = float(voice_id_threshold)
        except (TypeError, ValueError):
            raise ValueError("Voice ID threshold must be between 0.1 and 0.9.") from None
        if not 0.1 <= thresh <= 0.9:
            raise ValueError("Voice ID threshold must be between 0.1 and 0.9.")
        vid["threshold"] = thresh

    updated = {
        **config,
        "assistant_name": assistant_name,
        "user_name": user_name.strip(),
        "language": language,
        "city": city.strip(),
        "voice_rate": voice_rate,
        "ai": ai,
        "voice_id": vid,
    }
    jarvis.save_config(updated)
    return updated


class JarvisWindow:
    def __init__(self, lang=None, text_mode=False, offline=False, ai=None, wake_word=False):
        self.options = {"lang": lang, "text_mode": text_mode, "offline": offline, "ai": ai, "wake_word": wake_word}
        self.events: queue.Queue = queue.Queue()
        self.commands: queue.Queue = queue.Queue()
        self.assistant = None
        self.microphone_available = not text_mode
        self.state = "thinking"
        self.tick = 0

        if sys.platform == "win32":
            try:  # render crisply on high-DPI screens instead of letting Windows blur a stretched window
                import ctypes

                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                pass

        self.root = tk.Tk()
        self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        size = self.px
        self.root.title("Jarvis")
        self.root.geometry(f"{size(520)}x{size(680)}")
        self.root.minsize(size(420), size(520))
        self.root.configure(bg=BACKGROUND)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-space>", self.push_to_talk)
        self.root.bind("<Escape>", self.stop_speaking)

        self.canvas = tk.Canvas(self.root, width=size(220), height=size(220), bg=BACKGROUND, highlightthickness=0)
        self.canvas.pack(pady=(size(18), 0))
        status_bar = tk.Frame(self.root, bg=BACKGROUND)
        status_bar.pack(fill=tk.X, padx=size(16))
        self.status = tk.Label(status_bar, text="Starting...", bg=BACKGROUND, fg=MUTED, font=("Segoe UI", 11))
        self.status.pack(side=tk.LEFT, expand=True)
        tk.Button(
            status_bar, text="Settings", command=self.open_settings, bg=PANEL, fg=TEXT,
            activebackground="#1b2942", activeforeground=TEXT, relief=tk.FLAT,
            font=("Segoe UI", 10), cursor="hand2",
        ).pack(side=tk.RIGHT)

        # The input bar is packed before the log so a short window shrinks the log, not the bar.
        bar = tk.Frame(self.root, bg=BACKGROUND)
        bar.pack(side=tk.BOTTOM, fill=tk.X, padx=size(16), pady=(0, size(16)))
        self.log = tk.Text(self.root, wrap=tk.WORD, bg=PANEL, fg=TEXT, relief=tk.FLAT, font=("Segoe UI", 11),
                           padx=size(12), pady=size(10), state=tk.DISABLED, cursor="arrow")
        self.log.tag_configure("assistant", foreground="#7fd1ff", spacing3=size(8))
        self.log.tag_configure("user", foreground=TEXT, justify=tk.RIGHT, spacing3=size(8))
        self.log.tag_configure("system", foreground=MUTED, spacing3=size(8))
        self.log.pack(fill=tk.BOTH, expand=True, padx=size(16), pady=size(12))

        self.entry = tk.Entry(bar, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief=tk.FLAT, font=("Segoe UI", 12))
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=size(8))
        self.entry.bind("<Return>", self.send_text)
        self.entry.focus_set()
        button = {"bg": "#1f8ef1", "fg": "white", "activebackground": "#3aa0ff", "relief": tk.FLAT,
                  "font": ("Segoe UI", 11, "bold"), "cursor": "hand2", "padx": size(12)}
        self.send_button = tk.Button(bar, text="Send", command=self.send_text, **button)
        self.send_button.pack(side=tk.LEFT, padx=(size(8), 0), ipady=size(4))
        live_default = not text_mode and not wake_word
        mic_text = "🎤 Live" if live_default else "🎤 Speak"
        mic_bg = "#27ae60" if live_default else "#1f8ef1"
        self.mic_button = tk.Button(bar, text=mic_text, command=self.push_to_talk, **{**button, "bg": mic_bg})
        if not text_mode:
            self.mic_button.pack(side=tk.LEFT, padx=(size(8), 0), ipady=size(4))
        self.stop_button = tk.Button(bar, text="Stop", command=self.stop_speaking, **button)

        self.hotkeys = hotkeys.GlobalHotkeys(
            on_talk=lambda: self.root.after(0, self.push_to_talk),
            on_stop=lambda: self.root.after(0, self.stop_speaking),
        )
        self.hotkeys.start()
        threading.Thread(target=self.worker, daemon=True).start()
        self.root.after(40, self.update)

    def px(self, pixels: float) -> int:
        """Scale a size designed for a 96 DPI screen to the current screen."""
        return round(pixels * self.scale)

    # ---- Background thread running the assistant ----

    def worker(self):
        if sys.platform == "win32":
            import comtypes  # the Windows speech engine needs COM set up in the thread that uses it

            comtypes.CoInitialize()

        def on_event(kind, text):
            self.events.put((kind, text))

        try:
            try:
                assistant = jarvis.Jarvis(input_queue=self.commands, on_event=on_event, **self.options)
            except (AttributeError, OSError) as exc:
                self.events.put(("no_mic", f"No microphone available ({exc}), so you can type your commands instead."))
                assistant = jarvis.Jarvis(input_queue=self.commands, on_event=on_event, **{**self.options,
                                                                                           "text_mode": True})
        except (AttributeError, OSError, RuntimeError, ValueError) as exc:
            self.events.put(("startup_failed", str(exc)))
            return
        self.assistant = assistant
        self.events.put(("ready", assistant.name))
        try:
            assistant.wish_me()
            assistant.run()
        except EOFError:
            return
        except (AttributeError, OSError, RuntimeError) as exc:
            self.events.put(("startup_failed", f"Assistant stopped: {exc}"))
            return
        self.events.put(("quit", ""))

    # ---- User actions ----

    def send_text(self, _event=None):
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, tk.END)
            self.commands.put(text)

    def push_to_talk(self, _event=None):
        if not self.microphone_available:
            return "break"
        if self.assistant is not None and not self.options.get("wake_word"):
            if self.assistant.auto_listen.is_set():
                self.assistant.auto_listen.clear()
                self.mic_button.configure(text="🎤 Paused", bg="#1f8ef1")
            else:
                self.assistant.auto_listen.set()
                self.mic_button.configure(text="🎤 Live", bg="#27ae60")
        else:
            self.commands.put(jarvis.MIC)
        return "break"

    def stop_speaking(self, _event=None):
        if self.assistant is not None:
            self.assistant.stop_speaking()
        return "break"

    def close(self):
        self.hotkeys.stop()
        self.stop_speaking()
        self.commands.put(None)
        self.root.destroy()

    def open_settings(self):
        config = jarvis.load_config()
        dialog = tk.Toplevel(self.root)
        dialog.title("Jarvis settings")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(bg=BACKGROUND)
        dialog.grab_set()

        fields = tk.Frame(dialog, bg=BACKGROUND)
        fields.pack(fill=tk.BOTH, padx=self.px(20), pady=self.px(16))
        ai_cfg = config.get("ai", {})
        vid_cfg = config.get("voice_id", {})
        ai_enabled_var = tk.BooleanVar(dialog, value=bool(ai_cfg.get("enabled", False)))
        vid_enabled_var = tk.BooleanVar(dialog, value=bool(vid_cfg.get("enabled", False)))
        variables = {
            "Assistant name": tk.StringVar(dialog, value=config.get("assistant_name", "")),
            "Your name": tk.StringVar(dialog, value=config.get("user_name", "")),
            "Language": tk.StringVar(dialog, value=config.get("language", "en")),
            "City": tk.StringVar(dialog, value=config.get("city", "")),
            "Speech rate": tk.StringVar(dialog, value=str(config.get("voice_rate", 170))),
            "Proxy / Base URL": tk.StringVar(dialog, value=ai_cfg.get("base_url", "")),
            "AI Model": tk.StringVar(dialog, value=ai_cfg.get("model", "")),
            "API key": tk.StringVar(dialog, value=ai_cfg.get("api_key", "")),
            "Voice ID threshold": tk.StringVar(dialog, value=str(vid_cfg.get("threshold", 0.3))),
        }
        row = 0
        for label, variable in variables.items():
            tk.Label(fields, text=label, bg=BACKGROUND, fg=TEXT, font=("Segoe UI", 10)).grid(
                row=row, column=0, sticky=tk.W, padx=(0, self.px(12)), pady=self.px(5)
            )
            if label == "Language":
                widget = tk.OptionMenu(fields, variable, *jarvis.STRINGS.keys())
                widget.configure(bg=PANEL, fg=TEXT, activebackground="#1b2942", activeforeground=TEXT,
                                 relief=tk.FLAT, highlightthickness=0)
            elif label == "Speech rate":
                widget = tk.Spinbox(fields, textvariable=variable, from_=80, to=300, width=8)
            elif label == "API key":
                widget = tk.Entry(fields, textvariable=variable, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                  relief=tk.FLAT, width=28, show="*")
            else:
                widget = tk.Entry(fields, textvariable=variable, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                  relief=tk.FLAT, width=28)
            widget.grid(row=row, column=1, sticky=tk.EW, pady=self.px(5))
            row += 1
        tk.Checkbutton(
            fields, text="Enable AI / proxy server", variable=ai_enabled_var,
            bg=BACKGROUND, fg=TEXT, selectcolor=PANEL, activebackground=BACKGROUND,
            activeforeground=TEXT, font=("Segoe UI", 10),
        ).grid(row=row, column=1, sticky=tk.W, pady=self.px(4))
        row += 1
        tk.Checkbutton(
            fields, text="Owner voice lock (only me)", variable=vid_enabled_var,
            bg=BACKGROUND, fg=TEXT, selectcolor=PANEL, activebackground=BACKGROUND,
            activeforeground=TEXT, font=("Segoe UI", 10),
        ).grid(row=row, column=1, sticky=tk.W, pady=self.px(4))
        fields.columnconfigure(1, weight=1)
        tk.Label(
            dialog, text="Voice lock needs: pip install \".[voiceid]\" and jarvis --enroll",
            bg=BACKGROUND, fg=MUTED, font=("Segoe UI", 9),
        ).pack(padx=self.px(20), pady=(0, self.px(8)), anchor=tk.W)

        buttons = tk.Frame(dialog, bg=BACKGROUND)
        buttons.pack(fill=tk.X, padx=self.px(20), pady=(0, self.px(16)))

        def save():
            try:
                save_settings(
                    config,
                    variables["Assistant name"].get(),
                    variables["Your name"].get(),
                    variables["Language"].get(),
                    variables["City"].get(),
                    variables["Speech rate"].get(),
                    ai_enabled=ai_enabled_var.get(),
                    ai_base_url=variables["Proxy / Base URL"].get(),
                    ai_model=variables["AI Model"].get(),
                    ai_api_key=variables["API key"].get(),
                    voice_id_enabled=vid_enabled_var.get(),
                    voice_id_threshold=variables["Voice ID threshold"].get(),
                )
            except ValueError as exc:
                messagebox.showerror("Invalid settings", str(exc), parent=dialog)
                return
            except OSError as exc:
                messagebox.showerror("Could not save settings", str(exc), parent=dialog)
                return
            dialog.destroy()
            self.add_message("system", "Settings saved. Restart Jarvis to apply them.")

        tk.Button(buttons, text="Cancel", command=dialog.destroy, relief=tk.FLAT, cursor="hand2").pack(
            side=tk.RIGHT, padx=(self.px(8), 0), ipadx=self.px(8), ipady=self.px(3)
        )
        tk.Button(
            buttons, text="Save", command=save, bg="#1f8ef1", fg="white",
            activebackground="#3aa0ff", relief=tk.FLAT, cursor="hand2",
        ).pack(side=tk.RIGHT, ipadx=self.px(10), ipady=self.px(3))

    # ---- Drawing ----

    def add_message(self, kind, text):
        self.log.configure(state=tk.NORMAL)
        prefix = {"user": "You: ", "assistant": ""}.get(kind, "")
        self.log.insert(tk.END, prefix + text + "\n", kind)
        self.log.configure(state=tk.DISABLED)
        self.log.see(tk.END)

    def update(self):
        while not self.events.empty():
            kind, text = self.events.get()
            if kind == "state":
                self.state = text
                if self.state == "speaking":
                    self.stop_button.pack(side=tk.LEFT, padx=(self.px(8), 0), ipady=self.px(4))
                else:
                    self.stop_button.pack_forget()
            elif kind == "ready":
                self.root.title(text)
            elif kind == "no_mic":
                self.microphone_available = False
                self.mic_button.pack_forget()
                self.add_message("system", text)
            elif kind == "startup_failed":
                self.state = "idle"
                self.microphone_available = False
                self.entry.configure(state=tk.DISABLED)
                self.send_button.configure(state=tk.DISABLED)
                self.mic_button.configure(state=tk.DISABLED)
                self.add_message("system", text)
            elif kind == "quit":
                self.root.after(800, self.root.destroy)
                return
            else:
                self.add_message(kind, text)
        self.status.configure(text=STATE_LABELS.get(self.state, ""))
        self.draw_orb()
        self.tick += 1
        delay = 120 if self.state == "idle" else 40
        self.root.after(delay, self.update)

    def draw_orb(self):
        color = STATE_COLORS.get(self.state, STATE_COLORS["idle"])
        speed = {"idle": 0.05, "listening": 0.18, "thinking": 0.12, "speaking": 0.25}.get(self.state, 0.05)
        pulse = math.sin(self.tick * speed)
        self.canvas.delete("all")
        center = self.px(110)
        for ring in range(4, 0, -1):
            radius = self.px(48 + ring * 12 + pulse * ring * 3)
            self.canvas.create_oval(center - radius, center - radius, center + radius, center + radius,
                                    outline=color, width=1 if ring > 1 else 2)
        core = self.px(44 + pulse * 4)
        self.canvas.create_oval(center - core, center - core, center + core, center + core, fill=color, outline="")


def run_gui(lang=None, text_mode=False, offline=False, ai=None, wake_word=False) -> int:
    JarvisWindow(lang=lang, text_mode=text_mode, offline=offline, ai=ai, wake_word=wake_word).root.mainloop()
    return 0
