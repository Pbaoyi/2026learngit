using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class PlannerMap : Control
{
    private sealed class Shape
    {
        internal Coordinate[][] Paths;
        internal RectangleF Bounds;
        internal Color Color;
        internal float Width;
        internal bool Polygon, Dashed;
    }

    private struct Coordinate
    {
        internal double Lon, Lat;
        internal Coordinate(double lon, double lat) { Lon = lon; Lat = lat; }
    }

    private const double LongitudeFactor = .855;
    private static readonly Tuple<string, Coordinate>[] Districts = {
        Tuple.Create("长宁", new Coordinate(121.370, 31.222)), Tuple.Create("静安", new Coordinate(121.443, 31.245)),
        Tuple.Create("黄浦", new Coordinate(121.487, 31.215)), Tuple.Create("徐汇", new Coordinate(121.432, 31.180)),
        Tuple.Create("虹口", new Coordinate(121.494, 31.275)), Tuple.Create("杨浦", new Coordinate(121.562, 31.286)),
        Tuple.Create("浦东", new Coordinate(121.563, 31.213)), Tuple.Create("普陀", new Coordinate(121.385, 31.272))
    };
    private List<Shape> basemap = new List<Shape>();
    private List<Shape> network = new List<Shape>();
    private List<Shape> route = new List<Shape>();
    private Dictionary<string, object>[] pins = new Dictionary<string, object>[0];
    internal Dictionary<string, object>[] Stations = new Dictionary<string, object>[0];
    private Coordinate center = new Coordinate(121.474, 31.235);
    private float scale = 2200;
    private float density = 1;
    private Point? drag;

    internal PlannerMap()
    {
        Name = "RouteMap";
        AccessibleName = "上海地铁路线地图";
        AccessibleDescription = "拖动平移，滚轮缩放，右键选择出发地或目的地。";
        DoubleBuffered = true;
        ResizeRedraw = true;
        TabStop = true;
        BackColor = ColorTranslator.FromHtml("#edf2ea");
    }

    internal Action LoadMap(string directory)
    {
        var baseShapes = new List<Shape>();
        var lineShapes = new List<Shape>();
        var parser = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
        var map = JsonValue.Map(parser.DeserializeObject(File.ReadAllText(Path.Combine(directory, "basemap.json"))));
        foreach (var layer in new[] { "park", "street", "road", "water", "river", "canal" })
        {
            bool polygon = layer == "park" || layer == "water";
            Color color = ColorTranslator.FromHtml(layer == "park" ? "#dce9d7" : layer == "water" ? "#c8dfe3"
                : layer == "river" || layer == "canal" ? "#c4dce1" : "#fffefa");
            foreach (object item in map.Array(layer))
            {
                var paths = polygon ? ((object[])item).Select(Points).ToArray() : new[] { Points(item) };
                if (paths.Any(path => path.Length > 0)) baseShapes.Add(Create(paths, color, layer == "street" ? .65f : 1.15f, polygon));
            }
        }
        var lines = JsonValue.Map(parser.DeserializeObject(File.ReadAllText(Path.Combine(directory, "network.geojson"))));
        foreach (var feature in lines.Array("features").Select(JsonValue.Map))
        {
            var props = JsonValue.Map(feature.Value("properties"));
            var geom = JsonValue.Map(feature.Value("geometry"));
            var color = ColorTranslator.FromHtml(props.Text("color"));
            foreach (var segment in geom.Array("coordinates")) lineShapes.Add(Create(new[] { Points(segment) }, color, 1.7f, false));
        }
        return () => { basemap = baseShapes; network = lineShapes; Invalidate(); };
    }

    internal void ShowRoute(Dictionary<string, object> plan)
    {
        route = new List<Shape>();
        pins = plan == null ? new Dictionary<string, object>[0] : plan.Array("pins").Select(JsonValue.Map).ToArray();
        if (plan != null)
            foreach (var leg in plan.Array("paths").Select(JsonValue.Map))
            {
                var points = Points(leg.Array("geom"));
                if (points.Length < 2) continue;
                bool ride = leg.Text("type") == "ride";
                var color = ride && leg.Text("color").Length > 0 ? ColorTranslator.FromHtml(leg.Text("color")) : Color.FromArgb(48, 87, 84);
                var shape = Create(new[] { points }, color, ride ? 4.5f : 2.4f, false);
                shape.Dashed = !ride;
                route.Add(shape);
            }
        Fit();
    }

    internal void Fit()
    {
        var points = route.SelectMany(shape => shape.Paths).SelectMany(path => path).Concat(pins.Select(Position)).ToArray();
        var box = BoundsOf(points.Length == 0 ? new[] { new Coordinate(121.30, 31.11), new Coordinate(121.66, 31.36) } : points);
        center = new Coordinate(box.X + box.Width / 2.0, box.Y + box.Height / 2.0);
        density = DesktopTheme.Density(this);
        scale = (float)Math.Max(240, Math.Min(18000, Math.Min((Width / density - 88) / Math.Max(.004, box.Width * LongitudeFactor),
            (Height / density - 65) / Math.Max(.004, box.Height))));
        Invalidate();
    }

    internal void Zoom(float factor, Point? anchor = null)
    {
        var point = anchor ?? new Point(Width / 2, Height / 2);
        var before = Geo(point);
        scale = Math.Max(240, Math.Min(88000, scale * factor));
        var after = Geo(point);
        center = new Coordinate(center.Lon + before.Lon - after.Lon, center.Lat + before.Lat - after.Lat);
        Invalidate();
    }

    internal Dictionary<string, object> Pick(Point point)
    {
        foreach (var station in Stations)
        {
            var pixel = Pixel(Position(station));
            if (Math.Abs(pixel.X - point.X) < 7 * density && Math.Abs(pixel.Y - point.Y) < 7 * density) return station;
        }
        var geo = Geo(point);
        return new Dictionary<string, object> { { "name", "地图选点" }, { "lon", geo.Lon }, { "lat", geo.Lat } };
    }

    private PointF Pixel(Coordinate coord) { return new PointF((float)(Width / 2.0 + (coord.Lon - center.Lon) * scale * density * LongitudeFactor), (float)(Height / 2.0 - (coord.Lat - center.Lat) * scale * density)); }
    private Coordinate Geo(Point point) { return new Coordinate(center.Lon + (point.X - Width / 2.0) / (scale * density * LongitudeFactor), center.Lat - (point.Y - Height / 2.0) / (scale * density)); }
    private static Coordinate Position(Dictionary<string, object> place) { return new Coordinate(Convert.ToDouble(place.Value("lon")), Convert.ToDouble(place.Value("lat"))); }
    private static Coordinate[] Points(object value) { return ((object[])value).Cast<object[]>().Select(p => new Coordinate(Convert.ToDouble(p[0]), Convert.ToDouble(p[1]))).ToArray(); }
    private static RectangleF BoundsOf(Coordinate[] points) { return RectangleF.FromLTRB((float)points.Min(p => p.Lon), (float)points.Min(p => p.Lat), (float)points.Max(p => p.Lon), (float)points.Max(p => p.Lat)); }
    private static Shape Create(Coordinate[][] paths, Color color, float width, bool polygon)
    { return new Shape { Paths = paths, Bounds = BoundsOf(paths.SelectMany(path => path).ToArray()), Color = color, Width = width, Polygon = polygon }; }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        density = DesktopTheme.Density(this);
        var topLeft = Geo(new Point(-(int)(25 * density), -(int)(25 * density)));
        var bottomRight = Geo(new Point(Width + (int)(25 * density), Height + (int)(25 * density)));
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        foreach (var shape in basemap.Concat(network))
        {
            if (shape.Bounds.Left > bottomRight.Lon || shape.Bounds.Right < topLeft.Lon || shape.Bounds.Top > topLeft.Lat || shape.Bounds.Bottom < bottomRight.Lat) continue;
            if (shape.Width == .65f && scale < 2100) continue;
            var color = shape.Width == 1.7f ? Color.FromArgb(route.Count > 0 ? 63 : 156, shape.Color) : shape.Color;
            Draw(g, shape, color, shape.Width * density);
        }
        if (scale > 1250 && scale < 9000)
            foreach (var district in Districts)
            {
                var pixel = Pixel(district.Item2);
                TextRenderer.DrawText(g, district.Item1, Font, Point.Round(pixel), DesktopTheme.Muted, TextFormatFlags.NoPrefix);
            }
        if (scale > 1700)
            using (var dot = new SolidBrush(Color.FromArgb(129, 86, 122, 107)))
            foreach (var station in Stations)
            {
                var pixel = Pixel(Position(station));
                if (ClientRectangle.Contains(Point.Round(pixel))) g.FillEllipse(dot, pixel.X - 1.65f * density, pixel.Y - 1.65f * density, 3.3f * density, 3.3f * density);
            }
        foreach (var shape in route) Draw(g, shape, Color.White, (shape.Width + 3) * density, true);
        foreach (var shape in route) Draw(g, shape, shape.Color, shape.Width * density);
        for (int i = 0; i < pins.Length; i++)
        {
            var pin = pins[i];
            var pt = Pixel(Position(pin));
            if (!ClientRectangle.Contains(Point.Round(pt))) continue;
            using (var brush = new SolidBrush(i == 0 ? DesktopTheme.Green : i == pins.Length - 1 ? Color.IndianRed : Color.DarkGoldenrod))
            {
                g.FillEllipse(Brushes.White, pt.X - 6.5f * density, pt.Y - 6.5f * density, 13 * density, 13 * density);
                g.FillEllipse(brush, pt.X - 4.5f * density, pt.Y - 4.5f * density, 9 * density, 9 * density);
            }
            DrawCaption(g, pin.Text("name"), (int)(pt.X + 8 * density), (int)(pt.Y - 11 * density), DesktopTheme.Ink);
        }
        DrawCaption(g, "© OpenStreetMap 贡献者", (int)(8 * density), Height - (int)(26 * density), DesktopTheme.Muted);
        double visibleMeters = 70 / scale * 111000;
        double step = Math.Pow(10, Math.Floor(Math.Log10(visibleMeters)));
        double meters = Math.Floor(visibleMeters / step) * step;
        int end = Width - (int)(12 * density), y = Height - (int)(9 * density);
        int start = end - (int)(meters * scale * density / 111000);
        using (var pen = new Pen(DesktopTheme.Muted, density))
        {
            g.DrawLine(pen, start, y, end, y);
            g.DrawLine(pen, start, y, start, y - 3 * density);
            g.DrawLine(pen, end, y, end, y - 3 * density);
        }
        DrawCaption(g, meters >= 1000 ? (meters / 1000).ToString("0.#") + " km" : meters.ToString("0") + " m", start, y - (int)(20 * density), DesktopTheme.Muted);
    }

    private void DrawCaption(Graphics g, string text, int x, int y, Color color)
    {
        var size = TextRenderer.MeasureText(g, text, Font);
        x = Math.Max(0, Math.Min(Width - size.Width - 2, x));
        var box = new Rectangle(x, y, size.Width, size.Height);
        DesktopTheme.DrawSurface(g, box, 4 * density, Color.FromArgb(226, 255, 255, 255), Color.Transparent);
        TextRenderer.DrawText(g, text, Font, box, color, TextFormatFlags.NoPrefix | TextFormatFlags.VerticalCenter);
    }

    private void Draw(Graphics g, Shape shape, Color color, float width, bool outline = false)
    {
        if (shape.Polygon)
        {
            using (var path = new GraphicsPath(FillMode.Alternate))
            using (var brush = new SolidBrush(color))
            {
                foreach (var line in shape.Paths.Where(p => p.Length >= 3)) path.AddPolygon(line.Select(Pixel).ToArray());
                g.FillPath(brush, path);
            }
            return;
        }
        using (var pen = new Pen(color, width) { LineJoin = LineJoin.Round })
        {
            if (shape.Dashed && !outline) pen.DashStyle = DashStyle.Dash;
            foreach (var line in shape.Paths.Where(p => p.Length >= 2)) g.DrawLines(pen, line.Select(Pixel).ToArray());
        }
    }

    protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); Focus(); if (e.Button == MouseButtons.Left) { Capture = true; drag = e.Location; } }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (!drag.HasValue) return;
        center.Lon -= (e.X - drag.Value.X) / (scale * density * LongitudeFactor);
        center.Lat += (e.Y - drag.Value.Y) / (scale * density);
        drag = e.Location;
        Invalidate();
    }
    protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); drag = null; Capture = false; }
    protected override void OnMouseWheel(MouseEventArgs e) { base.OnMouseWheel(e); Zoom(e.Delta > 0 ? 1.23f : 1 / 1.23f, e.Location); }
}
