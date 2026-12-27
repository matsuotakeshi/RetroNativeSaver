# RN-01b — 共通コード差分・回帰試験台帳

作成: 2026-12-28 JST。両製品に同一内容を保持する。

## 1. 基準と範囲

- Saver main: `7c3647869e286adb387eee9e86c264383a7627d5`
- Wallpaper main: `b1dda468385664412c2213c0ab94937caa99d356`
- RN-01a の両 PR #3 マージ直後の Git tree を比較。ルート直下の追跡済み Python ファイルを対象とし、`test_*.py` は別集計。サブディレクトリの旧版・配布データ・構成・ビルドファイルはこの表の件数に含めない。
- 同名ファイルは blob SHA で比較し、差分のある現行ソース 13 件、テスト 4 件の内容を確認。行数のみを変更判断に用いない。

| 区分 | Saver | Wallpaper | 同一 | 同名差分 | Wallpaper のみ |
|---|---:|---:|---:|---:|---:|
| 現行 Python ソース | 63 | 71 | 50 | 13 | 8 |
| ルートの unittest ファイル | 92 | 99 | 88 | 4 | 7 |

Saver 専用のルート Python ファイルはなし。ただし Saver 固有の実行経路は共有ファイル内に存在する。RN-01a の実行済み Windows unittest は Saver 846 件、Wallpaper 890 件、両ビルド成功。

## 2. 意図的な差分と持ち戻し候補

「共通化候補」は実装決定ではない。既存の既定値を変える変更は規約適用とは別の PR にする。

| ファイル | 現行の差分 | 方針と具体的な回帰確認 |
|---|---|---|
| `app_version.py` | v0.23 / v0.1.2 | 製品別版数を維持。起動ログ、バイナリの版数を確認。 |
| `native_saver.py` | Wallpaper 組込み時のログ初期化抑制、`LibretroCore` の起動入力クロック差替え | 組込み境界を維持。通常 SCR のログ、組込み時のログ衝突防止、実行フレーム基準の入力を確認。 |
| `independent_slots.py` | `run_slot` のウィンドウ生成・一時停止フック、停止時間の除外、エミュレート時間、回転要求ファイル | 非同期スケジューラの共有化候補。ただし Saver の完了終了と Wallpaper の回転/一時停止の意味を維持する。 |
| `startup_input.py` | `StartTwice` が Wallpaper のみ間隔引数を持つ | オプション化の共通化候補。デフォルト1秒、遅延時もリリースフレームを挟むことを確認。 |
| `startup_preparation.py` | Mega CD は Wallpaper で2秒間隔、Saver は1秒間隔。Neo Geo CD・PC Engine CD は両方1秒 | 現行差分を維持。Saver へ2秒設定を持ち戻すかは別判断。お気に入りの入力設定の優先も確認。 |
| `worker_workspace.py` | `cleanup` の Wallpaper 専用 opt-in ロック再試行 (上限2秒、WinError 5/32/33)、期限後の残置 | opt-in 化は共通化候補。Job の終了確認を最優先、既定ではエラーを伝播。無関係なエラーは無視しない。 |
| `favorite_titles.py` | ROM スキャナ注入、子ダイアログ後の grab 復元 | 共通化候補。Saver の従来拡張子走査も維持。選択 ROM の実パス、モーダル操作を確認。 |
| `favorites.py` | `show_favorites_editor` の親ウィンドウ、Wallpaper の機種・走査・保存反映説明、ブラックリスト方針 | 共通データ管理と製品固有 UI を区別。Saver の優先1枠と Wallpaper のブラックリスト優先を混同しない。 |
| `screen_layout.py` | Wallpaper のアスペクト比・最大4行を考慮した配置関数群 | 汎用幾何計算と製品別レイアウト制約を分離。Saver の従来レイアウト維持。 |
| `settings_dialog.py` | Wallpaper モードの設定項目、再生条件、起動設定、管理 UI、再読込 | UI を製品別に維持。既存値、未変更キー、モード別表示と保存を確認。 |
| `settings_store.py` | Wallpaper の輝度・回転・再生条件・EXE名検証 | 永続化の共通部分を分離候補とし、キー、値の型、既定値、未知キー保持を維持。 |
| `system_settings_editor.py` | Wallpaper モードで表示項目を制限し説明を切替 | 製品固有項目の表示を維持。機種別設定の継承・削除・保護を確認。 |
| `ui_text.py` | Wallpaper 用の日英訳50項目追加 | 共有訳の更新は両製品、製品固有訳は混同しない。日英ラベルの欠落を確認。 |

Wallpaper 専用8ファイル: `native_wallpaper.py`, `wallpaper_config.py`, `wallpaper_lists.py`, `wallpaper_pause.py`, `wallpaper_settings.py`, `wallpaper_startup.py`, `wallpaper_tray.py`, `wallpaper_visibility.py`。
壁紙のデスクトップ層、独自プロファイル、回転、トレイ、前面/バッテリー/RDP/モニター被覆の停止、起動登録は Saver のスクリーンセーバー制御と別仕様。

同名テスト差分は次の4件。

| テスト | 差分の意味 |
|---|---|
| `test_fm7_disks.py` | Saver の systems / Wallpaper の systems.example フィクスチャ参照 |
| `test_grouped_mode.py` | 同上。製品別の設定配置を維持 |
| `test_neocd.py` | Wallpaper の Mega CD 2秒、他 CD 1秒と遅延を保護 |
| `test_runtime_policy.py` | Wallpaper の負荷時のエミュレート時間基準の CD 入力、お気に入り入力時刻を保護 |

