"""D7/D8/D11. The trusted Windows surface for local program and project grants."""
from pathlib import Path
from queue import Empty, SimpleQueue
import os
import threading
from urllib.parse import urlsplit

from .member_auth import Login
from .member_packages import DEEPSEEK, MemberError, RELEASES
from .picker import choose_path
from .readout import make_grid, pixel_scale


_FILES = {"none": "不授权项目文件", "read": "允许读取项目文件", "write": "允许读写项目文件"}


def _file_check_error(error):
    if isinstance(error, FileNotFoundError):
        return "未找到程序或配套文件，请核对位置并重新选择。"
    return "无法核实本次操作所需的文件，请检查路径、权限、文件占用与可用磁盘空间。"


def download_note(agent):
    release = RELEASES[agent]
    suffix = {
        "codex": "下载完整 .tar.gz 包，保留压缩文件。",
        DEEPSEEK: "请选择文件名以 win_amd64.whl 结尾的 Windows 包，保留压缩文件。",
        "grok": "下载后保存在长期使用的位置。需要 VC++ 运行库。",
    }[agent]
    impact = ("选择文件后，工作台将核对并解包到当前用户的程序目录。"
              if release.tree else "仅关联所选程序，不代为安装。")
    return (f"{release.name} {release.version} · Windows x64\n"
            f"来源 {urlsplit(release.url).hostname}，下载约 {release.size / 1e6:.1f} MB，"
            f"程序约 {release.expanded / 1e6:.1f} MB。\n\n"
            f"{suffix}{impact}不会修改系统 PATH。\n"
            "请确认你同意厂商使用条件。需要网络和对应账号资格。\n\n"
            "现在打开官方获取页面或文件？")


def enable_note(store, agent, files, collaboration):
    names = [RELEASES[key].name for key in store.snapshot()["members"]]
    names.append(RELEASES[agent].name)
    warning = "" if store.configured() else (
        "\n首次启用后本项目以这里确认的名单为准。旧偏好保留，未启用成员不能参与。\n")
    return (f"项目 {store.project}\n本次启用后 {'、'.join(names)}\n"
            f"统一项目权限 · {_FILES[files]} · "
            f"{'允许参与协作' if collaboration else '仅普通消息'}\n"
            "授权是上限，实际操作仍受工具限制。不开通命令执行、GitHub 或额外权限。\n"
            "提问时项目规范、所选项目内容和获准的近期共享消息可能发送给厂商，消耗账号额度。"
            f"{warning}\n确认在此项目启用？")


def describe(agent, record):
    release = RELEASES[agent]
    row = record or {}
    active = bool(row.get("generation"))
    account = ("已确认本次登录" if row.get("verified") else
               "待核实，请重新登录" if row.get("account") else "未登录")
    return [
        ("程序", "目标版本", f"{release.name} {release.version} · Windows x64"),
        ("程序", "获取来源", f"{urlsplit(release.url).hostname} · {release.size / 1e6:.1f} MB"),
        ("程序", "上次检查", "未检查" if not row else
            ("已核对受管版本" if row["managed"] else "已核对本机版本")),
        ("程序", "位置", row.get("command", "尚未关联。可先获取官方文件，再选择已下载的文件。")),
        ("账号", "本机授权", account),
        ("当前项目", "共享对话", "已申请启用，派发情况见共享对话" if active else "未启用"),
        ("当前项目", "项目文件", _FILES[row["files"]] if active else "未授权"),
        ("当前项目", "任务协作", "允许参与" if active and row["collaboration"] else "未授权"),
    ]


def _enable_member(store, agent, files, collaboration, busy, request, *, expected=None, approval=None):
    from .project_access import verify_registration
    verify_registration(store.profile, agent)
    store.enable(agent, files=files, collaboration=collaboration, busy=busy,
                 stop=request.stop.is_set, expected=expected, approval=approval)


def _refresh_after_change(store, changed, success, text):
    # A failed operation can still have revoked a previous grant. Ask the
    # service to clear stale rows even when the UI could not finish the write.
    try:
        if changed() is False and success:
            success, text = False, "设置已保存，服务尚未确认生效。任务结束后请重新打开菜单核对。"
    except Exception:
        if success:
            success, text = False, "设置已变化，请核对工作台服务和实际成员名单。"
    if not success:
        try:
            store.snapshot()
        except Exception:
            text = "未能核实授权变更，已暂停成员派发。请检查存储空间，重开工作台并重新确认授权。"
    return success, text


