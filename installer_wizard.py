"""Professional Windows Setup Installer Wizard for TouchCast."""

from __future__ import annotations

import ctypes
import os
import shutil
import string
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Callable, List, Optional

BG_ROOT = "#0B1120"
BG_CARD = "#111827"
BG_ELEVATED = "#1E293B"
BORDER_CARD = "#283548"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"
ACCENT_BLUE = "#0284C7"
ACCENT_CYAN = "#38BDF8"
ACCENT_GREEN = "#34D399"

APP_NAME = "TouchCast"
APP_VERSION = "1.0.0"
APP_PUBLISHER = "TouchCast Contributors"
UNINSTALL_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TouchCast"
PAYLOAD_FILES = (
    "TouchCast.exe",
    "Uninstall.exe",
    "LICENSE.txt",
    "EULA.txt",
    "THIRD_PARTY_NOTICES.txt",
    "README.md",
    "app_icon.ico",
)


def _apply_dark_titlebar(window: tk.Misc) -> None:
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


class ModernButton(tk.Button):
    def __init__(self, parent: tk.Widget, text: str, command: Callable[[], None], tone: str = "neutral") -> None:
        bg, hover_bg = (ACCENT_BLUE, "#0369A1") if tone == "primary" else (BG_ELEVATED, "#334155")
        super().__init__(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=TEXT_PRIMARY,
            activebackground=hover_bg,
            activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT,
            bd=0,
            padx=12,
            pady=6,
            font=("Segoe UI Semibold", 9),
            cursor="hand2",
        )
        self._base_bg = bg
        self._hover_bg = hover_bg
        self.bind("<Enter>", lambda _e: self.configure(bg=self._hover_bg))
        self.bind("<Leave>", lambda _e: self.configure(bg=self._base_bg))


def resource_root() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    payload = base / "payload"
    return payload if payload.exists() else base


@dataclass(frozen=True)
class DriveTarget:
    label: str
    path: Path
    free_gb: float


def detect_install_targets() -> List[DriveTarget]:
    targets: List[DriveTarget] = []
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    c_user = local_app / "Programs" / APP_NAME
    try:
        c_free = shutil.disk_usage("C:\\").free / (1024 ** 3)
    except Exception:
        c_free = 0.0
    targets.append(DriveTarget("C: Recommended", c_user, c_free))

    prog_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / APP_NAME
    targets.append(DriveTarget("C: Program Files", prog_files, c_free))

    for letter in string.ascii_uppercase:
        if letter == "C":
            continue
        root = Path(f"{letter}:\\")
        if root.exists():
            try:
                usage = shutil.disk_usage(str(root))
                if usage.total > 0:
                    targets.append(DriveTarget(f"{letter}: Drive", root / APP_NAME, usage.free / (1024 ** 3)))
            except Exception:
                pass
    return targets


def is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


