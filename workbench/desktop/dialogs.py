"""Local Windows dialogs. Imported only from the Windows Forms event thread."""
from pathlib import Path
import time
import threading

from System import Action
from System.Drawing import Color, ContentAlignment, Font, FontStyle, Point, Size
from System import Single
import System.Windows.Forms as ui


def dialog(title, width=520, height=300):
    form = ui.Form()
    form.Text = "CoAgent · " + title
    form.StartPosition = ui.FormStartPosition.CenterParent
    form.FormBorderStyle = ui.FormBorderStyle.FixedDialog
    form.MaximizeBox = form.MinimizeBox = form.ShowInTaskbar = False
    form.AutoScaleMode = ui.AutoScaleMode.Font
    form.Font = Font("Microsoft YaHei UI", Single(10))
    form.ClientSize = Size(width, height)
    return form


def control(form, kind, name, text, x, y, width, height):
    item = kind()
    item.Name = name
    item.Location, item.Size = Point(x, y), Size(width, height)
    item.Text = text
    form.Controls.Add(item)
    return item


def choose_close(owner):
    form = dialog("关闭窗口", 530, 205)
    try:
        control(form, ui.Label, "hint", "隐藏后，任务仍会继续，回答倒计时不会暂停。\n"
                "可从系统托盘或再次打开 CoAgent 返回。退出前仍会核对任务和草稿。", 22, 20, 490, 78)
        remember = control(form, ui.CheckBox, "remember", "记住我的选择，可在「窗口与提醒」修改", 22, 98, 490, 30)
        hide = control(form, ui.Button, "hide", "隐藏到托盘", 100, 148, 140, 37)
        leave = control(form, ui.Button, "exit", "请求退出", 250, 148, 128, 37)
        cancel = control(form, ui.Button, "cancel", "取消", 388, 148, 120, 37)
        hide.DialogResult, leave.DialogResult = ui.DialogResult.Yes, ui.DialogResult.No
        cancel.DialogResult = ui.DialogResult.Cancel
        form.AcceptButton, form.CancelButton = hide, cancel
        result = form.ShowDialog(owner)
        choice = {ui.DialogResult.Yes: "hide", ui.DialogResult.No: "exit"}.get(result)
        return choice, bool(remember.Checked)
    finally:
        form.Dispose()


def show_inbox(workspace):
    form = dialog("通知", 590, 435)
    try:
        control(form, ui.Label, "intro", "本次打开后最近 60 条。点击「查看」会先核对最新状态。\n"
                "交给系统不代表已经显示。通知不会延长回答期限。", 18, 14, 552, 52)
        rows = list(workspace.inbox.rows)
        listing = control(form, ui.ListBox, "events", "", 18, 72, 552, 242)
        listing.IntegralHeight = False
        for _, text in rows:
            listing.Items.Add(text)
        if rows:
            listing.SelectedIndex = 0
        else:
            listing.Items.Add("暂无新提醒。工作台打开前的记录请在各对话中查看。")
        note = "部分提醒可能遗漏，请核对各会话。" if workspace.inbox.gap else "关闭此列表不会删除提醒。"
        control(form, ui.Label, "tip", note, 18, 323, 552, 48)
        view = control(form, ui.Button, "view", "查看", 320, 378, 120, 38)
        view.Enabled = bool(rows)
        view.DialogResult = ui.DialogResult.OK
        cancel = control(form, ui.Button, "cancel", "关闭", 450, 378, 120, 38)
        cancel.DialogResult = ui.DialogResult.Cancel
        form.CancelButton = cancel
        workspace.inbox.unread = 0
        workspace.update_badge()
        if form.ShowDialog(workspace.form) == ui.DialogResult.OK and listing.SelectedIndex >= 0:
            return rows[listing.SelectedIndex][0]
    finally:
        form.Dispose()


