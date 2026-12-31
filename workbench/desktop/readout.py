"""Window layout and read-only tables for the native desktop UI."""


def fit_startup_window(form, area=None):
    """Place the scaled outer frame once, before Show, including its restore bounds."""
    from System.Drawing import Size
    from System.Windows.Forms import Cursor, FormStartPosition, FormWindowState, Screen

    if area is None:
        area = Screen.FromPoint(Cursor.Position).WorkingArea
    size, minimum = form.Size, form.MinimumSize
    width, height = min(size.Width, area.Width), min(size.Height, area.Height)
    form.MinimumSize = Size(min(minimum.Width, area.Width), min(minimum.Height, area.Height))
    form.StartPosition = FormStartPosition.Manual
    form.SetBounds(area.X + (area.Width - width) // 2, area.Y + (area.Height - height) // 2,
                   width, height)
    if width < size.Width or height < size.Height:
        form.WindowState = FormWindowState.Maximized


def pixel_scale(form):
    import System.Windows.Forms as ui

    # One scale for the whole window. Nested TabPages must not auto-scale
    # controls again after we have measured their font in device pixels.
    form.AutoScaleMode = getattr(ui.AutoScaleMode, "None")
    graphics = form.CreateGraphics()
    try:
        scale = max(1.0, graphics.DpiX / 96.0)
    finally:
        graphics.Dispose()

    def px(n):
        return round(n * scale)

    return px


def make_grid(control_name, px, headers, widths=(98, 139)):
    import System.Windows.Forms as ui
    from System import Array, Object
    from System.Drawing import Color, RectangleF, SolidBrush

    grid = ui.DataGridView()
    grid.Name = control_name
    grid.Dock = ui.DockStyle.Fill
    grid.ReadOnly = True
    grid.RowHeadersVisible = grid.AllowUserToAddRows = grid.AllowUserToDeleteRows = False
    grid.AllowUserToResizeRows = grid.MultiSelect = False
    grid.BackgroundColor = Color.White
    grid.BorderStyle = getattr(ui.BorderStyle, "None")
    grid.CellBorderStyle = ui.DataGridViewCellBorderStyle.SingleHorizontal
    grid.GridColor = Color.FromArgb(222, 229, 237)
    grid.EnableHeadersVisualStyles = False
    grid.ColumnHeadersDefaultCellStyle.BackColor = Color.FromArgb(231, 239, 248)
    grid.ColumnHeadersDefaultCellStyle.ForeColor = Color.FromArgb(30, 59, 91)
    grid.ColumnHeadersHeightSizeMode = ui.DataGridViewColumnHeadersHeightSizeMode.AutoSize
    grid.AlternatingRowsDefaultCellStyle.BackColor = Color.FromArgb(247, 249, 252)
    grid.DefaultCellStyle.Padding = ui.Padding(px(7), px(6), px(7), px(6))
    grid.ColumnHeadersDefaultCellStyle.Padding = ui.Padding(px(7), px(6), px(7), px(6))
    grid.DefaultCellStyle.WrapMode = getattr(ui.DataGridViewTriState, "True")
    grid.DefaultCellStyle.SelectionBackColor = Color.FromArgb(220, 236, 254)
    grid.DefaultCellStyle.SelectionForeColor = Color.FromArgb(16, 48, 86)
    grid.AutoSizeRowsMode = ui.DataGridViewAutoSizeRowsMode.AllCellsExceptHeaders
    grid.ClipboardCopyMode = ui.DataGridViewClipboardCopyMode.EnableWithoutHeaderText
    for key, name, width in zip(("area", "option", "value"), headers, (*widths, 0), strict=True):
        col = ui.DataGridViewTextBoxColumn()
        col.Name, col.HeaderText = key, name
        col.SortMode = ui.DataGridViewColumnSortMode.NotSortable
        if width:
            col.Width = px(width)
        else:
            col.AutoSizeMode = ui.DataGridViewAutoSizeColumnMode.Fill
            col.MinimumWidth = px(180)
        grid.Columns.Add(col)

    # WinForms' default text renderer clips unbroken paths even with WrapMode.
    # Measure and draw only overflowing values with the same wrapping rules.
    # Keep the underlying value intact for Ctrl+C and assistive technology.
    wrapped = set()
    inset = px(10)

    def fit_paths(*_):
        if not grid.Visible or not grid.IsHandleCreated or grid.Disposing:
            return
        width = max(1, grid.Columns[2].Width - 2 * inset)
        wrapped.clear()
        graphics = grid.CreateGraphics()
        try:
            for row in grid.Rows:
                value = str(row.Cells[2].Value)
                if ui.TextRenderer.MeasureText(value, grid.Font).Width > width:
                    wrapped.add(row.Index)
                    height = graphics.MeasureString(value, grid.Font, width).Height
                    row.MinimumHeight = int(height) + px(15)
                else:
                    row.MinimumHeight = grid.Font.Height + px(14)
        finally:
            graphics.Dispose()

    def draw_path(_, event):
        if event.ColumnIndex != 2 or event.RowIndex not in wrapped:
            return
        event.PaintBackground(event.ClipBounds, True)
        event.Paint(event.ClipBounds, ui.DataGridViewPaintParts.Border | ui.DataGridViewPaintParts.Focus)
        rect = event.CellBounds
        area = RectangleF(rect.X + inset, rect.Y + px(6), rect.Width - 2 * inset, rect.Height - px(12))
        selected = event.State & ui.DataGridViewElementStates.Selected
        brush = SolidBrush(event.CellStyle.SelectionForeColor if selected else event.CellStyle.ForeColor)
        try:
            event.Graphics.DrawString(str(event.Value), grid.Font, brush, area)
        finally:
            brush.Dispose()
        event.Handled = True

    grid.CellPainting += draw_path
    grid.ColumnWidthChanged += fit_paths
    grid.VisibleChanged += fit_paths

    def populate(rows):
        wrapped.clear()
        grid.Rows.Clear()
        for row in rows:
            index = grid.Rows.Add(Array[Object](row))
            grid.Rows[index].Cells[2].ToolTipText = row[2]
        fit_paths()
        grid.ClearSelection()

    return grid, populate