def _policy_summary(files, collaboration):
    return f"{_FILES[files]} · {'允许参与协作' if collaboration else '仅普通消息'}"


def _policy_heading(current, preset):
    if preset:
        return "预设未生效 · 原有 Agent 仍按原有方式运行"
    if current.legacy:
        return "原有权限尚未统一，请核对后保存。"
    if current.confirmed:
        return "已保存 · " + _policy_summary(current.files, current.collaboration)
    return "首次设置 · 确认后适用于本项目启用的所有 Agent"


def _confirm_policy(form, note):
    import System.Windows.Forms as ui
    return ui.MessageBox.Show(form, note, "核对项目权限", ui.MessageBoxButtons.YesNo,
                              ui.MessageBoxIcon.Question, ui.MessageBoxDefaultButton.Button2) == ui.DialogResult.Yes


def build_policy(store, changed):
    import System.Windows.Forms as ui
    from System.Drawing import Color, ContentAlignment, Font, Icon, Size

    current = store.policy()
    form = ui.Form()
    form.Name = "project_permissions"
    form.Text = "CoAgent · 项目权限控制"
    form.Font = Font("Microsoft YaHei UI", 9.5)
    form.Icon = Icon(str(Path(__file__).with_name("coagent.ico")))
    px = pixel_scale(form)
    area = ui.Screen.FromPoint(ui.Cursor.Position).WorkingArea
    form.StartPosition = ui.FormStartPosition.CenterParent
    form.ShowInTaskbar = form.MinimizeBox = False
    form.BackColor = Color.FromArgb(244, 247, 250)
    form.ForeColor = Color.FromArgb(34, 52, 74)
    form.MinimumSize = Size(min(px(498), area.Width), min(px(380), area.Height))
    form.ClientSize = Size(min(px(600), area.Width - px(32)), min(px(413), area.Height - px(86)))
    form.Padding = ui.Padding(px(18), px(12), px(18), px(12))
    layout = ui.TableLayoutPanel()
    layout.Dock = ui.DockStyle.Fill
    layout.ColumnCount = 1
    layout.ColumnStyles.Add(ui.ColumnStyle(ui.SizeType.Percent, 100))
    layout.AutoScroll = True
    form.Controls.Add(layout)

    def add(control, height, name):
        control.Name = name
        control.Dock = ui.DockStyle.Fill
        pos = layout.RowCount
        layout.RowCount += 1
        layout.RowStyles.Add(ui.RowStyle(ui.SizeType.Absolute, px(height)))
        layout.Controls.Add(control, 0, pos)
        return control

    def label(text, height, name):
        control = add(ui.Label(), height, name)
        control.TextAlign = ContentAlignment.MiddleLeft
        control.UseMnemonic = False
        control.Text = text
        return control

    path = add(ui.TextBox(), 37, "project_path")
    path.ReadOnly = True
    path.Text = str(store.project)
    preset = store.preset_only()
    saved = label(_policy_heading(current, preset), 40, "saved_permissions")
    files = add(ui.ComboBox(), 40, "project_files")
    files.DropDownStyle = ui.ComboBoxStyle.DropDownList
    for title in _FILES.values():
        files.Items.Add(title)
    files.SelectedIndex = tuple(_FILES).index(current.files)
    files.Enabled = store.allow_files
    collaboration = add(ui.CheckBox(), 38, "project_collaboration")
    collaboration.Text = "允许参与协作"
    collaboration.Checked = current.collaboration
    note = ("共享对话默认跟随项目，可在对话中改为只读或关闭文件工具。" if store.allow_files
            else "项目目录内含工作台数据库，文件工具已关闭。")
    label(note + "\n获准读取的内容和协作所需的项目规范可能发送给 Agent 服务商。"
          "\n这里不启用 Agent，也不开放命令执行或 GitHub 交付。", 94, "permission_help")
    status = label("", 66, "permission_result")
    buttons = add(ui.TableLayoutPanel(), 50, "permission_buttons")
    buttons.ColumnCount, buttons.RowCount = 2, 1
    for _ in range(2):
        buttons.ColumnStyles.Add(ui.ColumnStyle(ui.SizeType.Percent, 50))
    save, close = ui.Button(), ui.Button()
    save.Name, save.Text = "save_policy", "保存预设" if preset else "核对并保存"
    close.Text, close.DialogResult = "关闭", ui.DialogResult.Cancel
    save.Dock = close.Dock = ui.DockStyle.Fill
    buttons.Controls.Add(save, 0, 0)
    buttons.Controls.Add(close, 1, 0)
    form.CancelButton = close

    def apply(*_):
        policy, allow = tuple(_FILES)[files.SelectedIndex], collaboration.Checked
        impact = ("仅保存预设，当前运行的 Agent 不受此限制。在「Agent 管理」首次确认启用后生效。"
                  if preset else "调整适用于本项目所有已启用的 Agent。跟随项目的对话将采用此设置。")
        note = (f"项目 {store.project}\n{_policy_summary(policy, allow)}\n{impact}\n已经完成的操作不会撤回。\n"
                + ("使用时，相关项目内容和协作所需的规范可能发送给 Agent 服务商。\n"
                   if policy != "none" else "")
                + "确认保存？")
        if not _confirm_policy(form, note):
            return
        try:
            store.set_policy(policy, allow, expected=current.revision)
        except MemberError as error:
            status.Text = str(error)
            return
        except Exception:
            _, text = _refresh_after_change(store, changed, False, "保存结果待核实，请重新打开设置。")
            status.Text = text
            return
        files.Enabled = collaboration.Enabled = save.Enabled = False
        if preset:
            saved.Text = "预设已保存，尚未生效 · " + _policy_summary(policy, allow)
            status.Text = "原有 Agent 不受此限制。请在「Agent 管理」确认启用后核对成员名单。"
            return
        saved.Text = "已保存 · " + _policy_summary(policy, allow)
        success, text = _refresh_after_change(
            store, changed, True, "项目权限已保存，服务已核实。原有对话的单独限制仍保留。")
        status.Text = text
        status.ForeColor = Color.FromArgb(28, 100, 72) if success else Color.FromArgb(152, 61, 26)

    save.Click += apply
    return form