def show_status(workspace):
    """The displayed snapshot is also the sole source of the optional export."""
    from . import diagnostics
    from .readout import make_grid, pixel_scale

    form = ui.Form()
    cancelled = threading.Event()
    try:
        form.Name, form.Text = "diagnostics", "CoAgent · 运行状态与诊断"
        form.StartPosition = ui.FormStartPosition.CenterParent
        form.ShowInTaskbar = form.MinimizeBox = False
        form.Font = Font("Microsoft YaHei UI", Single(9.5))
        form.Icon = workspace.form.Icon
        form.BackColor = Color.FromArgb(244, 247, 250)
        form.ForeColor = Color.FromArgb(34, 52, 74)
        px = pixel_scale(form)
        area = ui.Screen.FromControl(workspace.form).WorkingArea
        form.MinimumSize = Size(min(px(604), area.Width), min(px(372), area.Height))
        form.ClientSize = Size(min(px(764), area.Width - px(40)), min(px(586), area.Height - px(88)))
        form.Padding = ui.Padding(px(16), px(10), px(16), px(12))
        layout = ui.TableLayoutPanel()
        layout.Dock = ui.DockStyle.Fill
        layout.ColumnCount, layout.RowCount = 5, 4
        for width in (114, 144, 0, 160, 96):
            mode = ui.SizeType.Absolute if width else ui.SizeType.Percent
            layout.ColumnStyles.Add(ui.ColumnStyle(mode, px(width) if width else 100))
        for height in (40, 0, 44, 38):
            mode = ui.SizeType.Absolute if height else ui.SizeType.Percent
            layout.RowStyles.Add(ui.RowStyle(mode, px(height) if height else 100))
        form.Controls.Add(layout)

        def add(item, name, row, column, span=1):
            item.Name = name
            item.Dock = ui.DockStyle.Fill
            item.Margin = ui.Padding(px(4), 0, px(4), 0)
            layout.Controls.Add(item, column, row)
            if span > 1:
                layout.SetColumnSpan(item, span)
            return item

        title = add(ui.Label(), "heading", 0, 0, 3)
        title.TextAlign = ContentAlignment.MiddleLeft
        title.Font = Font(form.Font.FontFamily, Single(13), FontStyle.Bold)
        when = add(ui.Label(), "timestamp", 0, 3, 2)
        when.TextAlign = ContentAlignment.MiddleRight
        when.ForeColor = Color.FromArgb(71, 92, 114)

        grid, populate = make_grid("report", px, diagnostics.REPORT_HEADERS, (100, 170))
        add(grid, "report", 1, 0, 5)
        owner = workspace.session.owner
        preview = getattr(owner, "is_preview", False)
        hint = add(ui.Label(), "hint", 2, 0, 5)
        hint.TextAlign = ContentAlignment.MiddleLeft
        hint.Text = ("隔离预览使用工具样例。导出仅含表格内容，请先核对。" if preview else
                     "工具检查仅核对版本，不验证登录或模型调用。导出仅含表格内容，请先核对。")
        refresh = add(ui.Button(), "refresh", 3, 0)
        refresh.Text = "刷新状态"
        check = add(ui.Button(), "check", 3, 1)
        check.Text = "查看工具样例" if preview else "检查工具版本"
        export = add(ui.Button(), "export", 3, 3)
        export.Text = "导出所示摘要…"
        close = add(ui.Button(), "close", 3, 4)
        close.Text = "关闭"
        close.DialogResult = ui.DialogResult.Cancel
        form.CancelButton = close
        snapshot = ()
        tool_rows = None
        checked_at = ""

        def display(tools=None):
            nonlocal snapshot, tool_rows, checked_at
            now = time.strftime("%H:%M:%S")
            if tools is not None:
                tool_rows = tools
                checked_at = now
            snapshot = diagnostics.status_rows(workspace, tool_rows)
            populate(snapshot)
            if tools:
                grid.FirstDisplayedScrollingRowIndex = len(snapshot) - len(tools)
            online = snapshot[0][2] == "已连接"
            title.Text = ("隔离预览" if preview else "本地服务") + ("已连接" if online else "已断开")
            title.ForeColor = Color.FromArgb(17, 109, 85) if online else Color.FromArgb(175, 52, 48)
            when.Text = f"状态 {now}   ·   工具 {checked_at}" if checked_at else f"状态采集于 {now}"
            export.Text = "导出所示摘要…"

        def inspect(*_):
            if not workspace.diagnosing.acquire(blocking=False):
                ui.MessageBox.Show(form, "上一次检查尚未结束，请稍后再试。", "CoAgent")
                return
            check.Enabled = refresh.Enabled = export.Enabled = False
            check.Text = "正在检查…"

            def worker():
                try:
                    results = diagnostics.inspect_tools(owner.profile, candidates=owner.candidates, cancelled=cancelled)
                except Exception:
                    results = [("工具版本", "检查未完成，请核对安装和启动设置")]
                finally:
                    workspace.diagnosing.release()

                def finish():
                    if not cancelled.is_set() and not form.IsDisposed:
                        display(results)
                        check.Text = "查看工具样例" if preview else "重新检查"
                        check.Enabled = refresh.Enabled = export.Enabled = True
                try:
                    form.BeginInvoke(Action(finish))
                except Exception:
                    pass  # Window closed while the read-only probe was running.
            try:
                threading.Thread(target=worker, daemon=True).start()
            except RuntimeError:
                workspace.diagnosing.release()
                check.Enabled = refresh.Enabled = export.Enabled = True
                check.Text = "查看工具样例" if preview else "检查工具版本"
                ui.MessageBox.Show(form, "未能开始检查，请稍后再试。", "CoAgent")

        def save(*_):
            chooser = ui.SaveFileDialog()
            try:
                chooser.Filter = "文本文件 (*.txt)|*.txt"
                chooser.FileName = "CoAgent-status.txt"
                chooser.RestoreDirectory = True
                if chooser.ShowDialog(form) == ui.DialogResult.OK:
                    diagnostics.export_status(Path(str(chooser.FileName)), snapshot)
                    export.Text = "已导出"
            except Exception:
                ui.MessageBox.Show(form, "无法导出。请另选一个未使用的本地文件名。", "CoAgent")
            finally:
                chooser.Dispose()

        display()
        refresh.Click += lambda *_: display()
        check.Click += inspect
        export.Click += save
        form.ShowDialog(workspace.form)
    finally:
        cancelled.set()
        form.Dispose()
