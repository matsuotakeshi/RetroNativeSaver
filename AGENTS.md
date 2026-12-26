# Project development instructions

This repository shares a coding standard with RetroNativeSaver and RetroNativeWallpaper.

- Read and follow [CODING_STYLE.md](CODING_STYLE.md) before changing source code.
- Preserve existing behavior, configuration/data compatibility, native ABI and process isolation.
- Do not combine broad formatting, refactoring, feature additions and bug fixes in one change.
- Check the counterpart repository when changing shared logic and document whether the change applies there.
- Follow the staged adoption policy: do not globally reformat existing code or introduce strict lint gates without a separate reviewed change.
- Document tests performed and any unverified Windows-specific behavior.
