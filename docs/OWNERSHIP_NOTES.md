# 資源の所有・状態と設定の更新時機（v0.20.111）

## プロセスの所有

| 所有者 | 資源 | 正常時の終了 | 失敗時 |
|---|---|---|---|
| 親supervisor | worker Job | 最終CloseHandleで所属プロセスを終了 | 戻り値を確認。失敗したハンドルを保持し、親のプロセス終了へ引継ぎ |
| 親supervisor | Job割当前のworker | 割当後にJobへ管理を引継ぎ | 割当前の例外では個別kill/waitも試みる |
| 親supervisor | backdrop/guard/shared trace/config snapshot | Job→デスクトップ復旧→guard→trace→snapshot | 独立した各処理を継続。失敗した所有者を保持し、entryで強制終了 |
| scheduler | タイルJob、一時フォルダー、各タイルrecord | Job close後、各タイルをdispose、最後にtemp.cleanup | 1本の失敗でも他を回収。未回収recordがあればフォルダーを保持 |
| 各タイルrecord | proc/trace/content_dir | 終了確認→trace閉鎖→作業ファイル削除 | kill失敗でもwaitを試す。終了を確認できなければtrace・ファイルを保持 |
| 起動準備中のscheduler | Popen前のtrace | recordへ引継ぎ | spec/title書込やPopenの失敗でもtraceを閉じる |

Job作成は、ハンドル取得直後からtry/finallyで保護し、設定が完了して呼出し元へ渡すまで作成側が所有する。shared traceの初期書込に失敗した場合も、参照を捨てる前に閉じる。

process_cleanup.pyの保持リストは、通常の再利用キャッシュではない。失敗資源の参照を切らずにプロセス終了へ到達するための最後の保険。子が生きている可能性がある場合、TemporaryDirectoryの終了時削除も解除する。該当異常時は一時フォルダーが残る場合がある。確認せずに削除しないことを優先する。

v0.22では、親がworker世代ごとの一時フォルダーを所有し、通常モード・独立モードの作業ファイルをその配下に作る。worker再起動・最終終了・通常モードの消灯待機への移行時に、JobのActiveProcessesが0になったことを確認してから削除する。残存プロセスにはTerminateJobObjectを要求し、最大5秒の間、画面メッセージを処理しながら確認する。確認失敗時は削除せず、Job閉鎖と他資源の解放は継続する。save/state・RetroArch引継ぎ用コンテンツは対象外。親自体の強制終了やOS障害で残った古いフォルダーは自動削除しない。

v0.22では、未処理Python例外を周期切替用の75ではなく致命エラー76で終了する。正常CYCLE_SWITCHによる再起動は無制限。その他の異常終了が連続3回ならそのセッションを終了し、正常な周期切替で回数をリセットする。コア終了監視はworker_close_hang_timeout_seconds（省略時45秒）を使用し、準備120秒・起動45秒・実行15秒の役割別既定値は維持する。終了ハングをROM障害の証拠にはしない。ユーザー終了途中のハングは再起動しない。TerminateProcessのFALSEはkillで再試行し、要求成功後も5秒以内に終了しなければセッションのJob回収へ進む。

JSONの書込は同じパスの .lock ファイルでプロセス間排他し、最長5秒で待機を打ち切る。ロックファイル自体は削除しない。お気に入り・設定画面は読込時の内容との一致も確認し、別の編集があれば保存せず開き直しを案内する。障害履歴はロック中に最新ファイルを読み直して追記する。外部テキストエディターはこの排他に参加しないため、同時編集を完全には防げない。

## コアの状態

| 状態・属性 | 意味 | closeの扱い |
|---|---|---|
| dllあり、_initialized=False | DLL確保、初期化未完了 | 未初期化ならretro_deinitしない |
| _initialized=True、_game_loaded=False | retro_init成功、ゲーム未ロード | deinit→WGL解放→FreeLibrary |
| _game_loaded=True | ROMロード済み | 必要なcontext_destroyとunload→deinit→WGL→FreeLibrary |
| _cleanup_uncertain=True | callback/native lifecycleの失敗で状態不確定 | DLLを再度呼ばず保持しプロセス終了 |
| _cleanup_requires_recycle=Trueのみ | WGL/FreeLibrary等の回収未完了 | 完了済みのnative処理を繰り返さず残りだけ再試行可能。ただし次のコア開始は禁止 |
| dll/contextともなし | OS資源解放済み | 二重解放しない |

