"""Native UI only. No page bridge or business requests."""
from pathlib import Path

from .picker import choose_path
from .readout import fit_startup_window, make_grid, pixel_scale
from .settings import ACTIONS
from .setup import effective_rows, fields, save_pending, selected, summary


def confirm(form, message):
    import System.Windows.Forms as ui
    return ui.MessageBox.Show(form, message, "核对启动设置", ui.MessageBoxButtons.YesNo,
                              ui.MessageBoxIcon.Question, ui.MessageBoxDefaultButton.Button2) == ui.DialogResult.Yes


def error(form, message):
    from System.Windows.Forms import MessageBox
    MessageBox.Show(form, message, "启动设置")


def browse(form, controls, key, mode):
    item = controls[key]
    if item.ReadOnly or not item.Enabled:
        return
    try:
        value = choose_path(form, mode, item.Text.strip())
    except Exception:
        # Native selection is optional. Never leak a system exception through a UI callback.
        if form.IsDisposed:
            return
        error(form, "无法打开路径选择窗口。已保留原值，请在输入框中粘贴本机完整路径。")
        item.Focus()
        return
    if value and not form.IsDisposed:
        item.Text = value
        if key == "project" and not controls["database"].Text:
            controls["database"].Text = str(Path(value) / "agent_bridge.db")