def show_policy(owner, store, changed):
    form = build_policy(store, changed)
    try:
        form.ShowDialog(owner)
    finally:
        form.Dispose()


def build_members(store, *, busy=lambda agent: False, changed=lambda: None):
    import System.Windows.Forms as ui
    from System.Drawing import Color, ContentAlignment, Font, Icon, Size

    form = ui.Form()
    form.SuspendLayout()
    form.Name = "agent_management"
    form.Text = "CoAgent · Agent 管理"
    form.Font = Font("Microsoft YaHei UI", 9.5)
    form.Icon = Icon(str(Path(__file__).with_name("coagent.ico")))
    px = pixel_scale(form)
    screen = ui.Screen.FromPoint(ui.Cursor.Position).WorkingArea
    form.MinimumSize = Size(min(px(720), screen.Width), min(px(505), screen.Height))
    form.ClientSize = Size(min(px(872), screen.Width - px(42)), min(px(610), screen.Height - px(88)))
    form.BackColor = Color.FromArgb(244, 247, 250)
    form.ForeColor = Color.FromArgb(34, 52, 74)
    form.Padding = ui.Padding(px(16), px(12), px(16), px(12))
    form.StartPosition = ui.FormStartPosition.CenterParent
    form.ShowInTaskbar = False
    form.MinimizeBox = False
    layout = ui.TableLayoutPanel()
    layout.Dock = ui.DockStyle.Fill
    layout.ColumnCount = 1
    layout.ColumnStyles.Add(ui.ColumnStyle(ui.SizeType.Percent, 100))
    form.Controls.Add(layout)

    def row(control, height):
        i = layout.RowCount
        layout.RowCount += 1
        layout.RowStyles.Add(ui.RowStyle(ui.SizeType.Absolute if height else ui.SizeType.Percent,
                                       px(height) if height else 100))
        control.Dock = ui.DockStyle.Fill
        layout.Controls.Add(control, 0, i)
        return control

    def bar(*widths):
        panel = ui.TableLayoutPanel()
        panel.ColumnCount = len(widths)
        panel.RowCount = 1
        panel.RowStyles.Add(ui.RowStyle(ui.SizeType.Percent, 100))
        for width in widths:
            panel.ColumnStyles.Add(ui.ColumnStyle(ui.SizeType.Percent, width))
        return row(panel, 48)

    def add(panel, control, text=""):
        control.Dock = ui.DockStyle.Fill
        control.Text = text
        panel.Controls.Add(control, panel.Controls.Count, 0)
        return control

    def select(panel, choices):
        control = add(panel, ui.ComboBox())
        control.DropDownStyle = ui.ComboBoxStyle.DropDownList
        for name in choices:
            control.Items.Add(name)
        control.SelectedIndex = 0
        return control

    header = bar(30, 70)
    pick = select(header, [release.name for release in RELEASES.values()])
    title = add(header, ui.Label(), f"当前项目  {store.project}")
    title.AutoEllipsis = True
    title.UseMnemonic = False
    title.TextAlign = ContentAlignment.MiddleLeft
    grid, populate = make_grid("member_status", px, ("类别", "检查项", "结果"))
    row(grid, 0)
    choices = bar(74, 26)
    message = add(choices, ui.Label())
    message.TextAlign = ContentAlignment.MiddleLeft
    settings = add(choices, ui.Button(), "项目权限控制")
    controls = {}

    def buttons(options):
        panel = bar(*([100 / len(options)] * len(options)))
        for key, label in options:
            button = add(panel, ui.Button(), label)
            button.Name = key
            button.Click += on_click
            controls[key] = button

    def confirm(text):
        return ui.MessageBox.Show(form, text, "核对 Agent 操作", ui.MessageBoxButtons.YesNo,
                                  ui.MessageBoxIcon.Question,
                                  ui.MessageBoxDefaultButton.Button2) == ui.DialogResult.Yes

    events = SimpleQueue()
    timer = ui.Timer()
    timer.Interval = 150
    job = None

    def agent_id():
        return tuple(RELEASES)[pick.SelectedIndex]

    def refresh(sender=None, *_):
        if sender is not None:
            status.ForeColor = form.ForeColor
            status.Text = initial_hint
        agent = agent_id()
        try:
            record = store.details(agent)
            populate(describe(agent, record))
        except Exception:
            record = None
            populate([("当前项目", "无法读取", "请重新核对本机设置。")])
        active = bool(record and record["generation"])
        settings.Enabled = True
        try:
            policy = store.policy()
            message.Text = ("请先核对项目统一权限，原有设置不会自动扩大。" if policy.legacy else
                            ("预设未生效 · " if store.preset_only() else
                             "项目设置 · " if policy.confirmed else "首次启用预选 · ") +
                            _policy_summary(policy.files, policy.collaboration))
        except Exception:
            message.Text = "当前项目权限尚未核实。"
        controls["archive"].Visible = bool(RELEASES[agent].tree)
        controls["choose"].Enabled = controls["archive"].Enabled = not active
        controls["check"].Enabled = bool(record and not active)
        controls["login"].Enabled = bool(record and not active)
        controls["enable"].Enabled = bool(record and record["verified"] and not active)
        controls["disable"].Enabled = active
        controls["logout"].Enabled = bool(record and record["account"])
        controls["forget"].Enabled = bool(record)
        for key in ("finish", "reopen", "cancel"):
            controls[key].Visible = False

    def complete(*_):
        nonlocal job
        try:
            success, text, refresh_service = events.get_nowait()
        except Empty:
            controls["finish"].Visible = controls["reopen"].Visible = job.ready.is_set()
            if job.ready.is_set():
                status.Text = "请在 DeepSeek 官方窗口完成登录。等待程序确认，不会发送问题。"
            return
        timer.Stop()
        job = None
        pick.Enabled = True
        for control in controls.values():
            control.Enabled = True
        if refresh_service:
            success, text = _refresh_after_change(store, changed, success, text)
        refresh()
        status.ForeColor = Color.FromArgb(28, 100, 72) if success else Color.FromArgb(152, 61, 26)
        status.Text = text

    def start(work, text, update=False, *, check_files=False):
        nonlocal job
        request = job = Login()
        pick.Enabled = settings.Enabled = False
        for key, control in controls.items():
            control.Enabled = key in ("cancel", "finish", "reopen")
        controls["cancel"].Visible = True
        status.ForeColor = form.ForeColor
        status.Text = "正在核对，请稍候。登录时请查看厂商窗口并完成授权。"
        timer.Start()

        def run():
            try:
                work(request)
                events.put((True, text, update))
            except MemberError as error:
                events.put((False, str(error), update))
            except Exception as error:
                note = "未能完成操作。请核对文件、系统依赖、磁盘空间与程序状态。"
                if check_files and isinstance(error, OSError):
                    note = _file_check_error(error)
                events.put((False, note, update))

        threading.Thread(target=run, name="CoAgent.Member", daemon=True).start()

    def on_click(sender, _):
        try:
            action(sender.Name)
        except Exception:
            status.Text = "无法完成操作，请重新核对所选程序与工作区。"

    def action(key):
        if job:
            if key in ("cancel", "finish", "reopen"):
                {"cancel": job.stop, "finish": job.finish, "reopen": job.reopen}[key].set()
            return
        if key == "close":
            form.Close()
            return
        if key == "permissions":
            show_policy(form, store, changed)
            refresh()
            return
        agent = agent_id()
        release = RELEASES[agent]
        approval = store.approval(agent)
        row_data = store.details(agent)
        if key == "download":
            if confirm(download_note(agent)):
                os.startfile(release.url)
            return
        if key in ("choose", "archive", "check"):
            current = row_data["command"] if row_data else ""
            selected = current if key == "check" else choose_path(
                form, "file" if key == "archive" else "cli", current)
            if not selected:
                return
            try:
                size = Path(selected).stat().st_size
            except OSError as error:
                status.ForeColor = Color.FromArgb(152, 61, 26)
                status.Text = _file_check_error(error)
                return
            impact = (f"将解包至 {store.root / 'versions'}。" if key == "archive" else "保留原程序位置。")
            if confirm(f"{release.name} {release.version}\n{selected}\n"
                       f"大小 {size / 1e6:.1f} MB。{impact}\n"
                       "核对文件后将在独立环境执行版本查询。程序变化时需要重新登录。继续？"):
                start(lambda req: store.select(agent, selected, package=key == "archive",
                                               stop=req.stop.is_set, busy=busy, approval=approval),
                      "版本已核实。", check_files=True)
        elif key == "login":
            if confirm(f"使用 {release.name} 官方登录。请本人授权，不要填写 API Key。\n"
                       "使用独立目录保存本机登录，可能需要在原客户端重新登录。"
                       "启用后，提问与授权的上下文会发给厂商，消耗账号用量。\n"
                       "登录不会发送问题。现在继续？"):
                start(lambda req: store.login(agent, req, busy=busy, approval=approval),
                      "已确认本次登录，请核对项目权限。")
        elif key == "enable":
            selected = store.policy()
            if selected.legacy:
                show_policy(form, store, changed)
                refresh()
                return
            policy, allow = selected.files, selected.collaboration
            if confirm(enable_note(store, agent, policy, allow)):
                start(lambda req: _enable_member(store, agent, policy, allow, busy, req,
                                                 expected=selected.revision, approval=approval),
                      "授权已记录。返回工作台后，打开共享对话核对本次成员。", True)
        elif key in ("disable", "forget", "logout"):
            note = {"disable": "停用本项目成员，保留程序和登录",
                    "forget": "停用并解除程序关联。不会退出厂商账号或删除历史",
                    "logout": "先停用，再尝试退出本机授权。远端授权需单独核对"}[key]
            if confirm(f"{release.name}\n{note}。\n"
                       "停用后不再发起新操作。已发送的内容无法撤回，正在处理的操作可能完成。继续？"):
                if key == "logout":
                    start(lambda req: store.logout(agent, busy=busy, stop=req.stop.is_set, approval=approval),
                          "已处理本机退出，请在厂商页面核对远端授权。", True)
                else:
                    text = "已停用并解除关联。原程序及历史均保留。" if key == "forget" else "已停用。程序和登录均保留。"
                    start(lambda req: store.disable(agent, forget=key == "forget", busy=busy, approval=approval),
                          text, True)

    def closing(_, event):
        if job:
            event.Cancel = True
            job.stop.set()
            status.Text = "正在结束本次操作，请稍后关闭。"

    buttons([("download", "官方获取"), ("archive", "选择发行包"), ("choose", "选择程序"),
             ("check", "重新检查"), ("login", "官方登录")])
    buttons([("enable", "在此项目启用"), ("disable", "停用"), ("logout", "退出登录"), ("forget", "解除关联")])
    status = row(ui.Label(), 50)
    status.TextAlign = ContentAlignment.MiddleLeft
    initial_hint = "选择一个 Agent，检查程序并用本人账号登录。可随时跳过，继续使用普通文本对话。"
    status.Text = initial_hint
    buttons([("reopen", "重开登录页"), ("finish", "取消并关闭登录"), ("cancel", "停止等待"), ("close", "返回工作台")])
    settings.Name = "permissions"
    settings.Click += on_click
    pick.SelectedIndexChanged += refresh
    timer.Tick += complete
    form.FormClosing += closing
    form.Disposed += lambda *_: timer.Dispose()
    refresh()
    form.ResumeLayout(True)
    return form


def show_members(owner, store, *, busy=lambda agent: False, changed=lambda: None):
    form = build_members(store, busy=busy, changed=changed)
    try:
        form.ShowDialog(owner)
    finally:
        form.Dispose()