def create_windows_shortcut(
    lnk_path: Path, target_exe: Path, work_dir: Path, icon_path: Optional[Path] = None
) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda p: str(p).replace("'", "''")
    icon_loc = f"{esc(icon_path)},0" if icon_path and icon_path.exists() else f"{esc(target_exe)},0"
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{esc(lnk_path)}'); "
        f"$s.TargetPath = '{esc(target_exe)}'; "
        f"$s.WorkingDirectory = '{esc(work_dir)}'; "
        f"$s.IconLocation = '{icon_loc}'; "
        "$s.Description = 'TouchCast - Phone Display Mirror & Touch Remote'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def register_windows_uninstaller(install_dir: Path, reg_key_path: str = UNINSTALL_REG_KEY) -> None:
    if os.name != "nt":
        return
    import winreg

    exe_path = install_dir / "TouchCast.exe"
    uninstall_exe = install_dir / "Uninstall.exe"
    icon_path = install_dir / "app_icon.ico"
    size_kb = max(1, sum(p.stat().st_size for p in install_dir.glob("*") if p.is_file()) // 1024)

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_key_path) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, APP_PUBLISHER)
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(
            key,
            "DisplayIcon",
            0,
            winreg.REG_SZ,
            str(icon_path if icon_path.exists() else exe_path),
        )
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{uninstall_exe}"')
        winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ, f'"{uninstall_exe}"')
        winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, int(size_kb))
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def perform_install(
    install_dir: Path,
    payload_dir: Path,
    create_desktop_shortcut: bool = True,
    create_start_shortcut: bool = True,
    register_uninstall: bool = True,
    desktop_dir: Optional[Path] = None,
    start_menu_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Path:
    def report(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    report(10, "Checking destination folder permissions...")
    if not is_dir_writable(install_dir):
        raise PermissionError(
            f"Cannot write to '{install_dir}'. Choose C: Recommended, D: Drive, or run as Administrator."
        )

    total = len(PAYLOAD_FILES)
    for idx, fname in enumerate(PAYLOAD_FILES, start=1):
        src = payload_dir / fname
        if not src.exists():
            alt = Path(__file__).resolve().parent / "dist" / fname
            if alt.exists():
                src = alt
            else:
                alt_root = Path(__file__).resolve().parent / fname
                if alt_root.exists():
                    src = alt_root
        if not src.exists():
            raise FileNotFoundError(f"Missing installer payload file: {fname}")

        pct = 20 + int((idx / float(total)) * 60)
        report(pct, f"Installing {fname}...")
        shutil.copy2(src, install_dir / fname)

    exe_path = install_dir / "TouchCast.exe"
    icon_path = install_dir / "app_icon.ico"

    if create_desktop_shortcut:
        report(86, "Creating Desktop shortcut...")
        desk = desktop_dir or (Path.home() / "Desktop")
        create_windows_shortcut(desk / f"{APP_NAME}.lnk", exe_path, install_dir, icon_path)

    if create_start_shortcut:
        report(92, "Creating Start Menu shortcut...")
        sm = start_menu_dir or (
            Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
        )
        create_windows_shortcut(sm / f"{APP_NAME}.lnk", exe_path, install_dir, icon_path)

    if register_uninstall:
        report(96, "Registering Windows Uninstaller...")
        register_windows_uninstaller(install_dir)

    report(100, "Installation complete.")
    return exe_path


class InstallerWizardApp:
    def __init__(self, payload_dir: Optional[Path] = None) -> None:
        self.payload_dir = payload_dir or resource_root()
        self.targets = detect_install_targets()
        self.installed_exe: Optional[Path] = None

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} Setup  v{APP_VERSION}")
        self.root.configure(bg=BG_ROOT)
        self.root.geometry("600x470")
        self.root.resizable(False, False)
        _apply_dark_titlebar(self.root)

        ico = self.payload_dir / "app_icon.ico"
        if ico.exists():
            try:
                self.root.iconbitmap(str(ico))
            except Exception:
                pass

        self.path_var = tk.StringVar(value=str(self.targets[0].path))
        self.desktop_var = tk.BooleanVar(value=True)
        self.startmenu_var = tk.BooleanVar(value=True)
        self.launch_var = tk.BooleanVar(value=True)
        self.accept_eula_var = tk.BooleanVar(value=True)

        self._container = tk.Frame(self.root, bg=BG_ROOT, padx=22, pady=18)
        self._container.pack(fill=tk.BOTH, expand=True)
        self._show_setup_page()

    def _clear(self) -> None:
        for child in self._container.winfo_children():
            child.destroy()

    def _show_setup_page(self) -> None:
        self._clear()
        tk.Label(
            self._container,
            text=f"{APP_NAME} Setup  v{APP_VERSION}",
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            font=("Segoe UI Semibold", 16),
        ).pack(anchor="w")
        tk.Label(
            self._container,
            text="Installs TouchCast, Desktop shortcut, Windows Uninstaller, and license files.",
            bg=BG_ROOT,
            fg=TEXT_SECONDARY,
            font=("Segoe UI", 10),
        ).pack(anchor="w", pady=(2, 14))

        card = tk.Frame(
            self._container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_CARD,
            padx=14,
            pady=12,
        )
        card.pack(fill=tk.X, pady=(0, 12))

        tk.Label(card, text="Install Location", bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(0, 6))
        row = tk.Frame(card, bg=BG_CARD)
        row.pack(fill=tk.X)
        entry = tk.Entry(
            row,
            textvariable=self.path_var,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief=tk.FLAT,
            font=("Segoe UI", 10),
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        ModernButton(row, "Browse...", self._browse_folder).pack(side=tk.RIGHT)

        picks = tk.Frame(card, bg=BG_CARD)
        picks.pack(fill=tk.X, pady=(8, 4))
        for tgt in self.targets[:4]:
            btn_txt = f"{tgt.label} ({tgt.free_gb:.0f} GB)"
            ModernButton(picks, btn_txt, lambda p=tgt.path: self.path_var.set(str(p))).pack(side=tk.LEFT, padx=(0, 6))

        tk.Label(
            card,
            text="Includes TouchCast.exe, Uninstall.exe, LICENSE.txt, EULA.txt, THIRD_PARTY_NOTICES.txt",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(4, 0))

        opts = tk.Frame(
            self._container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_CARD,
            padx=14,
            pady=10,
        )
        opts.pack(fill=tk.X, pady=(0, 12))
        for var, txt in (
            (self.desktop_var, "Create Desktop shortcut (TouchCast)"),
            (self.startmenu_var, "Create Start Menu shortcut"),
            (self.launch_var, "Launch TouchCast automatically after setup"),
        ):
            tk.Checkbutton(
                opts,
                text=txt,
                variable=var,
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                selectcolor=BG_ELEVATED,
                activebackground=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                font=("Segoe UI", 9),
            ).pack(anchor="w", pady=2)

        lic_row = tk.Frame(self._container, bg=BG_ROOT)
        lic_row.pack(fill=tk.X, pady=(0, 12))
        tk.Checkbutton(
            lic_row,
            text="I accept the MIT License & Local Privacy Notice (EULA.txt)",
            variable=self.accept_eula_var,
            bg=BG_ROOT,
            fg=TEXT_SECONDARY,
            selectcolor=BG_ELEVATED,
            activebackground=BG_ROOT,
            activeforeground=TEXT_PRIMARY,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)
        ModernButton(lic_row, "View License", self._show_eula_dialog).pack(side=tk.RIGHT)

        foot = tk.Frame(self._container, bg=BG_ROOT)
        foot.pack(side=tk.BOTTOM, fill=tk.X)
        ModernButton(foot, "Cancel", self.root.destroy).pack(side=tk.RIGHT)
        ModernButton(foot, "Install", self._start_install, tone="primary").pack(side=tk.RIGHT, padx=(0, 8))

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.path_var.get() or "C:\\")
        if chosen:
            p = Path(chosen)
            if p.name.lower() != APP_NAME.lower():
                p = p / APP_NAME
            self.path_var.set(str(p))

    def _show_eula_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} — License & EULA")
        win.configure(bg=BG_ROOT)
        win.geometry("580x420")
        _apply_dark_titlebar(win)

        txt = scrolledtext.ScrolledText(
            win,
            wrap=tk.WORD,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Consolas", 9),
            relief=tk.FLAT,
            padx=12,
            pady=12,
        )
        txt.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)
        parts = []
        for fname in ("EULA.txt", "LICENSE.txt", "THIRD_PARTY_NOTICES.txt"):
            p = self.payload_dir / fname
            if not p.exists():
                p = Path(__file__).resolve().parent / fname
            if p.exists():
                parts.append(p.read_text(encoding="utf-8").strip())
        txt.insert("1.0", ("\n\n" + ("=" * 60) + "\n\n").join(parts) or "MIT License")
        txt.configure(state=tk.DISABLED)

    def _start_install(self) -> None:
        if not self.accept_eula_var.get():
            messagebox.showwarning(APP_NAME, "Please accept the License & Privacy Notice to continue.", parent=self.root)
            return
        raw = self.path_var.get().strip()
        if not raw:
            messagebox.showwarning(APP_NAME, "Please choose an install folder.", parent=self.root)
            return
        dest = Path(raw)

        self._clear()
        tk.Label(self._container, text=f"Installing {APP_NAME}...", bg=BG_ROOT, fg=TEXT_PRIMARY, font=("Segoe UI Semibold", 15)).pack(anchor="w")
        status_lbl = tk.Label(self._container, text="Preparing files...", bg=BG_ROOT, fg=TEXT_SECONDARY, font=("Segoe UI", 10))
        status_lbl.pack(anchor="w", pady=(8, 12))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Blue.Horizontal.TProgressbar", troughcolor=BG_ELEVATED, background=ACCENT_BLUE, bordercolor=BORDER_CARD)
        pbar = ttk.Progressbar(self._container, style="Blue.Horizontal.TProgressbar", mode="determinate", maximum=100)
        pbar.pack(fill=tk.X, pady=(0, 14))

        def _update(pct: int, msg: str) -> None:
            self.root.after(0, lambda: (pbar.configure(value=pct), status_lbl.configure(text=msg)))

        def _worker() -> None:
            try:
                exe = perform_install(
                    install_dir=dest,
                    payload_dir=self.payload_dir,
                    create_desktop_shortcut=self.desktop_var.get(),
                    create_start_shortcut=self.startmenu_var.get(),
                    progress_cb=_update,
                )
                self.installed_exe = exe
                self.root.after(0, lambda: self._show_complete_page(dest))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._handle_install_error(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_install_error(self, exc: Exception) -> None:
        messagebox.showerror("Install Failed", str(exc), parent=self.root)
        self._show_setup_page()

    def _show_complete_page(self, dest: Path) -> None:
        self._clear()
        tk.Label(self._container, text="Installation Complete", bg=BG_ROOT, fg=ACCENT_GREEN, font=("Segoe UI Semibold", 16)).pack(anchor="w")
        card = tk.Frame(self._container, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_CARD, padx=14, pady=14)
        card.pack(fill=tk.X, pady=(14, 16))
        tk.Label(
            card,
            text=(
                f"Installed Folder:\n{dest}\n\n"
                "Desktop shortcut created: TouchCast\n"
                "Uninstaller included: Uninstall.exe (and in Windows Installed Apps)\n"
                "License files included: LICENSE.txt, EULA.txt, THIRD_PARTY_NOTICES.txt"
            ),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            justify=tk.LEFT,
            font=("Segoe UI", 10),
        ).pack(anchor="w")

        foot = tk.Frame(self._container, bg=BG_ROOT)
        foot.pack(side=tk.BOTTOM, fill=tk.X)
        ModernButton(foot, "Finish", self._finish, tone="primary").pack(side=tk.RIGHT)

    def _finish(self) -> None:
        if self.launch_var.get() and self.installed_exe and self.installed_exe.exists():
            subprocess.Popen([str(self.installed_exe)], cwd=str(self.installed_exe.parent))
        self.root.destroy()

    def run(self) -> int:
        self.root.mainloop()
        return 0


def main() -> int:
    app = InstallerWizardApp()
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