def build_form(current=None, *, session=None, accept=None, notice=""):
    import System.Windows.Forms as ui
    from System.Drawing import Color, ContentAlignment, Font, FontStyle, Icon, Size

    values = fields(current)
    running = session is not None
    preview = running and getattr(session.owner, "is_preview", False)
    controls, buttons = {}, {}
    form = ui.Form()
    form.SuspendLayout()
    form.Name = "startup_settings"
    form.Text = "CoAgent · " + ("启动设置" if running else "连接已有工作台")
    form.Icon = Icon(str(Path(__file__).with_name("coagent.ico")))
    if not running:
        form.StartPosition = ui.FormStartPosition.CenterScreen
    form.MinimizeBox = False
    form.ShowInTaskbar = not running
    form.BackColor = Color.FromArgb(244, 247, 250)
    form.ForeColor = Color.FromArgb(34, 52, 74)
    form.Font = Font("Microsoft YaHei UI", 9.5)
    px = pixel_scale(form)
    screen = (ui.Screen.FromControl(session.window.native) if running else ui.Screen.FromPoint(
        ui.Cursor.Position)).WorkingArea
    form.MinimumSize = Size(min(px(610), screen.Width), min(px(390), screen.Height))
    form.ClientSize = Size(min(px(900), screen.Width - px(48)), min(px(556), screen.Height - px(88)))
    form.Padding = ui.Padding(px(18), px(12), px(18), px(10))
    zero = ui.Padding(0)

    def table(columns):
        layout = ui.TableLayoutPanel()
        layout.Margin = zero
        layout.Dock = ui.DockStyle.Fill
        layout.ColumnCount = len(columns)
        for width in columns:
            style = ui.SizeType.Absolute if width > 0 else ui.SizeType.Percent
            layout.ColumnStyles.Add(ui.ColumnStyle(style, px(width) if width > 0 else -width))
        return layout

    def row(layout, height):
        index = layout.RowCount
        layout.RowCount += 1
        style = ui.SizeType.Absolute if height else ui.SizeType.Percent
        layout.RowStyles.Add(ui.RowStyle(style, px(height) if height else 100))
        return index

    def put(layout, item, i, col=0, span=1):
        layout.Controls.Add(item, col, i)
        if span > 1:
            layout.SetColumnSpan(item, span)
        return item

    def label(layout, text, i, span=1):
        item = ui.Label()
        item.Dock = ui.DockStyle.Fill
        item.TextAlign = ContentAlignment.MiddleLeft
        item.Margin = zero
        item.UseMnemonic = False
        item.Text = text
        return put(layout, item, i, span=span)

    def hint(layout, text, height=50):
        item = label(layout, text, row(layout, height), layout.ColumnCount)
        item.ForeColor = Color.FromArgb(71, 92, 114)
        return item

    main = table([-100])
    form.Controls.Add(main)
    heading = "样例设置" if preview else "下次启动" if running else "连接已有工作台"
    title = label(main, heading, row(main, 32))
    title.Font = Font(form.Font.FontFamily, 14, FontStyle.Bold)
    if notice:
        note = "尚未启动。请先核对提示，再确认日常启动选项。取消不会改动原设置。"
    elif preview:
        note = "隔离预览只保存本次样例的设置。退出后重新打开会创建新样例。"
    elif running:
        note = "保存后，退出并重新打开工作台即可生效。已发布问题的截止时间不变。"
    elif current:
        note = "已载入本机设置。请确认项目、原数据库、资料和历史属于同一工作台。"
    else:
        note = "请核对项目和原数据库。客户端不会创建或升级数据库。"
    description = hint(main, note, 36)
    tabs = ui.TabControl()
    tabs.Name = "tabs"
    tabs.Dock = ui.DockStyle.Fill
    tabs.Margin = zero
    tabs.Multiline = True
    tabs.SizeMode = ui.TabSizeMode.Fixed
    tabs.ItemSize = Size(px(105), px(34))
    put(main, tabs, row(main, 0))
    tips = ui.ToolTip()
    form.Disposed += lambda *_: tips.Dispose()

    def tab(name, *, grid=False):
        page = ui.TabPage()
        page.Text = name
        page.BackColor = Color.White
        tabs.TabPages.Add(page)
        if grid:
            page.Padding = ui.Padding(px(8))
            return page
        panel = ui.Panel()
        panel.Dock = ui.DockStyle.Fill
        panel.AutoScroll = True
        panel.Padding = ui.Padding(px(18), 0, px(18), 0)
        page.Controls.Add(panel)
        layout = table([143, -100, 90])
        layout.Padding = ui.Padding(0, px(10), 0, px(10))
        layout.Dock = ui.DockStyle.Top
        layout.AutoSize = True
        layout.AutoSizeMode = ui.AutoSizeMode.GrowAndShrink
        panel.Controls.Add(layout)
        return layout

    def check(layout, key, text, i=None, col=0):
        item = ui.CheckBox()
        item.Name, item.Text = key, text
        item.Checked = values[key]
        item.Margin = zero
        item.Dock = ui.DockStyle.Fill
        controls[key] = item
        if i is None:
            return put(layout, item, row(layout, 39), span=layout.ColumnCount)
        return put(layout, item, i, col)

    def entry(layout, key, text, mode=None, *, readonly=False, paired=None):
        i = row(layout, 46)
        label(layout, text, i)
        item = ui.TextBox()
        item.Name = key
        item.Text = values[key]
        item.ReadOnly = readonly
        item.Anchor = ui.AnchorStyles.Left | ui.AnchorStyles.Right
        item.Margin = zero
        controls[key] = item
        if paired:
            pair = table([118, -100])
            put(layout, pair, i, 1, 2)
            row(pair, 0)
            put(pair, item, 0)
            check(pair, *paired, i=0, col=1).Margin = ui.Padding(px(16), 0, 0, 0)
        elif mode and not readonly:
            put(layout, item, i, 1)
            button = ui.Button()
            button.Name = "browse_" + key
            button.Text = "选择…"
            button.Dock = ui.DockStyle.Fill
            button.Margin = ui.Padding(px(10), px(7), 0, px(7))
            button.Click += lambda *_: browse(form, controls, key, mode)
            buttons[key] = put(layout, button, i, 2)
        else:
            put(layout, item, i, 1, 2)
        if mode or readonly:
            def show_path_end(*_):
                if item.Visible and not item.Focused:
                    item.SelectionStart = item.TextLength
                    item.ScrollToCaret()

            tips.SetToolTip(item, item.Text)
            item.VisibleChanged += show_path_end
            item.TextChanged += show_path_end
            item.TextChanged += lambda *_: tips.SetToolTip(item, item.Text)

    def group(toggle, keys):
        def changed(*_):
            for key in keys:
                controls[key].Enabled = toggle.Checked
                if key in buttons:
                    buttons[key].Enabled = toggle.Checked and not (managed and key == "history")
        toggle.CheckedChanged += changed
        changed()

    if notice:
        hint(tab("启动提示"), notice, 280).Name = "startup_notice"
    daily = tab("日常启动")
    entry(daily, "project", "项目目录", "folder", readonly=running)
    entry(daily, "database", "原数据库", "file", readonly=running)
    if preview:
        hint(daily, "预览固定使用本次样例的项目和数据库。正式客户端可在首次连接时选择。", 48).Name = "binding_note"
    elif running:
        hint(daily, "项目和原库在运行中只读。需要更换时，请退出后用 --settings 重新选择。", 48)
    entry(daily, "python", "基础 Python", readonly=True)
    entry(daily, "port", "本机端口", paired=("recovery", "允许按原规则恢复遗留任务"))
    entry(daily, "wait_seconds", "等待秒数", paired=("deadline", "启用回答期限（仅影响新问题）"))
    if not running:
        hint(daily, "桌面默认启用遗留恢复和 180 秒回答期限。直接启动 Web 时，遗留恢复默认关闭。")
    if preview:
        hint(daily, "请只使用样例路径。保存不会切换真实工作台，也不会启动外部程序。")
    else:
        hint(daily, "基础 Python 由桌面入口确定。正常启动会写入业务状态，并按原规则处理遗留任务。")

    managed = current is not None and getattr(current, "origin", None) == "managed"
    docs = tab("资料与 API")
    use_docs = check(docs, "docs_enabled", "启用资料问答")
    entry(docs, "docs_source", "Git 资料源", "folder")
    entry(docs, "docs_data", "资料数据目录", "folder")
    group(use_docs, ("docs_source", "docs_data"))
    if managed:
        use_docs.Enabled = False
    hint(docs, "新建工作台仅启用共享对话和独立文本历史。资料问答请打开已有项目使用。" if managed else
         "资料源留空时使用项目目录。资料数据留空时沿用原登记或默认分区。")
    use_api = check(docs, "api_enabled", "启用 DeepSeek API 文本对话")
    entry(docs, "history", "原文本历史目录", "folder")
    group(use_api, ("history",))
    if managed:
        controls["history"].ReadOnly = True
        buttons["history"].Enabled = False
    hint(docs, "本工作台沿用独立历史。关闭入口不会删除以前的对话。" if managed else
         "请选择项目外独立的原历史目录。凭据由原入口管理，发送资料仍须单独确认。")

    cli = tab("Agent 程序")
    hint(cli, "此项目的程序与账号由桌面菜单「Agent 管理」统一设置。" if managed else
         "仅选择可信的本机程序。留空沿用原环境与查找顺序。请勿填写参数或密钥。")
    entry(cli, "codex", "Codex", "cli")
    entry(cli, "dsh", "DeepSeek Harness", "cli")
    entry(cli, "grok", "Grok", "cli")
    if managed:
        for key in ("codex", "dsh", "grok"):
            controls[key].Enabled = buttons[key].Enabled = False
    hint(cli, "预览不调用本机 Agent 程序，也不检查真实版本。" if preview else
         "保存不会启动命令、登录账号或发送消息。重启后可在诊断中核对程序。")

    github = tab("GitHub 交付")
    use_delivery = check(github, "delivery_enabled", "登记 GitHub 工作树，开放逐条查询")
    entry(github, "root", "本机工作树", "folder")
    entry(github, "repo", "所有者 / 仓库名")
    entry(github, "account", "允许的账号")
    actions = {**ACTIONS, "merge_check": "只读合入检查", "b1": "B1 关注原 PR"}
    choices = table([-34, -33, -33])
    put(github, choices, row(github, 80), span=3)
    for i, (key, name) in enumerate(actions.items()):
        if i % 3 == 0:
            row(choices, 40)
        check(choices, key, name, i // 3, i % 3)
    group(use_delivery, ("root", "repo", "account", *actions))
    if managed:
        use_delivery.Enabled = False
    hint(github, "新建工作台不含 Git 工作树。交付功能请在已有项目中单独登记使用。" if managed else
         "预览仅展示只读样例，不会连接 GitHub。请勿填写个人仓库或账号。" if preview else
         "创建分支还需本地提交。B1 还需只读合入检查、本地提交和推送。\r\n"
         "登记能力后仍需逐项授权。此处不开放合入或额外文件权限。", 66)

    if running:
        owner = session.owner
        now = tab("当前生效", grid=True)
        grid, populate = make_grid("active", px, ("分组", "设置项", "当前值"))
        populate(effective_rows(owner))
        now.Controls.Add(grid)

        def changed_tab(*_):
            active = tabs.SelectedTab == now
            title.Text = "当前生效" if active else heading
            description.Text = ("本次运行的设置和服务状态。选中单元格可按 Ctrl+C 复制完整内容。"
                                if active else note)
        tabs.SelectedIndexChanged += changed_tab

    footer = table([-100, 110, 184])
    put(main, footer, row(main, 56))
    row(footer, 0)
    if running:
        option = owner.profile.options
        duration = f"等待 {option.wait_seconds} 秒" if option.deadline else "回答期限已关闭"
        label(footer, f"当前端口 {owner.profile.port}  ·  {duration}", 0)

    def save(*_):
        try:
            data = {key: item.Checked if isinstance(item, ui.CheckBox) else item.Text.strip()
                    for key, item in controls.items()}
            candidate = selected(data, running=session.owner.profile if running else None)
            action = ("仅保存到本次样例" if preview else
                      "保存并在下次启动时使用" if running else "确认并启动工作台")
            message = (summary(candidate) + "\r\n\r\n请确认这些目录仍属于原工作台，工具与交付目标均可信。"
                       + "\r\n" + action + "吗？")
            if not confirm(form, message):
                return
            if running:
                save_pending(session, candidate)
            else:
                accept(candidate)
            form.Close()
        except (ValueError, RuntimeError, OSError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "请检查本机路径、文件占用和写入权限。"
            error(form, message)

    def button(key, text, col, callback):
        item = ui.Button()
        item.Name, item.Text = key, text
        item.Dock = ui.DockStyle.Fill
        item.Margin = ui.Padding(px(10), px(12), 0, px(4))
        item.Click += callback
        return put(footer, item, 0, col)

    form.CancelButton = button("cancel", "取消", 1, lambda *_: form.Close())
    save_label = "保存到本次样例" if preview else "保存，下次生效" if running else "核对后保存并启动"
    submit = button("save", save_label, 2, save)
    submit.BackColor = Color.FromArgb(24, 82, 146)
    submit.ForeColor = Color.White
    submit.FlatStyle = ui.FlatStyle.Flat
    form.ResumeLayout(True)
    if running:
        # Modeless Show(owner) can ignore CenterParent and cascade beyond the taskbar.
        fit_startup_window(form, screen)
    return form


def show_settings(session):
    """Called on the main UI thread, owning at most one modeless editor."""
    form = getattr(session, "settings_window", None)
    if form is not None and not form.IsDisposed:
        form.Activate()
        return
    if not session.save_to or not session.owner.settings_path:
        session.warn("当前无法保存启动设置。请等待启动完成后再试。")
        return
    form = build_form(session.owner.pending_profile or session.owner.profile, session=session)
    session.settings_window = form
    form.Show(session.window.native)