_retain_for_recycleが「保持」「終了必要」「不確定」をまとめて更新する。初期化側・callback側はretain_uncertain経由、通常の解放失敗側はclose_core経由。_cleanup_uncertainは失敗後に勝手に解除しない。

Dolphin等のdestroy_hw_before_unload、WGL共有コンテキストの順番、callbackの参照保持、ネイティブDLL内部の動作は変更しない。上表はホストが追跡できる状態の説明であり、コア内部資源の所有を移し替えたものではない。

## 設定の出所と更新

| データ | 読む場所・時機 | 互換性として残す点 |
|---|---|---|
| config.json | 親の起動時。workerへ共有snapshotで引継ぎ | workerで別時点のファイルへ勝手に切り替えない。不正snapshotのfile fallbackなし |
| systems/*.json | workerの準備時。read_system_configで1ファイルを読む | 読込・JSON/構造操作エラーは従来どおりログを出して当該ファイルをスキップ。キー検証の全面厳格化なし |
| slot spec | schedulerが選択した時点にsystem/cfg等を書き、子が読む | 実行中の編集を子の起動途中に混ぜない。Job所属後gateで開始 |
| ブラック/ホワイトリスト | 親session準備、scheduler安全フィルター | 白による救済とsession隔離の役割を維持 |
| favorites.json | schedulerの更新検知、通常モードのサイクル更新 | 起動時固定へ変更しない |
| state/rom_catalog.json | workerの起動時 | 手動更新方式、signature不一致時の機種別走査、安全フィルターを維持 |

固定一覧更新コマンドは、壊れたsystemsで良好な一覧を置き換えないため通常workerより厳格。これはv109からの既存仕様であり、今回読込関数の共通化を理由に同一化しない。

## resourceの互換境界

v113でユーザー指定により通常モード基準へ統一。resource_weightは省略/変換失敗時1・負数0。group名はstr化してstripし、空文字ならグループなし。resource_groups/グループ定義が非dict、max_weight変換失敗・省略・0以下は上限なし。明示的nullは通常と同じ"None"グループになる。独立の使用量・候補可否・お気に入り予約も通常の共通関数を使う。max_concurrentの不正値の例外と、役割別の省略時既定値は維持する。heavy_cd専用リストはない。

起動中のタイルもresource予約に含め、2並列の上限とresource上限の両方を満たす場合だけ新たに起動する。

## 残す境界

main/supervisor_mainには画面・ループ・安全状態の組合せがまだ残る。今回、親セッション終了と所有権移譲を明示したが、状態付きcallbackを丸ごと別クラスへ移動していない。さらに整理する場合も、終了順と特殊コア処理を固定した小単位に分ける。

お気に入り照合は固定一覧により約0.2秒になった実測があるため、非同期スレッド・世代管理は今回は導入しない。将来大規模化で再び応答性が問題になった場合に検討する。


## v112: 親の状態の寿命

| 所有者 | 寿命 | 内容 | 終了処理 |
|---|---|---|---|
| SupervisorSafety | 親のセッション | 永続ROM履歴、whitelist、隔離、障害回数、機種一時停止 | Python管理の状態のみ。worker再起動時は保持 |
| WorkerWatchdog | 1 worker | 監視時刻・進捗key・停止snapshot | 新workerで新規作成。プロセス/traceは所有しない |
| supervisor_main | 親のセッション | Job、backdrop、guard、trace、config snapshot、worker | 既存process_cleanupへ引継ぎ |

SupervisorSafety.loadはworker起動前に一度呼び出す。故障履歴更新は従来の順序と部分更新を保持し、save失敗時に推測で巻き戻さない。監視用閾値の初期読込・ログも既存のタイミングのまま保持する。WorkerWatchdogは共有mappingを借りて読むだけで、破棄・閉鎖しない。監視の停止時に保持したsnapshotはworker退出後の既存判定に使用する。


## 共通リファクタ後の責務

| モジュール | 責務 | 維持する境界 |
|---|---|---|
| system_config / tile_layout | 有効機種の選定、初期ウィンドウ配置 | CLI・プレビュー・通常セッションごとの既存条件 |
| runtime_catalogs | タイトル・ROM・永続安全情報の読込 | 遅延読込とお気に入り更新時機は従来どおり |
| slot_selection | 通常周期の選定、起動再試行候補、独立タイルの選定 | 起動中の予約を含む資源上限、隔離、選定順と乱数の使用回数 |
| runtime_policy | 周期時間、フェード、障害判定、監視閾値 | 設定値の既定値と不正値の扱い |
| favorites / favorites_editor | お気に入りの保存・照合と製品別Tk編集画面 | 従来の呼び出し互換と保存時の競合検査 |
| libretro_core / libretro_abi | libretroコアDLL・callback・フレームの所有、API宣言 | DLLのロード・解放、callback寿命、WGL連携と例外処理を維持 |
| core_video | libretro video callbackと遅延HW readback | callback内でのGL操作禁止、frame状態・参照所有・画素形式・例外の順序を維持 |
| core_callbacks | libretro callback登録と例外隔離 | 全callback参照を最初のネイティブ登録前に所有者に保持する |
| core_interfaces | libretro環境callbackのcommand判定・性能・ログ・HW描画の登録と変数ABI入出力 | callback参照・HW要求の所有はcoreインスタンスに残し、ABI・登録順を維持 |
| core_lifecycle | 失敗時のコア後処理、保持資源と再起動判断 | コアのclose順、trace順、プロセス隔離必須コアの再利用禁止 |
| scheduler_observation | 独立タイルの終了・hang監視と隔離記録 | 監視順、永続化条件、slot解放依頼と再試行時刻を維持し、所有権はscheduler側に残す |
| supervisor_worker | worker起動引数・環境生成、電源通知待機、監視・終了観測・再起動判定 | Job・プロセスの所有を移さず、設定snapshot・隔離・終了trace・背景再描画の順序を維持 |
| process_cleanup | 終了確認済みタイルのtrace・作業ファイル回収 | wait失敗なら保持し、削除しない。画面の再描画は呼出し元の責務 |
| worker_job | Job構造体、作成・割当 | KILL_ON_JOB_CLOSE、割当前の所有、kernelの呼出し規約を維持 |
| win32_abi / win32_bindings / win32_runtime | ABI構造体・定数、DLL API宣言、共有DLLハンドル | ポインタ幅・呼出規約・宣言順・参照の同一性を維持 |
| gdi_surface / gdi_window | 描画資源・オフスクリーン合成とHWNDの所有 | DC/bitmapの解放順、callback寿命、入力・電源メッセージ、プレビュー親の所有権を維持 |
| wgl_context / wgl_bindings / wgl_framebuffer / wgl_readback / wgl_safety | WGLコンテキスト・FBOの所有、API宣言、読戻しと回収 | 共有コンテキスト、生成・解放順、DLL・ABIの同一性を維持 |
| display_lifecycle | supervisorの背景画面・復旧・電源待機 | Job終了と背景画面の後始末、画面復帰条件を維持 |
| cycle_cleanup | 通常周期の逆順コア解放・背景初期化・作業ディレクトリ回収 | trace・解放不能時のワーカー再起動・例外・所有者のfinallyを維持 |
| cycle_render | 通常周期の各コア実行・trace・合成・fade・heartbeat・frame pacing | frameの呼出順と例外・時刻計測・表示順を維持し、資源所有は移さない |
| normal_cycles | 通常・プレビューモードの周期実行、描画、資源回収 | 既存の選定・描画・監視trace・reverse close・worker再起動順を維持 |
| slot_startup | 1枠の起動・失敗時の候補再選択 | 乱数、予約、trace、ロード・解放・再起動の順を維持 |
| settings_field / product_field_policy / product_settings | 設定値の検証と製品別の設定項目 | 既存キー・既定値・検証規則・互換公開名を維持 |
| ui_text / product_ui_text | UI言語選択・共通と製品固有の翻訳 | 翻訳辞書の値、順序、書式プレースホルダーを維持 |
| product_runtime / tile_worker | 製品固有のログ初期化・起動入力・タイル実行 | Wallpaperの埋込みログ、停止/再開、有効時間、Mega CD入力間隔を維持 |
| worker_workspace | Jobで所有する世代別作業フォルダー | 生存不明の子がいる場合は保持。Saverの通常回収とWallpaperのファイルロック再試行は区別 |

共通Python処理は、同じ契約・回帰テストに合格した変更をSaverからWallpaperへ反映する。製品固有の起動入力間隔（例: WallpaperのMega CD）、停止・再開、デスクトップ上の描画・タイル選択は安易に同一化しない。startup_preparation.pyなどは原則同一内容にし、製品差はproduct_runtime.py・tile_worker.pyに明示する。ただしRN37で確認したSaverの入力診断・フォーカス対策に伴う6ファイル（native_saver.py、independent_slots.pyを含む）は、確認済みの内容に限り差分を維持する。Wallpaper固有のゲーム選択とレイアウト計算はそれぞれwallpaper_selection、wallpaper_layoutに置き、Explorer・Job・ウィンドウ・イベントの所有はnative_wallpaperに残す。

両製品の実行時Pythonモジュールは `tools/check_shared_modules.py` で分類を管理し、同じ段階のチェックアウト同士で共通76本をバイト単位で照合する。RN37時点で70本が完全一致し、残り6本は確認済みSHA-256の組のみ許容する。製品固有12本（共通ファイル名を持つもの）とWallpaper専用10本を区別する。新規ファイルの分類は両製品で合意して更新する。単独リポジトリのCIでは実行時モジュール一覧の過不足を回帰テストで検査する。バイト単位の両製品照合はローカルで行い、GitHub Actionsで他方のリポジトリを自動取得する構成ではない。

Windows CIでは実際のJob Objectによる孫プロセス回収、オフスクリーンGDI描画（XRGB8888 / RGB565 / 0RGB1555、上下方向、リサイズ、解放）、非表示の親ウィンドウでのプレビュー子HWNDの生成・終了・資源回収を確認した。実際にデスクトップへ表示する試験、電源/ロック切替、実コアやGPUを使う試験ではない。RN07でWGL・LibretroCore・通常/プレビュー周期・親worker起動準備/終了観測を分離し、libretroの環境callback登録も分離した。mainには画面準備とモード分岐、supervisor_mainにはJob・子プロセス・背景画面・共有mapping・構成snapshotの所有と再起動判断が残る。さらに高リスク境界を変更する前には、実際のWindows環境で複数モニター、通常/独立モード、コア起動失敗・再起動、画面ロック・復帰、実OpenGLコア、長時間動作を確認する。特にctypesのABI、callback参照寿命、DLL解放順、Job所属前のgate、描画デバイスの回収順は、単なる行数削減を目的に変更しない。モック・実Job・実GDI統合テスト・パッケージ生成は、実機・実ROMを用いた画面表示や長時間動作の確認に代わるものではない。


## RN10 の所有境界

- Wallpaperのセッション停止と期限の補正はwallpaper_pause、初期配置・空きモニターへの補完はwallpaper_layout、期限順の候補選択はwallpaper_selection、ワーカー設定と起動specの組み立てはwallpaper_configに置く。イベント操作の失敗時の扱い、候補順、停止中のモニター除外、Job所属後の起動gateを維持し、プロセス・イベント・geometryの生存期間はnative_wallpaperが管理する。
- independent_slotsは空き枠選択（起動中の予約も含む）と起動トランザクションを分離する。saver_controlsは永続リスト更新とUI選択状態・タイル破棄・再試行の責務を分離する。プロセス終了待ちが失敗した場合は枠を早期に再利用しない。
- 通常周期のheartbeatとフレーム期限補正はcycle_renderに置く。既存の時刻取得順、遅延閾値、コアの終了順、資源所有者を維持する。
- settings_storeはグループ所属の差分と全ファイルの保存前検証を扱い、settings_dialogは保存・保存済みの表示・エラー表示・未保存分の再試行を管理する。保存は各ファイルの従来のロック・バックアップ・置換を使う。複数ファイルを一括で原子的に更新する仕組みではない。