Wallpaper 専用テスト7件: `test_wallpaper_config.py`, `test_wallpaper_layout.py`, `test_wallpaper_pause.py`, `test_wallpaper_recovery.py`, `test_wallpaper_startup.py`, `test_wallpaper_tray.py`, `test_wallpaper_visibility.py`。

## 3. 共通リファクタ候補と回帰ゲート

| 優先 | PR 単位候補 | 主な既存回帰テスト |
|---|---|---|
| 1 | Saver の同一・純粋モジュールを小単位で書式修正。例: `catalog_paths.py`, `frame_format.py`, `core_options.py`, `startup_timing.py`。差分ゼロの動作を確認して Wallpaper に同じ変更を適用 | `test_catalog_paths.py`, `test_frame_format.py`, `test_core_options.py`, `test_startup_timing.py` |
| 2 | `startup_input.py` / `startup_preparation.py` の入力時刻と製品別方針整理（意味変更なし）。`worker_workspace.py` opt-in 再試行は別 PR | `test_startup_input.py`, `test_neocd.py`, `test_runtime_policy.py`, `test_startup_boundaries.py`, `test_process_cleanup.py`, `test_rn01b_contracts.py` |
| 3 | `favorite_titles.py`, `favorites.py`, `settings_store.py` のデータ境界と UI の分離、`settings_dialog.py` / `system_settings_editor.py` は別 PR | `test_favorite_titles.py`, `test_favorites.py`, `test_favorite_blacklist.py`, `test_settings_dialog.py`, `test_system_settings.py`, `test_ui_text.py`, `test_rn01b_contracts.py` |
| 4 | `independent_slots.py` の `run_slot` / `run_scheduler`、`screen_layout.py` の計算境界を整理 | `test_independent_slots.py`, `test_runtime_policy.py`, `test_scheduler_boundaries.py`, `test_scheduler_control.py`, `test_wallpaper_layout.py`（Wallpaper） |
| 5 | `native_saver.py` の Win32/libretro 境界、ROM/設定、描画、監視処理を責務別に分割。共有部分の移植後 `native_wallpaper.py` 固有整理 | `test_core_boundaries.py`, `test_gdi_boundaries.py`, `test_wgl_boundaries.py`, `test_catalog_pipeline.py`, `test_supervisor_session.py`, `test_refactor_compatibility.py`, Wallpaper専用テスト群 |

ネイティブ ABI、コールバック寿命、Job Object、安全な終了順序、IPC、JSON、ログ、プロセス隔離は独立レビュー対象。各 PR は小さくし、静的指摘数だけで合否を決めない。既存テストを削除・緩和しない。CI は両製品の全 unittest とパッケージビルドを確認してから次へ進む。共通ライブラリ抽出は今回の対象外。

RN-01b で追加する `test_rn01b_contracts.py`: 共通の未確認生存ワーカーの一時ファイル保持、既定時ロック失敗の伝播（両製品2件）。Wallpaper 専用でロック再試行成功、期限後保持、その他エラー伝播、EXE名の正規化・重複排除、不正入力拒否、お気に入りのスキャン注入・設定非改変（6件）。実ファイルの一時ディレクトリとモックを使用。実 Win32 のロックやネイティブコアを実行した証拠ではない。

## 4. Windows 実機・適切な VM での確認表

| 対象 | 判定条件 |
|---|---|
| 共通 | 既存設定で起動、日英設定、ROM・BIOS・コア読込、複数ワーカー、コア障害/タイムアウトから復帰、終了後に子プロセス残存なし |
| Saver | SCR /s・/c・/p、通常/グループ、対応環境の最大64枠、セーブ/お気に入り、キー操作、終了後 RetroArch 起動 |
| Wallpaper | 背面描画、トレイ、独自設定再読込、一括シャッフル、回転、モニター被覆/ロック/RDP/バッテリー等の一時停止と復帰、停止時の後始末 |
| 性能 | 同一ハードウェア・設定・ROM/コアで CPU/メモリ/FPS/起動所要時間と長時間運転の変化を測定 |

RN-01b では production source、ABI、設定既定値、リリース、デスクトップ統合に変更を加えない。CI の Windows ビルドだけで上記実機項目を完了扱いしない。

## 5. 基準時点で blob が同一の現行ソース50件

`catalog_paths.py`, `computer_disks.py`, `config_snapshot.py`, `core_callbacks.py`, `core_lifecycle.py`, `core_options.py`, `desktop_launch.py`, `diagnostic_io.py`, `favorite_input.py`, `favorite_input_editor.py`, `file_transaction.py`, `fixed_rom_catalog.py`, `fm7_disks.py`, `frame_format.py`, `gdi_safety.py`, `initialize_config.py`, `launch_options.py`, `libretro_abi.py`, `log_output.py`, `memory_cards.py`, `neocd_start.py`, `neocd_start_editor.py`, `overlay_scroll.py`, `pc88_disks.py`, `presentation_restart.py`, `process_cleanup.py`, `resource_policy.py`, `retroarch_launch.py`, `rom_catalog.py`, `rom_list_editor.py`, `rom_list_policy.py`, `rom_state_store.py`, `runtime_catalogs.py`, `runtime_policy.py`, `saver_actions.py`, `saver_controls.py`, `single_system_mode.py`, `slot_selection.py`, `startup_timing.py`, `supervisor_guard.py`, `supervisor_safety.py`, `supervisor_watchdog.py`, `system_config.py`, `system_settings.py`, `tile_layout.py`, `title_metadata.py`, `wgl_bindings.py`, `wgl_readback.py`, `wgl_safety.py`, `wonderswan_rotation.py`.
