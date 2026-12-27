using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal static class DesktopTheme
{
    internal static readonly Color Ink = ColorTranslator.FromHtml("#18332a");
    internal static readonly Color Green = ColorTranslator.FromHtml("#17684f");
    internal static readonly Color Muted = ColorTranslator.FromHtml("#4d6559");
    internal static readonly Color Paper = ColorTranslator.FromHtml("#f2f6f2");
    internal static readonly Color Line = ColorTranslator.FromHtml("#d7e4db");
    internal static readonly Color Mist = ColorTranslator.FromHtml("#edf5ef");
    internal static readonly Color Selected = ColorTranslator.FromHtml("#e1f1e7");

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr window);

    internal static float Density(Control control)
    {
        if (control.IsHandleCreated)
        {
            try { uint dpi = GetDpiForWindow(control.Handle); if (dpi > 0) return dpi / 96f; }
            catch (EntryPointNotFoundException) { }
        }
        return 1;
    }

    internal static int Px(Control control, float value) { return (int)Math.Round(value * Density(control)); }

    internal static GraphicsPath Rounded(RectangleF rect, float radius)
    {
        var path = new GraphicsPath();
        float diameter = Math.Min(radius * 2, Math.Min(rect.Width, rect.Height));
        if (diameter <= 0) return path;
        path.AddArc(rect.X, rect.Y, diameter, diameter, 180, 90);
        path.AddArc(rect.Right - diameter, rect.Y, diameter, diameter, 270, 90);
        path.AddArc(rect.Right - diameter, rect.Bottom - diameter, diameter, diameter, 0, 90);
        path.AddArc(rect.X, rect.Bottom - diameter, diameter, diameter, 90, 90);
        path.CloseFigure();
        return path;
    }

    internal static void DrawSurface(Graphics g, RectangleF rect, float radius, Color fill, Color border, float stroke = 1)
    {
        if (rect.Width < 2 || rect.Height < 2) return;
        var smoothing = g.SmoothingMode;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        using (var path = Rounded(rect, radius))
        using (var brush = new SolidBrush(fill))
        using (var pen = new Pen(border, stroke))
        {
            g.FillPath(brush, path);
            if (border.A != 0) g.DrawPath(pen, path);
        }
        g.SmoothingMode = smoothing;
    }
}

internal sealed class SurfacePanel : Panel
{
    internal SurfacePanel() { DoubleBuffered = true; ResizeRedraw = true; BackColor = DesktopTheme.Paper; }
    protected override void OnPaintBackground(PaintEventArgs e)
    {
        base.OnPaintBackground(e);
        float d = DesktopTheme.Density(this);
        DesktopTheme.DrawSurface(e.Graphics, new RectangleF(d / 2, d / 2, Width - d, Height - d), 13 * d,
            Color.White, DesktopTheme.Line, d);
    }
}

internal sealed class BrandMark : Control
{
    internal BrandMark() { DoubleBuffered = true; ResizeRedraw = true; }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        float unit = Math.Min(Width, Height) / 36f;
        DesktopTheme.DrawSurface(g, new RectangleF(0, 0, Width, Height), 9 * unit, DesktopTheme.Green, Color.Transparent);
        DesktopTheme.DrawSurface(g, new RectangleF(10 * unit, 8 * unit, 16 * unit, 17 * unit), 4 * unit, Color.Transparent, Color.White, 1.5f * unit);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        using (var pen = new Pen(Color.White, 1.5f * unit))
        {
            g.DrawLine(pen, 11 * unit, 16 * unit, 25 * unit, 16 * unit);
            g.DrawLine(pen, 14 * unit, 25 * unit, 12 * unit, 29 * unit);
            g.DrawLine(pen, 22 * unit, 25 * unit, 24 * unit, 29 * unit);
        }
        g.FillEllipse(Brushes.White, 13 * unit, 19 * unit, 2 * unit, 2 * unit);
        g.FillEllipse(Brushes.White, 21 * unit, 19 * unit, 2 * unit, 2 * unit);
    }
}

