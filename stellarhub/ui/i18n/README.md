# Translations

StellarHub is written in English and translated into Spanish (`es`), Portuguese – Brazil (`pt`), Italian (`it`),
French (`fr`), Simplified Chinese (`zh`), Japanese (`ja`), Russian (`ru`), Ukrainian (`uk`) and
Vietnamese (`vi`).

## How it works

- Each language has one JSON file per area: `stellarhub/ui/i18n/<lang>/<area>.json`, a flat object
  `{ "English text": "translation" }`. Areas: `common`, `shell`, `home`, `sheet`, `widget`, `monitor`, `drivers`,
  `remover`, `updater`, `storage`, `optimizer`, `tester`, `autopilot`, `model3d`, `engine`, `hangar`, `privacy`,
  `benchmark`, `backups`, `tray`, and since 3.0.0 one per feature: `appearance` (Light mode), `health` (Health over time),
  `profiles`, `weekly`, and `glassfx` (Liquid glass) (the list is `AREAS` in `js/i18n.js`). The same key may appear in several areas; all files
  of a language are merged, so keep a repeated key's translation identical.
- **Interface (JavaScript):** `SH.t('Scan the disk')`, `SH.t('{n} of {total} keys', { n, total })`.
  `js/i18n.js` loads the dictionaries before any other script, so `SH.t` also works in top-level constants.
- **Engine (Python):** `from ..i18n import tr` (or `from ...i18n import tr` inside `engine/removal/`), then
  `tr("Reading the drivers…")`, `tr("{name} could not be removed.", name=x)` (str.format placeholders, by name).
- Unknown text comes back in English, so a missing entry never breaks anything.
- The language is the `language` setting: `auto` (Windows display language) or a code. Changing it reloads the
  interface; the engine, widget and tray follow.

## Rules for wrapping

- Wrap every sentence the user can read: labels, buttons, tooltips (`title`), `aria-label`, placeholders, toasts,
  empty states, errors, job progress and log lines shown in the UI, explanations, catalog names and descriptions.
- One key per complete sentence or label. Never build a sentence from translated fragments ("Found " + n + "
  files"): use placeholders, so word order can change: `t('Found {n} files', { n })`.
- Plurals: keep the code's existing choice between two keys (`n === 1 ? t('{n} file', {n}) : t('{n} files', {n})`).
- Keep HTML out of keys when possible (`<b>${t('Name')}</b>`). If a sentence has inline markup in the middle, the
  key may contain simple tags (`<b>`, `<i>`, `<br>`), and the translation must keep exactly the same tags.
- Do not translate: StellarHub, Windows and other product or company names (NVIDIA, winget, Microsoft Store,
  WebView2, SMART, BIOS…), file names, paths, registry keys, commands, units (GB, MB/s, %, °C, Hz, rpm, ms, W),
  keyboard keys (Ctrl, Alt, Esc…), technical identifiers, values the code compares or parses, settings keys,
  and console/debug-only messages (print, log files).
- Never translate a string the code later compares (`if (btn.textContent === 'Pause')`): compare a data attribute
  or state instead, and translate only what is displayed.
- Numbers: use `SH.fmt1` / `SH.fmtInt` (they follow the language: `1.234,5` in Spanish). Never parse displayed
  text back into numbers.
- Placeholders inside a translation keep exactly the same `{names}`.
- Translations are inserted as HTML in many places: do not introduce `<`, `>` or `&` that the English key lacks.

## Tone

| | Address | Style |
|---|---|---|
| es | tú | Spain Spanish, natural and short, like Windows 11 in Spanish but warmer |
| pt | você | Brazilian Portuguese |
| it | tu | |
| fr | vous | |
| zh | 你 | Simplified Chinese, concise; no spaces between Chinese characters, a space between Chinese and Latin text/numbers is fine |
| ja | (no pronoun; polite form) | Japanese like Windows 11 in Japanese: です/ます in sentences, short noun phrases for labels and buttons; 、 and 。; a space between Japanese and Latin text/numbers |
| ru | вы | Russian like Windows 11 in Russian: short and human, no bureaucratic phrasing; infinitive or imperative for buttons («Удалить», «Проверить»); counts as «Файлов: {n}» so one form reads with any number; «ё» where it belongs |
| uk | ви | Ukrainian like Windows 11 in Ukrainian, short and human, no Russianisms (встановити, not установити; під час, not при + locative); infinitive for buttons («Видалити», «Перевірити»); counts as «Файлів: {n}»; apostrophe ' (комп'ютер); units in Latin (GB, MB/s, ms), time as с / хв / год; no space before % |
| vi | bạn (avoid pronouns where possible) | Vietnamese like Windows 11 in Vietnamese, natural and short; no word-by-word calques; counts as "{n} file" (no plural forms); decimal comma, space before % is not used (50%); keep driver, registry, cache, widget in English |

