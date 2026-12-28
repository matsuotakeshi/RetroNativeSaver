"""Modal NeoCD title list; edits are returned to the parent settings draft."""

from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from neocd_start import validate_games, rom_folder, rom_key
from ui_text import tr as _tr


class GameStartEditor(tk.Toplevel):
    def __init__(self, parent, entries, system, app_dir, accept):
        items = validate_games(entries)
        super().__init__(parent)
        self.items = items
        self.folder = rom_folder(system, app_dir)
        self.app_dir = Path(app_dir)
        self.accept = accept
        self.title(_tr("Neo Geo CD — ゲーム別Start入力"))
        self.geometry("880x500")
        self.minsize(720, 420)
        self.transient(parent.winfo_toplevel())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text=_tr(
                "登録したゲームだけにStartを1回追加します。秒数はエミュレーション開始から数えます。\nCD起動用の2回のStartが有効なら、その完了・解放を待ちます。\nお気に入りに個別の自動入力があるゲームは、お気に入り側の設定を優先します。"
            ),
            wraplength=800,
        ).pack(anchor="w")
        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=12)
        ttk.Label(controls, text=_tr("開始からの秒数")).pack(side="left")
        self.delay = tk.StringVar(self, value="15")
        ttk.Entry(controls, textvariable=self.delay, width=10).pack(side="left", padx=8)
        for label, command in [
            ("ROMを追加…", self.add),
            ("選択したゲームの秒数を変更", self.change_delay),
            ("削除", self.remove),
        ]:
            ttk.Button(controls, text=_tr(label), command=command).pack(side="left", padx=(0, 8))
        area = ttk.Frame(frame)
        area.pack(fill="both", expand=True)
        self.table = ttk.Treeview(
            area, columns=("title", "delay", "rom"), show="headings", selectmode="extended"
        )
        for key, label, width in [
            ("title", "タイトル", 220),
            ("delay", "開始からの秒数", 130),
            ("rom", "ROMファイル", 450),
        ]:
            self.table.heading(key, text=_tr(label))
            self.table.column(key, width=width, minwidth=70, stretch=(key != "delay"))
        y = ttk.Scrollbar(area, orient="vertical", command=self.table.yview)
        x = ttk.Scrollbar(area, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        self.table.bind("<<TreeviewSelect>>", self.load_selected)
        ttk.Label(
            frame,
            text=_tr(
                "ここでのOKは設定画面へ反映するだけです。親画面の「適用／OK」で保存し、次回起動から反映します。"
            ),
            wraplength=800,
        ).pack(anchor="w", pady=10)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text=_tr("キャンセル"), command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="OK", command=self.confirm).pack(side="right", padx=8)
        self.refresh()
        self.grab_set()

    def refresh(self, selected=()):
        self.table.delete(*self.table.get_children())
        for i, entry in enumerate(self.items):
            self.table.insert(
                "",
                "end",
                iid=str(i),
                values=(Path(entry["rom"]).stem, f"{entry['delay_seconds']:g}", entry["rom"]),
            )
        if selected:
            self.table.selection_set(*(str(i) for i in selected))

    def seconds(self):
        try:
            delay = float(self.delay.get())
            return validate_games([{"rom": "validation.chd", "delay_seconds": delay}])[0][
                "delay_seconds"
            ]
        except (ValueError, OverflowError):
            messagebox.showerror(
                _tr("自動入力の設定を確認してください"),
                _tr("入力までの秒数は0以上の有限の数値にしてください。"),
                parent=self,
            )
            return None

    def add(self):
        delay = self.seconds()
        if delay is None:
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title=_tr("Startを追加するROMを選択（複数選択可）"),
            initialdir=str(self.folder if self.folder.is_dir() else self.app_dir),
            filetypes=[("Neo Geo CD", "*.chd *.cue"), (_tr("すべてのファイル"), "*.*")],
        )
        keys = {rom_key(item["rom"], self.folder) for item in self.items}
        selected = []
        for path in paths:
            key = rom_key(path, self.folder)
            if key in keys:
                continue  # Re-adding a ROM never silently replaces its timing.
            full = Path(path).resolve()
            try:
                stored = full.relative_to(self.folder.resolve()).as_posix()
            except ValueError:
                stored = str(full)
            selected.append(len(self.items))
            self.items.append({"rom": stored, "delay_seconds": delay})
            keys.add(key)
        self.refresh(selected)

    def load_selected(self, event=None):
        selected = self.table.selection()
        if selected:
            self.delay.set(f"{self.items[int(selected[0])]['delay_seconds']:g}")

    def change_delay(self):
        selected = self.table.selection()
        if not selected:
            return
        delay = self.seconds()
        if delay is not None:
            for index in selected:
                self.items[int(index)]["delay_seconds"] = delay
            self.refresh(selected)

    def remove(self):
        for index in sorted(map(int, self.table.selection()), reverse=True):
            del self.items[index]
        self.refresh()

    def confirm(self):
        self.accept(deepcopy(validate_games(self.items)))
        self.destroy()