internal sealed class PlannerButton : Button
{
    private readonly bool primary;
    private bool hover, pressed, selected;
    internal bool Selected
    {
        get { return selected; }
        set { if (selected != value) { selected = value; Invalidate(); } }
    }

    internal PlannerButton(string text, bool primary = false)
    {
        this.primary = primary;
        Text = text;
        FlatStyle = FlatStyle.Flat;
        FlatAppearance.BorderSize = 0;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Padding = new Padding(8, 2, 8, 2);
        MinimumSize = new Size(0, primary ? 38 : 32);
        Margin = new Padding(0, 0, 7, 3);
        UseVisualStyleBackColor = false;
        SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        float d = DesktopTheme.Density(this);
        e.Graphics.Clear(Parent == null ? DesktopTheme.Paper : Parent.BackColor);
        var color = !Enabled ? DesktopTheme.Paper : primary ? (hover || pressed ? Color.FromArgb(16, 80, 60) : DesktopTheme.Green)
            : selected || pressed ? DesktopTheme.Selected : hover ? DesktopTheme.Mist : Color.White;
        var border = primary && Enabled ? color : selected ? Color.FromArgb(153, 191, 170) : DesktopTheme.Line;
        DesktopTheme.DrawSurface(e.Graphics, new RectangleF(d / 2, d / 2, Width - d, Height - d), 7 * d, color, border, d);
        TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, !Enabled ? Color.FromArgb(108, 124, 114) : primary ? Color.White : DesktopTheme.Ink,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis);
        if (Focused && ShowFocusCues)
        {
            var focus = ClientRectangle;
            focus.Inflate(-(int)(4 * d), -(int)(4 * d));
            ControlPaint.DrawFocusRectangle(e.Graphics, focus, primary ? Color.White : DesktopTheme.Green, color);
        }
    }

    protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
    protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = pressed = false; Invalidate(); }
    protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); pressed = true; Invalidate(); }
    protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); pressed = false; Invalidate(); }
}

internal sealed class SectionTabs : UserControl
{
    private readonly TableLayoutPanel tabBar = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 1 };
    private readonly Panel body = new Panel { Dock = DockStyle.Fill, BackColor = Color.White };
    private readonly List<PlannerButton> buttons = new List<PlannerButton>();
    private readonly List<Control> pages = new List<Control>();
    private int selected = -1;
    internal event EventHandler SelectedIndexChanged;

    internal SectionTabs()
    {
        Dock = DockStyle.Fill;
        Margin = Padding.Empty;
        BackColor = Color.White;
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 2, ColumnCount = 1, Margin = Padding.Empty };
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 39));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        tabBar.Margin = Padding.Empty;
        body.Margin = Padding.Empty;
        layout.Controls.Add(tabBar, 0, 0);
        layout.Controls.Add(body, 0, 1);
        Controls.Add(layout);
    }

    internal int SelectedIndex
    {
        get { return selected; }
        set
        {
            if (selected == value || value < 0 || value >= pages.Count) return;
            selected = value;
            for (int i = 0; i < pages.Count; i++) { buttons[i].Selected = i == selected; pages[i].Visible = i == selected; }
            if (SelectedIndexChanged != null) SelectedIndexChanged(this, EventArgs.Empty);
        }
    }

    internal void Add(string title, Control page)
    {
        int index = pages.Count;
        pages.Add(page);
        page.Visible = false;
        body.Controls.Add(page);
        var button = new PlannerButton(title) { Dock = DockStyle.Fill, AutoSize = false, Margin = new Padding(0, 0, 6, 6) };
        button.Click += (sender, args) => SelectedIndex = index;
        buttons.Add(button);
        tabBar.ColumnCount = pages.Count;
        tabBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 1));
        tabBar.Controls.Add(button, index, 0);
        if (index == 0) SelectedIndex = 0;
    }
}
