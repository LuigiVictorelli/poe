from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import subprocess
import tkinter as tk
from tkinter import filedialog
import xml.etree.ElementTree as ET

from build_session import Copy, Settings, activate, revision, selection_for, startup
from hotkey import window_pid
from progression import STAGES, Tracker, choose_stage

BG, BUTTON, GOLD, TEXT = "#1c1713", "#362718", "#f1d396", "#e6ded0"


class BuildControls:
    def __init__(self, overlay):
        self.app = overlay
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.logs = ThreadPoolExecutor(max_workers=1)
        self.job = self.pool.submit(startup, overlay.build)
        self.loading = True
        self.done = self.loaded
        self.local = self.profile = self.selection = self.form = self.page = None
        self.settings = Settings()
        self.problem = self.notice = ""
        self.dismissed = self.picking = False
        self.pending = 0
        self.bar = tk.Frame(overlay.root, bg=BG)
        self.last_bar = None
        self.reset_session()

    def close(self):
        self.logs.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def loaded(self, data):
        self.loading = False
        self.local, self.settings, self.profile, self.problem = data
        if self.local is None:
            self.notice = self.problem
        if self.profile and self.app.build.is_file():
            self.start(lambda: selection_for(self.app.build, self.app.workers.run), self.selected)

    def selected(self, selection):
        self.selection = selection

    def reset_session(self):
        self.state = {}
        self.override = self.tracker = self.reading = self.pid = None
        self.next_read = 0

    def game_pid(self):
        windows = self.app.hook.windows
        target = getattr(windows, "target", None)
        return window_pid(target) if isinstance(target, int) else windows.game()

    def poll_log(self, now):
        if self.app.panel.bounds:
            pid = self.game_pid()
            if self.pid and self.pid != pid:
                self.reset_session()
            self.pid = pid
        if self.reading and self.reading.done():
            try:
                self.tracker, self.state = self.reading.result()
            except (OSError, ValueError, RuntimeError):
                self.state = {"unavailable": True}
            self.reading = None
            if self.state.get("reset"):
                self.reset_session()
                self.notice = "Confirm this character again in Local settings."
            self.next_read = now + (10 if self.state.get("unavailable") else 1)
        if self.tracker and not self.reading and now >= self.next_read:
            self.reading = self.logs.submit(self.read, self.tracker)

    @staticmethod
    def read(tracker):
        return tracker, tracker.poll()

    def bind_character(self, selection):
        self.selected(selection)
        classes = tuple(filter(None, (selection["class"], selection["ascendancy"])))
        self.reset_session()
        self.pid = self.game_pid()
        if not self.pid:
            self.notice = "Focus PoE2 and confirm the character again."
            return
        settings, pid = self.settings, self.pid
        self.reading = self.logs.submit(lambda: self.read(Tracker(
            Path(settings.path), settings.character, classes, pid)))
        self.back("Using " + settings.character)

    def start(self, work, done):
        if not self.job:
            self.notice = ""
            self.job = self.pool.submit(work)
            self.done = done

    def tick(self, now):
        self.poll_log(now)
        if self.job and self.job.done():
            job, self.job = self.job, None
            try:
                self.done(job.result())
            except (OSError, ET.ParseError, ValueError, subprocess.SubprocessError, ImportError) as exc:
                message = str(exc) if type(exc) is ValueError else "Cannot read or write this build. Retry."
                if self.form:
                    self.form.error(message)
                else:
                    self.loading = False
                    self.notice = message
        if self.app.scale:
            self.show_bar()

    def freeze(self, item):
        build = self.app.build
        stamp = revision(build) if not self.app.live or self.app.live.ready else None
        return Copy(item, self.profile, self.state, self.override, self.settings.missing_spirit, stamp)

    def stage(self):
        stage, source = choose_stage(self.override, self.state, (self.profile or {}).get("fallback_stage"),
                                     (self.selection or {}).get("level"))
        return f"{stage.title()} · {source.replace('_', ' ')}" if stage else "Choose stage"

    def button(self, parent, text, command, size=16):
        return tk.Button(parent, text=text, command=command, font=self.app.face(size), relief="flat",
                         bg=BUTTON, fg=GOLD, activebackground="#584128", activeforeground="white",
                         cursor="hand2", bd=0, highlightthickness=0, padx=self.app.px(6))

    def show_bar(self):
        px = self.app.px
        stage = self.stage()
        key = (self.app.scale, self.notice, self.problem, bool(self.profile), self.dismissed,
               bool(self.job), self.form, self.page, self.pending, stage, self.state.get("unavailable"))
        if self.last_bar == key:
            return
        self.last_bar = key
        for child in self.bar.winfo_children():
            child.destroy()
        self.bar.place(x=px(31), y=px(147 if self.app.live else 126), width=px(474), height=px(30))

        self.bar.lift()

        def add(text, command, size=16):
            self.button(self.bar, text, command, size).pack(side="left", fill="both", expand=True, padx=px(2))

        if self.job:
            add("Reading build…" if not self.form else "Saving build…", lambda: None)
        elif self.notice:
            add(self.notice + "    ×", self.clear_notice, 15)
        elif self.form or self.page:
            status = f"{self.pending} new comparison" + ("s" if self.pending != 1 else "")
            status = status if self.pending else self.app.build.name
            tk.Label(self.bar, text=status, bg=BG, fg=GOLD, font=self.app.face(16)).pack(fill="both", expand=True)
        elif self.profile or self.dismissed or not self.local:
            add("Build", self.menu)
            add("Log unavailable" if self.state.get("unavailable") else stage, self.stages)
            add(self.profile["focus"].title() if self.profile else "Saved build only", self.menu)
        else:
            add(self.problem or "Set up build", self.edit)
            add("Import JSON", self.import_json)
            add("Use saved build only", self.saved_only, 15)

    def clear_notice(self):
        self.notice = ""

    def saved_only(self):
        self.dismissed = True
        self.back()

    def back(self, notice=""):
        if self.page:
            self.page.destroy()
        self.form = self.page = None
        self.pending = 0
        self.notice = notice
        if self.app.scale:
            self.app.render()

    def layout(self):
        if self.page:
            px = self.app.px
            top = 181 if self.app.live else 159
            self.page.place(x=px(31), y=px(top), width=px(474), height=px(645 - top))
            self.page.lift()
            if self.form:
                self.form.resize(self.app.px(100) / 100)

    def open_page(self, title):
        self.back()
        self.page = tk.Frame(self.app.root, bg=BG, padx=self.app.px(16))
        self.layout()
        tk.Label(self.page, text=title, font=self.app.face(23), bg=BG, fg=GOLD).pack(pady=self.app.px(8))
        self.button(self.page, "Back", self.back).pack(side="bottom", fill="x", pady=self.app.px(5))

    def note(self, text):
        tk.Label(self.page, text=text, bg=BG, fg=TEXT, font=self.app.face(16), wraplength=self.app.px(432),
                 justify="left", anchor="w").pack(fill="x", pady=self.app.px(4))

    def option(self, text, command):
        self.button(self.page, text, command, 18).pack(fill="x", pady=self.app.px(4))

    def menu(self):
        self.open_page("Build")
        if self.profile:
            self.note(f"{self.profile['skill']} · Set {self.profile['weapon_set']} · {self.stage()}")
        if self.local:
            self.option("Edit" if self.profile else self.problem or "Set up build", self.edit)
            self.option("Import JSON", self.import_json)
            if self.profile:
                self.option("Export JSON", self.export_json)
            self.option("Local settings", self.local_settings)
        else:
            self.note(self.problem)
        self.option("Stage", self.stages)

    def edit(self, path=None):
        def prepare():
            from build_profile import load_profile
            profile = load_profile(path) if path else self.profile
            return profile, selection_for(self.app.build, self.app.workers.run)

        def show(result):
            from questionnaire import Questionnaire
            self.back()
            profile, self.selection = result
            self.page = self.form = Questionnaire(
                self.app.root, selection=self.selection, profile=profile, on_save=self.save, on_cancel=self.back,
                focus_entry=self.app.panel.type_question, scale=self.app.px(100) / 100, review=bool(path))
            self.layout()

        self.start(prepare, show)

    def save(self, draft):
        def saved(data):
            self.profile, self.selection = data
            self.problem = ""
            self.back("Saved for next copy")

        self.start(lambda: activate(self.app.build, draft, self.app.workers.run), saved)

    def pick(self, dialog, **options):
        self.picking = True
        try:
            return dialog(parent=self.app.root, **options)
        finally:
            self.picking = False

    def import_json(self):
        path = self.pick(filedialog.askopenfilename, filetypes=[("Build profile", "*.json")])
        if path:
            self.edit(Path(path))

    def export_json(self):
        from build_profile import save_profile
        path = self.pick(filedialog.asksaveasfilename, initialfile="build_profile.json",
                         defaultextension=".json", confirmoverwrite=True)
        if path:
            self.start(lambda: save_profile(Path(path), self.profile), lambda _: self.back("Profile exported"))

    def stages(self):
        self.open_page("Override for this session")
        state = self.state
        age = state.get("age")
        details = f"Last known level {state.get('level') or '?'} · {state.get('area') or 'No combat area'}"
        self.note(details + (f" · {int(age)}s ago" if age is not None else ""))
        self.note(self.stage())
        for stage in (None, *STAGES):
            self.option(stage.title() if stage else "Auto", lambda value=stage: self.set_stage(value))
        if self.local:
            tick = "✓ " if self.settings.missing_spirit else ""
            self.option(tick + "Missing Spirit reward in save", self.toggle_spirit)

    def toggle_spirit(self):
        settings = replace(self.settings, missing_spirit=not self.settings.missing_spirit)
        self.start(lambda: settings.save(self.local), lambda _: self.apply_settings(settings))

    def set_stage(self, value):
        self.override = value
        self.back()

    def apply_settings(self, settings):
        if (self.settings.path, self.settings.character) != (settings.path, settings.character):
            self.reset_session()
        self.settings = settings
        self.back("Local settings saved")

    def local_settings(self):
        self.open_page("Local settings")
        wiki = tk.BooleanVar(self.page, self.settings.wiki)
        log = tk.BooleanVar(self.page, bool(self.settings.path))
        path = tk.StringVar(self.page, self.settings.path)
        name = tk.StringVar(self.page, self.settings.character or (self.app.live.name if self.app.live else ""))

        def check(label, var):
            tk.Checkbutton(self.page, text=label, variable=var, font=self.app.face(18), bg=BG, fg=GOLD,
                           activebackground=BG, activeforeground=TEXT, selectcolor=BUTTON).pack(anchor="w")

        def browse():
            selected = self.pick(filedialog.askopenfilename, filetypes=[("PoE2 log", "Client.txt")])
            if selected:
                path.set(selected)
                log.set(True)

        def save(bind=False):
            if log.get() and (not path.get() or not name.get().strip()):
                self.notice = "Select Client.txt and enter the exact character name."
                return
            settings = Settings(wiki.get(), path.get() if log.get() else "",
                                name.get().strip() if log.get() else "", self.settings.missing_spirit)

            def commit():
                selection = selection_for(self.app.build, self.app.workers.run) if bind and settings.path else None
                settings.save(self.local)
                return selection

            def applied(selection):
                self.apply_settings(settings)
                if selection:
                    self.bind_character(selection)

            self.start(commit, applied)

        check("Load wiki art", wiki)
        self.note("poe2wiki receives the English item or gem title and your network request. Art by GGG.")
        check("Use Client.txt", log)
        self.note("Read level, area and session events locally. Ignore chat. Confirm again after switching characters.")
        self.option("Choose Client.txt", browse)
        tk.Label(self.page, textvariable=path, font=self.app.face(14), bg=BG, fg=TEXT).pack()
        self.note("Exact character name")
        entry = tk.Entry(self.page, textvariable=name, bg="#090705", fg=TEXT, insertbackground=GOLD,
                         font=self.app.face(18), relief="flat")
        entry.bind("<Button-1>", lambda _: self.app.panel.type_question(entry))
        entry.pack(fill="x")
        if self.tracker or self.reading:
            self.option("Switch character", self.switch_character)
        else:
            self.option("Use this character", lambda: save(True))
        self.option("Save settings", save)

    def switch_character(self):
        self.reset_session()
        self.local_settings()
