# PokeForge — Setup Center (§ Phase 2 / PF-103 / §6 layers A-F)
#
# One screen that answers "can I build a ROM yet, and if not, why":
#   * the ENGINE: pinned revision, checkout presence, external drift
#   * the TOOLCHAIN: every component from the toolchain manifest with its
#     state — Installed / Missing / Unsupported / Update available — for
#     both the per-user managed install and the system fallback
#   * the EMULATOR: optional play integration
#   * what the ordinary path needs: no admin rights, verified downloads,
#     per-user install root; the system installer stays the explicit
#     advanced option with its exact commands shown first.

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict

from ...services import setup_manager
from ..theme import BG, DANGER, FG, MUTED, SUCCESS, SURFACE, SURFACE_2, WARNING
from ..widgets import PageHeader, empty_state, stat_pill

_STATE_COLORS = {"Installed": SUCCESS, "Missing": WARNING,
                 "Unsupported": DANGER, "Update available": "#3B82F6"}


class SetupCenterView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        PageHeader(
            self, "Setup",
            "One-click environment: a pinned engine, a verified per-user "
            "toolchain, an optional emulator. The ordinary path never needs "
            "admin rights and never touches system packages.",
            actions=[
                ttk.Button(self, text="Verify environment",
                           style="Primary.TButton", command=self.reload),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self.reload()

    def on_show(self):
        self.reload()

    def reload(self):
        for w in self.body.winfo_children():
            w.destroy()
        status = setup_manager.setup_status(self.app.db, self.app.project)
        if status.get("offline"):
            tk.Label(self.body,
                     text="OFFLINE MODE — downloads are disabled; cached "
                          "components only.",
                     bg=BG, fg=WARNING,
                     font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(0, 8))
        self._engine_card(status)
        self._toolchain_card(status)
        self._emulator_card(status)
        self._notes(status)

    # -- cards ----------------------------------------------------------------

    def _card(self, title: str, state: str, detail: str) -> tk.Frame:
        card = tk.Frame(self.body, bg=SURFACE_2, highlightthickness=1,
                        highlightbackground=BORDER_DEFAULT)
        card.pack(fill="x", pady=(0, 10))
        head = tk.Frame(card, bg=SURFACE_2)
        head.pack(fill="x", padx=14, pady=(10, 2))
        tk.Label(head, text=title, bg=SURFACE_2, fg=FG,
                 font=("DejaVu Sans", 11, "bold")).pack(side="left")
        color = _STATE_COLORS.get(state, FG)
        tk.Label(head, text=state, bg=SURFACE_2, fg=color,
                 font=("DejaVu Sans", 10, "bold")).pack(side="right")
        tk.Label(card, text=detail, bg=SURFACE_2, fg=MUTED,
                 wraplength=940, justify="left").pack(
            anchor="w", padx=14, pady=(0, 10))
        return card

    def _engine_card(self, status: Dict[str, Any]):
        engine = status["engine"]
        card = self._card("Engine (pokeemerald-expansion)",
                          engine["state"], engine["detail"])
        if engine.get("lock"):
            lock = engine["lock"]
            meta = ("pinned: %s\nprofile: %s\ngenerator: %s"
                    % (lock.get("commit_sha")
                       or "fingerprint " + str(lock.get("anchor_fingerprint"))[:16],
                       lock.get("profile_label"),
                       lock.get("generator_version")))
            tk.Label(card, text=meta, bg=SURFACE_2, fg=MUTED, justify="left"
                     ).pack(anchor="w", padx=14, pady=(0, 10))

    def _toolchain_card(self, status: Dict[str, Any]):
        toolchain = status["toolchain"]
        card = self._card("Build toolchain", toolchain["state"],
                          "Components from the versioned toolchain manifest. "
                          "Managed installs live per-user at %s — no admin "
                          "rights needed." % status.get("managed_root", ""))
        inner = tk.Frame(card, bg=SURFACE_2)
        inner.pack(fill="x", padx=14, pady=(0, 10))
        for component in toolchain["components"]:
            line = tk.Frame(inner, bg=SURFACE_2)
            line.pack(fill="x", pady=1)
            color = _STATE_COLORS.get(component["state"], FG)
            tk.Label(line, text="%-10s" % component["key"], bg=SURFACE_2,
                     fg=FG, width=12, anchor="w",
                     font=("DejaVu Sans", 9, "bold")).pack(side="left")
            tk.Label(line, text="%-16s %s" % (component["state"],
                                              component["detail"]),
                     bg=SURFACE_2, fg=color, anchor="w").pack(side="left")
            self._component_actions(line, component)

    def _component_actions(self, parent, component: Dict[str, Any]):
        if component["state"] == "Missing" and component["key"] == "devkitarm":
            ttk.Button(parent, text="Install (managed, verified)...",
                       command=lambda: self._install_dialog(component)
                       ).pack(side="right", padx=4)
        elif component["state"] == "Update available":
            ttk.Button(parent, text="Update...",
                       command=lambda: self._install_dialog(component)
                       ).pack(side="right", padx=4)

    def _install_dialog(self, component: Dict[str, Any]):
        key = component["key"]
        try:
            spec = setup_manager.component_spec(key)
        except setup_manager.SetupError as e:
            from tkinter import messagebox
            messagebox.showinfo("Install %s" % key, str(e))
            return
        from tkinter import messagebox
        answer = messagebox.askyesno(
            "Install %s" % spec.get("label", key),
            "Install %s %s?\n\nSource: %s\nURL: %s\nSHA-256: %s\n\n"
            "PokeForge downloads the official archive, verifies the digest "
            "BEFORE installing, and unpacks into the per-user directory\n"
            "%s\n(no admin rights, no system changes)."
            % (spec.get("label", key), spec.get("version"),
               spec.get("source"), spec.get("url"),
               spec.get("sha256") or "(not published — the installer will "
                                     "refuse and route you to the guided "
                                     "installer instead)",
               setup_manager.component_install_dir(key)))
        if not answer:
            return
        try:
            lock = setup_manager.install_component(
                key, progress_cb=lambda m: None, db=self.app.db)
            messagebox.showinfo("Installed",
                                "Installed %s %s at %s."
                                % (key, lock.get("version"),
                                   lock.get("install_dir")))
        except setup_manager.SetupError as e:
            messagebox.showerror("Install refused", str(e))
        self.reload()

    def _emulator_card(self, status: Dict[str, Any]):
        emulator = status["emulator"]
        self._card("Emulator (optional play integration)", emulator["state"],
                   "%s\nInstall one in Settings to launch built ROMs with "
                   "one click." % emulator["detail"])

    def _notes(self, status: Dict[str, Any]):
        notes = tk.Frame(self.body, bg=SURFACE_2, highlightthickness=1,
                         highlightbackground=BORDER_DEFAULT)
        notes.pack(fill="x", pady=(6, 0))
        tk.Label(notes, text="Trust boundary", bg=SURFACE_2, fg=FG,
                 font=("DejaVu Sans", 10, "bold")
                 ).pack(anchor="w", padx=14, pady=(10, 2))
        for note in status.get("notes", []):
            tk.Label(notes, text="• %s" % note, bg=SURFACE_2, fg=MUTED,
                     wraplength=940, justify="left").pack(
                anchor="w", padx=14)
        tk.Label(notes, bg=SURFACE_2, fg=MUTED, wraplength=940,
                 justify="left", text="• Nothing copyrighted is ever bundled: "
                 "no commercial ROMs, no Nintendo assets. Components whose "
                 "licence forbids redistribution are provisioned from the "
                 "official source with digest verification."
                 ).pack(anchor="w", padx=14, pady=(0, 10))


BORDER_DEFAULT = "#2a2d3a"
