from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import webview

from build_session import Copy, Settings, activate, revision, selection_for, startup
from hotkey import window_pid
from progression import Tracker, choose_stage
import questionnaire as q


class BuildControls:
    def __init__(self, overlay):
        self.app = overlay
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.logs = ThreadPoolExecutor(max_workers=1)
        self.job = self.pool.submit(startup, overlay.build)
        self.loading = True
        self.done = self.loaded
        self.local = self.profile = self.selection = self.form = None
        self.settings = Settings()
        self.problem = self.notice = ""
        self.picking = False
        self.pending = 0
        self.waiting_edit = None
        self.reset_session()

    def close(self):
        self.logs.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def loaded(self, data):
        self.loading = False
        self.local, self.settings, self.profile, self.problem = data
        if self.local is None:
            self.notice = self.problem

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
        self.notice = "Using " + settings.character

    def start(self, work, done):
        if not self.job:
            self.notice = ""
            self.job = self.pool.submit(work)
            self.done = done

    def tick(self, now):
        self.poll_log(now)
        if self.waiting_edit and (self.app.live.ready or self.app.live.error):
            request, self.waiting_edit = self.waiting_edit, None
            self.edit(*request)
        if self.job and self.job.done():
            job, self.job = self.job, None
            try:
                self.done(job.result())
            except (OSError, ET.ParseError, ValueError, subprocess.SubprocessError, ImportError) as exc:
                message = str(exc) if type(exc) is ValueError else "Cannot read or write this build. Retry."
                self.loading = False
                self.notice = message
                if self.form:
                    self.app.send("fields", q.form_data(self.form))

    def snapshot(self):
        state = self.state
        if self.app.live and not self.tracker:
            state = dict(level=self.app.live.state.level)
        return state

    def freeze(self, item):
        build = self.app.build
        stamp = revision(build) if not self.app.live or self.app.live.ready else None
        return Copy(item, self.profile, self.snapshot(), self.override, self.settings.missing_spirit, stamp)

    def status(self):
        profile = self.profile or {}
        stage, source = choose_stage(self.override, self.snapshot(), profile.get("fallback_stage"),
                                     (self.selection or {}).get("level"))
        live = self.app.live
        return dict(busy=bool(self.job or self.waiting_edit), notice=self.notice, pending=self.pending, problem=self.problem,
                    stage=stage, source=source, override=self.override, settings=vars(self.settings),
                    tracking=bool(self.tracker or self.reading), area=self.state.get("area"),
                    level=self.state.get("level"), unavailable=self.state.get("unavailable"),
                    skill=profile.get("skill"), focus=profile.get("focus"), local=bool(self.local),
                    title=live.labels() if live else [self.app.build.stem, "Saved build"],
                    live=bool(live), ready=not live or live.ready, error=live and live.error,
                    status=self.app.status)

    def edit(self, path=None, skill=None, fresh=False):
        def prepare():
            from build_profile import load_profile
            profile = None if fresh or skill else self.profile
            if path:
                profile = load_profile(path)
            name = skill or (profile or {}).get("skill")
            selection = selection_for(self.app.build, self.app.workers.compare, name)
            return q.setup(selection, profile, imported=bool(path))

        def show(draft):
            if skill and self.form:
                previous = self.form.values
                for key in ("focus", "defences", "locked_slots", "spirit", "extra", "crafting", "craft",
                            "fallback_stage", "speed_pct", "elemental", "elemental_pct", "chaos", "chaos_pct",
                            *("hit_" + damage for damage in q.HITS)):
                    draft.values[key] = previous[key]
                options, _ = draft.protection_choices()
                draft.values["protected_skills"] = [s for s in previous["protected_skills"] if s in options]
                draft.imported = True
            self.form = draft
            self.selected(draft.selection)
            self.app.send("setup", q.form_data(draft))

        if self.app.live and not self.app.live.ready:
            if self.app.live.error:
                self.notice = "Refresh your gear before changing skills."
                if self.form:
                    self.app.send("fields", q.form_data(self.form))
            else:
                self.waiting_edit = (path, skill, fresh)
            return
        self.start(prepare, show)

    def back(self, notice=""):
        self.form = None
        self.pending = 0
        self.notice = notice
        self.app.send("home", None)

    def save(self):
        def saved(data):
            self.profile, self.selection = data
            self.problem = ""
            self.back("Build saved. Copy an item to check it.")

        profile = self.form.profile()
        if profile["metric"] not in q.available_metrics(self.form.action_stats):
            raise ValueError("Choose an available damage option in Advanced.")
        self.start(lambda: activate(self.app.build, profile, self.app.workers.compare), saved)

    def pick(self, *, export=False, log=False):
        self.picking = True
        try:
            paths = self.app.window.create_file_dialog(
                webview.FileDialog.SAVE if export else webview.FileDialog.OPEN,
                file_types=("Client log (*.txt)" if log else "Build profile (*.json)",),
                save_filename="build_profile.json" if export else "")
            return Path(paths[0]) if paths else None
        finally:
            self.picking = False

    def configure(self, data):
        path = data["path"]
        character = data["character"].strip() if path else ""
        if path and not character:
            raise ValueError("Enter the exact character name for Client.txt.")
        settings = Settings(data["wiki"], path, character, data["missing_spirit"])

        def commit():
            selection = selection_for(self.app.build, self.app.workers.compare) if data["bind"] and path else None
            settings.save(self.local)
            return selection

        def applied(selection):
            if (self.settings.path, self.settings.character) != (settings.path, settings.character):
                self.reset_session()
            self.settings = settings
            self.override = data["override"]
            self.back("Settings saved")
            if selection:
                self.bind_character(selection)

        self.start(commit, applied)

    def action(self, command, data):
        if self.job or self.waiting_edit:
            return
        self.notice = ""
        if command in ("edit", "fresh"):
            self.edit(fresh=command == "fresh")
        elif command == "import":
            path = self.pick()
            if path:
                self.edit(path)
        elif command == "export" and self.profile:
            from build_profile import save_profile
            path = self.pick(export=True)
            if path:
                self.start(lambda: save_profile(path, self.profile), lambda _: self.back("Profile exported"))
        elif command == "log":
            path = self.pick(log=True)
            if path:
                self.app.send("log", str(path))
        elif command == "settings":
            self.configure(data)
        elif command == "reset":
            self.reset_session()
            self.back("Tracking stopped")
        elif self.form:
            if command == "cancel":
                self.back()
                return
            if command == "skill":
                self.edit(skill=data)
                return
            if command == "save":
                self.save()
                return
            if command == "review":
                self.app.send("review", list(q.review_sections(self.form)))
                return
            if command == "change":
                self.form.change(*data)
            elif command == "toggle":
                self.form.toggle(*data)
                if data[0] == "craft":
                    self.form.change("crafting", bool(self.form.values["craft"]))
            elif command == "move":
                self.form.move(*data)
            self.app.send("fields", q.form_data(self.form))