Short labels stay short (buttons, tabs, chips must fit). Sentence case as in English (no Title Case).

## Glossary

| English | es | pt | it | fr | zh | ja | ru | uk | vi |
|---|---|---|---|---|---|---|---|------|
| Home | Inicio | Início | Home | Accueil | 主页 | ホーム | Главная | Головна | Trang chủ |
| Live Monitor | Monitor en vivo | Monitor ao vivo | Monitor in tempo reale | Moniteur en direct | 实时监控 | ライブ モニター | Мониторинг | Моніторинг | Giám sát trực tiếp |
| Driver Updater | Actualizador de controladores | Atualizador de drivers | Aggiornamento driver | Mise à jour des pilotes | 驱动更新 | ドライバー更新 | Обновление драйверов | Оновлення драйверів | Cập nhật driver |
| Program Remover | Desinstalador de programas | Removedor de programas | Rimozione programmi | Désinstallateur | 程序卸载 | プログラム削除 | Удаление программ | Видалення програм | Gỡ chương trình |
| Program Updater | Actualizador de programas | Atualizador de programas | Aggiornamento programmi | Mise à jour des programmes | 程序更新 | プログラム更新 | Обновление программ | Оновлення програм | Cập nhật chương trình |
| Storage Checker | Analizador de almacenamiento | Analisador de armazenamento | Analisi dello spazio | Analyseur de stockage | 存储分析 | ストレージ分析 | Анализ хранилища | Аналіз сховища | Phân tích dung lượng |
| Super Optimizer | Super Optimizador | Super Otimizador | Super ottimizzatore | Super optimiseur | 超级优化 | スーパー最適化 | Супероптимизация | Супероптимізація | Tối ưu toàn diện |
| App Hangar | App Hangar | App Hangar | App Hangar | App Hangar | App Hangar | App Hangar | App Hangar | App Hangar | App Hangar |
| Privacy & Security | Privacidad y seguridad | Privacidade e segurança | Privacy e sicurezza | Confidentialité et sécurité | 隐私和安全性 | プライバシーとセキュリティ | Конфиденциальность и защита | Конфіденційність і захист | Quyền riêng tư & bảo mật |
| Benchmark Testing | Benchmark Testing | Benchmark Testing | Benchmark Testing | Benchmark Testing | 性能测试 | ベンチマーク | Тесты производительности | Тести продуктивності | Kiểm tra hiệu năng |
| Device Tester | Probador de dispositivos | Testador de dispositivos | Test dei dispositivi | Testeur de périphériques | 设备测试 | デバイス テスト | Проверка устройств | Перевірка пристроїв | Kiểm tra thiết bị |
| Scheduled Tasks (module `autopilot`) | Programar tareas | Agendar tarefas | Attività pianificate | Tâches planifiées | 计划任务 | タスクのスケジュール | Запланированные задачи | Заплановані завдання | Tác vụ theo lịch |
| a scheduled task (inside sentences) | una tarea programada | uma tarefa agendada | un'attività pianificata | une tâche planifiée | 计划任务 | スケジュールされたタスク | запланированная задача | заплановане завдання | một tác vụ theo lịch |
| Settings | Ajustes | Configurações | Impostazioni | Paramètres | 设置 | 設定 | Параметры | Параметри | Cài đặt |
| Administrator mode | Modo administrador | Modo administrador | Modalità amministratore | Mode administrateur | 管理员模式 | 管理者モード | Режим администратора | Режим адміністратора | Chế độ quản trị viên |
| Normal mode | Modo normal | Modo normal | Modalità normale | Mode normal | 普通模式 | 通常モード | Обычный режим | Звичайний режим | Chế độ thường |
| widget | widget | widget | widget | widget | 小组件 | ウィジェット | виджет | віджет | widget |
| tray (notification area) | bandeja del sistema | bandeja do sistema | area di notifica | zone de notification | 系统托盘 | 通知領域 | область уведомлений | область сповіщень | khay hệ thống |
| driver | controlador | driver | driver | pilote | 驱动程序 | ドライバー | драйвер | драйвер | driver |
| update (noun / verb) | actualización / actualizar | atualização / atualizar | aggiornamento / aggiornare | mise à jour / mettre à jour | 更新 | 更新 / 更新する | обновление / обновить | оновлення / оновити | bản cập nhật / cập nhật |
| install / uninstall | instalar / desinstalar | instalar / desinstalar | installare / disinstallare | installer / désinstaller | 安装 / 卸载 | インストール / アンインストール | установить / удалить | встановити / видалити | cài đặt / gỡ cài đặt |
| scan (verb / noun) | analizar / análisis | verificar / verificação | analizzare / analisi | analyser / analyse | 扫描 | スキャン | сканировать / сканирование | сканувати / сканування | quét / lần quét |
| clean / cleanup | limpiar / limpieza | limpar / limpeza | pulire / pulizia | nettoyer / nettoyage | 清理 | クリーンアップ | очистить / очистка | очистити / очищення | dọn / dọn dẹp |
| leftovers | restos | resíduos | residui | restes | 残留项 | 残存ファイル | остатки | залишки | tàn dư |
| quarantine | cuarentena | quarentena | quarantena | quarantaine | 隔离区 | 隔離 | карантин | карантин | khu cách ly |
| restore point | punto de restauración | ponto de restauração | punto di ripristino | point de restauration | 还原点 | 復元ポイント | точка восстановления | точка відновлення | điểm khôi phục |
| backup | copia de seguridad | backup | backup | sauvegarde | 备份 | バックアップ | резервная копия | резервна копія | bản sao lưu |
| startup apps | aplicaciones de inicio | apps de inicialização | app all'avvio | applications au démarrage | 启动项 | スタートアップ アプリ | автозагрузка | автозавантаження | ứng dụng khởi động cùng Windows |
| service | servicio | serviço | servizio | service | 服务 | サービス | служба | служба | dịch vụ |
| registry | registro | registro | registro di sistema | registre | 注册表 | レジストリ | реестр | реєстр | registry |
| free space | espacio libre | espaço livre | spazio libero | espace libre | 可用空间 | 空き領域 | свободное место | вільне місце | dung lượng trống |
| routine (Scheduled Tasks) | rutina | rotina | routine | routine | 例程 | ルーチン | сценарий | сценарій | lịch trình |
| trigger / condition / action | disparador / condición / acción | gatilho / condição / ação | attivatore / condizione / azione | déclencheur / condition / action | 触发器 / 条件 / 操作 | トリガー / 条件 / アクション | триггер / условие / действие | тригер / умова / дія | điều kiện kích hoạt / điều kiện / hành động |
| dry run | prueba en seco | simulação | prova a secco | simulation | 试运行 | テスト実行 | пробный запуск | пробний запуск | chạy thử |
| Undo | Deshacer | Desfazer | Annulla | Annuler | 撤销 | 元に戻す | Отменить | Скасувати | Hoàn tác |
| Cancel | Cancelar | Cancelar | Annulla | Annuler | 取消 | キャンセル | Отмена | Скасувати | Hủy |
| Turn on / Turn off | Activar / Desactivar | Ativar / Desativar | Attiva / Disattiva | Activer / Désactiver | 开启 / 关闭 | オンにする / オフにする | Включить / Выключить | Увімкнути / Вимкнути | Bật / Tắt |
| health | salud | integridade | stato | état | 健康状况 | 正常性 | состояние | стан | tình trạng |
| usage (CPU…) | uso | uso | utilizzo | utilisation | 占用率 | 使用率 | загрузка | завантаження | mức sử dụng |
| temperature | temperatura | temperatura | temperatura | température | 温度 | 温度 | температура | температура | nhiệt độ |
| processes | procesos | processos | processi | processus | 进程 | プロセス | процессы | процеси | tiến trình |
| graphics card | tarjeta gráfica | placa de vídeo | scheda video | carte graphique | 显卡 | グラフィックス カード | видеокарта | відеокарта | card đồ họa |
| memory (RAM) | memoria | memória | memoria | mémoire | 内存 | メモリ | память | пам'ять | bộ nhớ |
| disk | disco | disco | disco | disque | 磁盘 | ディスク | диск | диск | ổ đĩa |
