"""ROM-scoped extra Start presses for NeoCD; never synthesize Windows input."""

from copy import deepcopy
import math
import ntpath
from pathlib import Path

from favorite_input import FavoritePress
from startup_input import StartTwice
from ui_text import tr as _tr

SETTING = "startup_start_games"


def validate_games(value):
    if not isinstance(value, list):
        raise ValueError(_tr("ゲーム別Start入力はJSON配列にしてください。"))
    result, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict):
            raise ValueError(_tr("ゲーム別Start入力にはROMファイルと秒数を指定してください。"))
        rom = entry.get("rom")
        if not isinstance(rom, str) or not rom.strip() or any(c in rom for c in ("\0", "\r", "\n")):
            raise ValueError(_tr("ROMファイルのパスを確認してください。"))
        raw = entry.get("delay_seconds")
        try:
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError
            delay = float(raw)
            if not math.isfinite(delay) or delay < 0:
                raise ValueError
        except (ValueError, OverflowError):
            raise ValueError(_tr("入力までの秒数は0以上の有限の数値にしてください。")) from None
        key = ntpath.normcase(ntpath.normpath(rom)).casefold()
        if key in seen:
            raise ValueError(_tr("同じROMファイルが重複しています。"))
        seen.add(key)
        result.append(dict(deepcopy(entry), rom=rom, delay_seconds=delay))
    return result


def rom_folder(system, app_dir):
    folder = Path(system.get("rom_dir") or app_dir)
    return folder if folder.is_absolute() else Path(app_dir) / folder


def rom_key(rom, folder):
    path = Path(rom)
    if not path.is_absolute():
        path = Path(folder) / path
    return str(path.resolve()).replace("\\", "/").casefold()


def configured_delay(system, rom, app_dir):
    """Match the selected source ROM, never the extracted temporary copy."""
    if rom is None or not system.get(SETTING):
        return None
    try:
        entries = validate_games(system[SETTING])
        target = rom_key(rom, app_dir)
        folder = rom_folder(system, app_dir)
        for entry in entries:
            if rom_key(entry["rom"], folder) == target:
                return entry["delay_seconds"]
    except (ValueError, OSError, RuntimeError) as exc:
        # Bad optional input must not turn a working ROM into a failed/blacklisted ROM.
        print(f"[startup-input] neocd: ignoring invalid {SETTING}: {exc}", flush=True)
    return None


class GameStart:
    """Finish the existing boot sequence, release, then send one extra Start.

    The requested delay is measured from the first emulation frame. If boot
    input stalls or finishes later, the extra press waits for its release frame.
    Each core owns its own clock and controller state.
    """

    def __init__(self, delay_seconds, boot_start=True):
        self.boot = StartTwice() if boot_start else None
        self.game = FavoritePress(
            {"delay_seconds": delay_seconds, "device": "joypad", "key": "Start"}
        )
        self.total = 3 if self.boot else 1
        self.count = 0
        self.active = self.boot or self.game

    def advance(self, now):
        if self.game.started is None:
            self.game.started = now
        if self.boot is not None and (self.boot.count < 2 or self.boot.down):
            self.active = self.boot
            pressed = self.boot.advance(now)
            self.count = self.boot.count
            return pressed
        self.active = self.game
        pressed = self.game.advance(now)
        self.count = (self.boot.count if self.boot else 0) + self.game.count
        return pressed

    def state(self, port, device, index, ident):
        return self.active.state(port, device, index, ident)
