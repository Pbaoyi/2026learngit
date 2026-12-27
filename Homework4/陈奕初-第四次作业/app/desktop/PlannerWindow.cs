using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class PlannerWindow : Form
{
    private static readonly Color Ink = DesktopTheme.Ink;
    private static readonly Color Green = DesktopTheme.Green;
    private static readonly Color Paper = DesktopTheme.Paper;
    private readonly PlannerEngine engine = new PlannerEngine();
    private readonly ModelClient model = new ModelClient();
    private readonly SectionTabs tabs = new SectionTabs();
    private readonly FlowLayoutPanel manual = Flow(), ai = Flow();
    private readonly TextBox from = new TextBox { Width = 219, Text = "徐家汇", AccessibleName = "出发地" };
    private readonly TextBox to = new TextBox { Width = 219, Text = "陆家嘴", AccessibleName = "目的地" };
    private readonly DateTimePicker depart = DateField(), arrive = DateField(true);
    private readonly TableLayoutPanel modes = new TableLayoutPanel { Width = 310, Height = 78, ColumnCount = 2, RowCount = 2, AccessibleName = "出行模式" };
    private readonly Label modeHint = Note("");
    private readonly FlowLayoutPanel tourControls = Flow(false), preferences = Flow(false);
    private readonly Dictionary<string, TrackBar> sliders = new Dictionary<string, TrackBar>();
    private readonly NumericUpDown budget = Number("额外时间上限", 180, 70), tourStay = Number("顺路游玩分钟", 180);
    private readonly NumericUpDown destinationStay = Number("目的地游玩分钟", 180), wait = Number("单次候车上限", 180, 45);
    private readonly NumericUpDown transfer = Number("单次换乘步行偏好距离", 2500), walk = Number("全程步行偏好距离", 15000);
    private readonly CheckBox limitWait = new CheckBox { Text = "限制", AutoSize = true, AccessibleName = "启用单次候车上限" };
    private readonly CheckBox limitTransfer = new CheckBox { Text = "偏好", AutoSize = true, AccessibleName = "启用单次换乘步行偏好距离" };
    private readonly CheckBox limitWalk = new CheckBox { Text = "偏好", AutoSize = true, AccessibleName = "启用全程步行偏好距离" };
    private readonly DataGridView waypoints = new DataGridView { Width = 304, Height = 94, RowHeadersVisible = false, Visible = false,
        SelectionMode = DataGridViewSelectionMode.FullRowSelect, MultiSelect = false, AllowUserToAddRows = false,
        AllowUserToResizeRows = false, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, BackgroundColor = Color.White,
        BorderStyle = BorderStyle.None, CellBorderStyle = DataGridViewCellBorderStyle.SingleHorizontal, EnableHeadersVisualStyles = false };
    private readonly TextBox intent = new TextBox { Width = 303, Height = 110, Multiline = true, MaxLength = 800,
        ScrollBars = ScrollBars.Vertical, AccessibleName = "出行指令" };
    private readonly RadioButton online = new RadioButton { Text = "在线模型", AutoSize = true };
    private readonly RadioButton offline = new RadioButton { Text = "离线规划", AutoSize = true, Checked = true };
    private readonly CheckBox reuse = new CheckBox { Text = "沿用上一次 AI 行程", AutoSize = true, Enabled = false };
    private readonly Label modelStatus = Note("正在读取模型配置…"), aiSummary = Note("");
    private readonly Button retry = ButtonOf("用同一指令离线生成"), editAi = ButtonOf("在手动规划中微调");
    private readonly Button explore = ButtonOf("搜索顺路景点"), explain = ButtonOf("解释方案"), setup = ButtonOf("模型接入");
    private readonly Label status = Note("正在读取上海地铁与 OSM 步行路网…", 900);
    private readonly PlannerMap map = new PlannerMap { Dock = DockStyle.Fill };
    private readonly SectionTabs results = new SectionTabs();
    private readonly ListBox routes = PlanList("路线方案"), tours = PlanList("顺路景点");
    private readonly RichTextBox detail = new RichTextBox { Dock = DockStyle.Fill, BorderStyle = BorderStyle.None,
        BackColor = Color.White, ReadOnly = true, AccessibleName = "行程明细" };
    private Dictionary<string, object>[] modeData;
    private Dictionary<string, object> activeQuery;
    private Dictionary<string, object> aiQuery;
    private bool busy, ready, updating, aiModeChosen;
    private int reviewedBase = -1;
    private int selectedMode;

    internal PlannerWindow()
    {
        SuspendLayout();
        Text = "上海公共交通出行规划";
        Font = new Font("Microsoft YaHei UI", 9.5f);
        BackColor = Paper;
        ForeColor = Ink;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(1240, 770);
        MinimumSize = new Size(910, 580);

        var shell = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16, 9, 16, 6), ColumnCount = 1, RowCount = 3 };
        shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
        shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
        Controls.Add(shell);
        var heading = new Label { Text = "上海公共交通出行规划", Font = new Font(Font.FontFamily, 18, FontStyle.Bold),
            AutoSize = true, ForeColor = Ink, Margin = new Padding(0, 4, 0, 0) };
        var top = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0, 3, 0, 8) };
        top.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        top.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        var badge = new BrandMark { Size = new Size(36, 36), Margin = new Padding(0, 0, 10, 0) };
        top.Controls.Add(Row(badge, heading), 0, 0);
        var local = new Label { Text = "●  上海离线数据", ForeColor = Green, AutoSize = true, Margin = new Padding(0, 8, 13, 0) };
        top.Controls.Add(Row(local, setup), 1, 0);
        shell.Controls.Add(top, 0, 0);
        status.Dock = DockStyle.Fill;
        status.AutoEllipsis = true;
        status.Margin = new Padding(2, 5, 0, 0);
        shell.Controls.Add(status, 0, 2);

        var columns = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = Padding.Empty };
        columns.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 350));
        columns.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        shell.Controls.Add(columns, 0, 1);
        columns.Controls.Add(Frame(tabs, new Padding(13)), 0, 0);
        tabs.AccessibleName = "规划方式";
        tabs.Add("手动规划", manual);
        tabs.Add("AI 智能规划", ai);
        BuildManual();
        BuildAi();

        var workspace = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2, Margin = new Padding(12, 0, 0, 0) };
        workspace.RowStyles.Add(new RowStyle(SizeType.Percent, 53));
        workspace.RowStyles.Add(new RowStyle(SizeType.Percent, 47));
        columns.Controls.Add(workspace, 1, 0);
        var fit = ButtonOf("定位路线");
        var plus = ButtonOf("放大");
        var minus = ButtonOf("缩小");
        fit.Click += (s, e) => map.Fit();
        plus.Click += (s, e) => map.Zoom(1.3f);
        minus.Click += (s, e) => map.Zoom(1 / 1.3f);
        var mapToolbar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = Padding.Empty, BackColor = Color.White };
        mapToolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        mapToolbar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        mapToolbar.Controls.Add(TitleOf("路线地图"), 0, 0);
        mapToolbar.Controls.Add(Row(fit, plus, minus), 1, 0);
        var mapFrame = Frame(Stack(mapToolbar, map, Note("实线 地铁   ·   虚线 步行   ·   右键选点", 350), 39, 23), new Padding(12, 11, 12, 6));
        mapFrame.Margin = new Padding(0, 0, 0, 10);
        workspace.Controls.Add(mapFrame, 0, 0);
        var resultColumns = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = Padding.Empty };
        resultColumns.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 54));
        resultColumns.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 46));
        var optionsFrame = Frame(Stack(null, results, Row(explore), 0, 35), new Padding(10));
        optionsFrame.Margin = new Padding(0, 0, 10, 0);
        resultColumns.Controls.Add(optionsFrame, 0, 0);
        var detailFrame = Frame(Stack(TitleOf("行程明细"), detail, Row(explain), 39, 35), new Padding(13, 10, 11, 10));
        resultColumns.Controls.Add(detailFrame, 1, 0);
        workspace.Controls.Add(resultColumns, 0, 1);
        results.AccessibleName = "方案类型";
        results.Add("路线方案", routes);
        results.Add("顺路景点", tours);

        routes.SelectedIndexChanged += (s, e) => { if (!updating && results.SelectedIndex == 0) ShowSelection(routes); };
        tours.SelectedIndexChanged += (s, e) => { if (!updating && results.SelectedIndex == 1) ShowSelection(tours); };
        results.SelectedIndexChanged += (s, e) => { if (!updating) ShowSelection(results.SelectedIndex == 0 ? routes : tours); };
        explore.Click += async (s, e) => await Work("正在核对景点、步行和地铁班次…", () => LoadTours(true));
        explain.Click += async (s, e) => await Work("正在解释方案…", async () => {
            bool detour = results.SelectedIndex == 1;
            bool withModel = online.Checked && activeQuery != null && activeQuery.Text("modelName") != "";
            var explanation = await Ask("explain", new { index = routes.SelectedIndex, detour = detour ? (int?)tours.SelectedIndex : null, useOnline = withModel });
            detail.AppendText("\n\n" + Convert.ToString(explanation));
            SetStatus("方案解释已加入行程明细。");
        });
        setup.Click += async (s, e) => await Work("正在读取模型配置…", ConfigureModel);
        map.MouseUp += (s, e) => { if (e.Button == MouseButtons.Right && ready) MapMenu(e.Location); };
        Shown += async (s, e) => { FitWindowToScreen(); await Initialize(); };
        FormClosed += (s, e) => { engine.Dispose(); model.Dispose(); };
        UpdateEnabled();
        ResumeLayout(true);
    }

    private void BuildManual()
    {
        var searchFrom = new PlannerButton("搜索") { AutoSize = false, Size = new Size(64, 32) };
        var searchTo = new PlannerButton("搜索") { AutoSize = false, Size = new Size(64, 32) };
        searchFrom.AccessibleName = "搜索出发地";
        searchTo.AccessibleName = "搜索目的地";
        searchFrom.Click += async (s, e) => await PickPlace(from);
        searchTo.Click += async (s, e) => await PickPlace(to);
        var swap = ButtonOf("交换起终点");
        var add = ButtonOf("添加途经地");
        var remove = ButtonOf("删除途经地");
        remove.Visible = false;
        swap.Click += (s, e) => { var name = from.Text; var tag = from.Tag; from.Text = to.Text; from.Tag = to.Tag; to.Text = name; to.Tag = tag; };
        add.Click += async (s, e) => {
            if (waypoints.Rows.Count >= 8) { SetStatus("每趟行程最多支持 8 个途经地。"); return; }
            var place = await SearchPlace("");
            if (place != null) AddVia(place, modeData[selectedMode].Text("id") == "tour" ? place.Int("recommendedVisitMin") : 0);
        };
        remove.Click += (s, e) => { if (waypoints.CurrentRow != null) waypoints.Rows.Remove(waypoints.CurrentRow); };
        Action updateWaypoints = () => { waypoints.Visible = remove.Visible = waypoints.Rows.Count > 0; };
        waypoints.RowsAdded += (s, e) => updateWaypoints();
        waypoints.RowsRemoved += (s, e) => updateWaypoints();
        waypoints.GridColor = DesktopTheme.Line;
        waypoints.ColumnHeadersDefaultCellStyle.BackColor = DesktopTheme.Mist;
        waypoints.ColumnHeadersDefaultCellStyle.ForeColor = Ink;
        waypoints.DefaultCellStyle.SelectionBackColor = DesktopTheme.Selected;
        waypoints.DefaultCellStyle.SelectionForeColor = Ink;
        waypoints.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "途经地", ReadOnly = true, FillWeight = 67 });
        waypoints.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "停留（分）", FillWeight = 33 });

        var plan = MainAction("规划路线");
        var pref = ButtonOf("自定义偏好和时间限制");
        plan.Click += async (s, e) => await Work("正在计算路线…", async () => await ShowTrip(await Ask("manual", ManualQuery())));
        preferences.Visible = false;
        pref.Click += (s, e) => preferences.Visible = !preferences.Visible;
        modes.Margin = Padding.Empty;
        modes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        modes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        modes.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        modes.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        ConfigureSubflow(tourControls);
        ConfigureSubflow(preferences);
        tourControls.Controls.AddRange(new Control[] { Row(Note("额外时间上限（分）", 165), budget), Row(Note("顺路游玩（分）", 165), tourStay), Note("顺路游玩填 0 时按景点建议。") });
        manual.Controls.AddRange(new Control[] { TitleOf("规划行程"), Note("出发地"), Row(InputFrame(from, 228, 32), searchFrom), Note("目的地"), Row(InputFrame(to, 228, 32), searchTo),
            Row(swap, add, remove), waypoints, Row(Note("目的地游玩（分）", 165), destinationStay),
            Note("出发时间"), depart, Note("出行模式"), modes, modeHint, tourControls, plan, pref, preferences });
    }

    private void BuildAi()
    {
        online.CheckedChanged += (s, e) => { if (!updating) aiModeChosen = true; };
        var generate = MainAction("生成路线");
        generate.Click += async (s, e) => await Generate(online.Checked);
        retry.Visible = false;
        retry.Click += async (s, e) => { offline.Checked = true; await Generate(false); };
        editAi.Visible = false;
        editAi.Click += (s, e) => LoadManual(aiQuery);
        var tripExample = ButtonOf("跨站游览示例");
        var careExample = ButtonOf("无障碍示例");
        tripExample.Click += (s, e) => intent.Text = "明天09:30从豫园去上海火车站，旅游模式。时间冗余度高，沿途景点随你安排。";
        careExample.Click += (s, e) => intent.Text = "明天09:30从徐家汇到陆家嘴，要用轮椅，尽量少走路。";
        ai.Controls.AddRange(new Control[] { TitleOf("用一句话规划行程"), InputFrame(intent, 304, 116), Row(tripExample, careExample), Row(offline, online),
            modelStatus, Note("在线解析会发送指令及匹配的地点名称，路线由本机计算。"), reuse, generate, retry, aiSummary, editAi });
    }

    private async Task Initialize()
    {
        await Work("正在读取上海地铁与 OSM 步行路网…", async () => {
            await Task.Run(() => engine.Start());
            var data = JsonValue.Map(await Ask("init", null));
            map.Stations = data.Array("stations").Select(JsonValue.Map).ToArray();
            var applyMap = await Task.Run(() => map.LoadMap(engine.DataDirectory));
            applyMap();
            map.Fit();
            modeData = data.Array("modes").Select(JsonValue.Map).ToArray();
            for (int i = 0; i < modeData.Length; i++)
            {
                int index = i;
                int gap = DesktopTheme.Px(this, 6);
                var choice = new PlannerButton(modeData[i].Text("name")) { Dock = DockStyle.Fill, AutoSize = false, MinimumSize = Size.Empty, Margin = new Padding(0, 0, gap, gap) };
                choice.Click += (s, e) => SetMode(index);
                modes.Controls.Add(choice, i % 2, i / 2);
            }
            foreach (var def in data.Array("sliders").Select(JsonValue.Map))
            {
                var slider = new TrackBar { Width = 296, Height = 30, Maximum = 100, TickStyle = TickStyle.None, SmallChange = 1,
                    LargeChange = 10, AccessibleName = def.Text("name"), AutoSize = false };
                var title = Note("");
                Action label = () => title.Text = def.Text("name") + "  " + slider.Value;
                slider.ValueChanged += (s, e) => label();
                label();
                var density = DesktopTheme.Density(this);
                title.Scale(new SizeF(density, density));
                slider.Scale(new SizeF(density, density));
                sliders[def.Text("key")] = slider;
                preferences.Controls.Add(title);
                preferences.Controls.Add(slider);
            }
            preferences.Controls.AddRange(new Control[] { Note("最晚到达（勾选启用）"), arrive,
                Row(limitWait, Note("单次候车（分）", 156), wait), Row(limitTransfer, Note("单次换乘步行（米）", 156), transfer),
                Row(limitWalk, Note("全程步行（米）", 156), walk) });
            SetMode(1);
            depart.Value = DateTime.ParseExact(data.Text("today") + " 09:30", "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);
            arrive.Value = depart.Value.AddHours(1);
            arrive.Checked = false;
            RefreshModel();
            ready = true;
            await ShowTrip(await Ask("manual", ManualQuery()));
        });
    }

    private async Task Generate(bool useOnline)
    {
        string instruction = intent.Text.Trim();
        if (instruction.Length == 0) { SetStatus("请填写出行指令。"); return; }
        retry.Visible = false;
        await Work(useOnline ? "正在连接在线模型…" : "正在离线解析指令…", async () => {
            try
            {
                var name = useOnline ? RefreshModel() : "";
                if (useOnline && name.Length == 0) throw new InvalidOperationException("在线模型尚未配置。请在「模型接入」查看。");
                var response = JsonValue.Map(await Ask("interpret", new { instruction = instruction, useOnline = useOnline, modelName = name, reuse = reuse.Checked }));
                var choices = response.Array("choices").Select(JsonValue.Map).ToArray();
                if (choices.Length > 0)
                {
                    var selection = new Dictionary<string, string>();
                    foreach (var choice in choices)
                    {
                        using (var picker = new PlacePicker(choice.Text("title"), choice.Array("items").Select(JsonValue.Map)))
                        {
                            if (picker.ShowDialog(this) != DialogResult.OK) { SetStatus("已取消地点确认。"); return; }
                            selection[choice.Int("index").ToString(CultureInfo.InvariantCulture)] = picker.Place.Text("id");
                        }
                    }
                    response = JsonValue.Map(await Ask("confirm", selection));
                }
                await ShowTrip(response);
                aiQuery = activeQuery;
                aiSummary.Text = aiQuery == null ? "" : TripCaption(aiQuery);
                editAi.Visible = aiQuery != null;
                reuse.Enabled = routes.Items.Count > 0 || reuse.Enabled;
            }
            catch { retry.Visible = useOnline; throw; }
        });
    }

    private async Task ShowTrip(object response)
    {
        var packet = JsonValue.Map(response);
        activeQuery = JsonValue.Map(packet.Value("query"));
        reviewedBase = -1;
        updating = true;
        routes.Items.Clear();
        tours.Items.Clear();
        foreach (var item in packet.Array("routes").Select(JsonValue.Map)) routes.Items.Add(new PlanItem(item));
        results.SelectedIndex = 0;
        if (routes.Items.Count > 0) routes.SelectedIndex = 0;
        updating = false;
        ShowSelection(routes);
        SetStatus(routes.Items.Count > 0 ? TripCaption(activeQuery) + " · " + routes.Items.Count + " 条方案" : packet.Text("message"));
        if (routes.Items.Count > 0 && activeQuery.Value("autoTour") is bool && (bool)activeQuery.Value("autoTour")) await LoadTours(true);
    }

    private async Task LoadTours(bool select)
    {
        int index = routes.SelectedIndex;
        if (reviewedBase != index)
        {
            var found = (object[])await Ask("explore", index);
            updating = true;
            tours.Items.Clear();
            foreach (var item in found.Select(JsonValue.Map)) tours.Items.Add(new PlanItem(item));
            reviewedBase = index;
            if (tours.Items.Count > 0) tours.SelectedIndex = 0;
            updating = false;
        }
        if (select && tours.Items.Count > 0) results.SelectedIndex = 1;
        SetStatus(tours.Items.Count > 0 ? "已找到 " + tours.Items.Count + " 条顺路游览方案。" : "当前路线和预算下暂无顺路景点。");
    }

    private void ShowSelection(ListBox list)
    {
        var item = list.SelectedItem as PlanItem;
        if (list == routes && reviewedBase != routes.SelectedIndex)
        {
            tours.Items.Clear();
            reviewedBase = -1;
        }
        if (item == null && list == tours) item = routes.SelectedItem as PlanItem;
        detail.Clear();
        if (item != null)
        {
            using (var bold = new Font(detail.Font, FontStyle.Bold))
            {
                detail.SelectionColor = Green;
                detail.SelectionFont = bold;
                detail.AppendText(item.Data.Text("reason") + "\n\n");
            }
            detail.SelectionColor = Ink;
            detail.SelectionFont = detail.Font;
            detail.AppendText(item.Data.Text("detail"));
            detail.Select(0, 0);
            detail.ScrollToCaret();
        }
        map.ShowRoute(item == null ? null : item.Data);
        UpdateEnabled();
    }

    private string RefreshModel()
    {
        var state = model.Status();
        var json = new System.Web.Script.Serialization.JavaScriptSerializer();
        var info = JsonValue.Map(json.DeserializeObject(json.Serialize(state)));
        string name = info.Text("model");
        updating = true;
        if (!aiModeChosen) online.Checked = info.Text("planningMode") == "online" || (info.Text("planningMode") == "" && name != "");
        if (!online.Checked) offline.Checked = true;
        updating = false;
        modelStatus.Text = info.Text("error") != "" ? info.Text("error") : name == "" ? "尚未配置在线模型。" : "当前模型  " + name;
        return name;
    }

    private async Task ConfigureModel()
    {
        string name = RefreshModel();
        if (name == "") { SetStatus(modelStatus.Text + " 配置路径为 app/model.config.json 或 EXE 同目录。"); return; }
        if (MessageBox.Show(this, modelStatus.Text + "\n\n测试连接会向该接口发送一条简短指令。", "模型接入",
            MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK) { SetStatus(modelStatus.Text); return; }
        await Ask("testModel", null);
        SetStatus("连接成功 · " + name);
    }

    private object ManualQuery()
    {
        waypoints.EndEdit();
        var via = new List<Dictionary<string, object>>();
        foreach (DataGridViewRow row in waypoints.Rows)
        {
            int stay;
            if (!Int32.TryParse(Convert.ToString(row.Cells[1].Value), out stay) || stay < 0 || stay > 180)
                throw new InvalidOperationException("途经地停留时间需为 0–180 分钟的整数。");
            var place = new Dictionary<string, object>(JsonValue.Map(row.Tag));
            place["stayMin"] = stay;
            via.Add(place);
        }
        return new { from = FieldValue(from), to = FieldValue(to), via = via,
            mode = modeData[selectedMode].Text("id"), when = DateValue(depart), arriveBy = arrive.Checked ? DateValue(arrive) : null,
            sliders = sliders.ToDictionary(kv => kv.Key, kv => kv.Value.Value), destinationStayMin = destinationStay.Value,
            maxWait = limitWait.Checked ? wait.Value : (decimal?)null, maxTransferM = limitTransfer.Checked ? transfer.Value : (decimal?)null,
            maxWalkM = limitWalk.Checked ? walk.Value : (decimal?)null, budget = budget.Value, stay = tourStay.Value };
    }

    private void LoadManual(Dictionary<string, object> query)
    {
        if (query == null) return;
        tabs.SelectedIndex = 0;
        FillField(from, JsonValue.Map(query.Value("from")));
        FillField(to, JsonValue.Map(query.Value("to")));
        waypoints.Rows.Clear();
        foreach (var place in query.Array("via").Select(JsonValue.Map)) AddVia(place, place.Int("stayMin"));
        SetMode(Array.FindIndex(modeData, item => item.Text("id") == query.Text("mode")));
        depart.Value = DateTime.Parse(query.Text("when"), CultureInfo.InvariantCulture);
        arrive.Checked = query.Text("arriveBy") != "";
        if (arrive.Checked) arrive.Value = DateTime.Parse(query.Text("arriveBy"), CultureInfo.InvariantCulture);
        SetSliders(JsonValue.Map(query.Value("sliders")));
        destinationStay.Value = query.Int("destinationStayMin");
        budget.Value = query.Int("budget");
        tourStay.Value = query.Int("stay");
        SetLimit(query, "maxWait", wait, limitWait);
        SetLimit(query, "maxTransferM", transfer, limitTransfer);
        SetLimit(query, "maxWalkM", walk, limitWalk);
        SetStatus("已载入 AI 行程条件，可微调后重新规划。");
    }

    private async Task PickPlace(TextBox field)
    {
        var place = await SearchPlace(field.Text == "地图选点" ? "" : field.Text);
        if (place != null) FillField(field, place);
    }

    private async Task<Dictionary<string, object>> SearchPlace(string initial)
    {
        var candidates = new object[0];
        await Work("正在搜索站点和精选地点…", async () => {
            candidates = (object[])await Ask("search", initial);
            SetStatus("可按地铁站名或精选地点名称搜索。");
        });
        using (var picker = new PlacePicker("搜索地铁站或精选地点", candidates.Select(JsonValue.Map), initial,
            async text => ((object[])await Ask("search", text)).Select(JsonValue.Map)))
            return picker.ShowDialog(this) == DialogResult.OK ? picker.Place : null;
    }

    private void MapMenu(Point location)
    {
        var place = map.Pick(location);
        var menu = new ContextMenuStrip();
        menu.Items.Add("设为出发地", null, (s, e) => { FillField(from, place); tabs.SelectedIndex = 0; });
        menu.Items.Add("设为目的地", null, (s, e) => { FillField(to, place); tabs.SelectedIndex = 0; });
        if (waypoints.Rows.Count < 8) menu.Items.Add("添加为途经地", null, (s, e) => { AddVia(place, 0); tabs.SelectedIndex = 0; });
        menu.Closed += (s, e) => menu.Dispose();
        menu.Show(map, location);
    }

    private void AddVia(Dictionary<string, object> place, int stay)
    {
        int row = waypoints.Rows.Add(place.Text("name"), stay);
        waypoints.Rows[row].Tag = place;
    }

    private static object FieldValue(TextBox field)
    {
        var place = field.Tag as Dictionary<string, object>;
        return place != null && place.Text("name") == field.Text ? (object)place : new { name = field.Text.Trim() };
    }

    private static void FillField(TextBox field, Dictionary<string, object> place) { field.Text = place.Text("name"); field.Tag = place; }
    private static string DateValue(DateTimePicker picker) { return picker.Value.ToString("yyyy-MM-dd'T'HH:mm", CultureInfo.InvariantCulture); }
    private static void SetLimit(Dictionary<string, object> query, string key, NumericUpDown number, CheckBox check)
    { check.Checked = query.Value(key) != null; if (check.Checked) number.Value = query.Int(key); }
    private void SetSliders(Dictionary<string, object> values) { foreach (var entry in sliders) entry.Value.Value = values.Int(entry.Key); }
    private void SetMode(int index)
    {
        if (index < 0 || index >= modeData.Length) return;
        selectedMode = index;
        var chosen = modeData[index];
        for (int i = 0; i < modes.Controls.Count; i++) ((PlannerButton)modes.Controls[i]).Selected = i == index;
        modeHint.Text = chosen.Text("desc");
        tourControls.Visible = chosen.Text("id") == "tour";
        SetSliders(JsonValue.Map(chosen.Value("sliders")));
    }

    private string TripCaption(Dictionary<string, object> query)
    {
        var points = new[] { JsonValue.Map(query.Value("from")) }.Concat(query.Array("via").Select(JsonValue.Map)).Concat(new[] { JsonValue.Map(query.Value("to")) });
        string names = String.Join(" → ", points.Select(place => place.Text("name") + (place.Int("stayMin") > 0 && query.Array("via").Any(p => ReferenceEquals(p, place)) ? "（停留 " + place.Int("stayMin") + " 分钟）" : "")));
        string mode = modeData.First(m => m.Text("id") == query.Text("mode")).Text("name");
        return names + " · " + query.Text("when").Replace('T', ' ') + " · " + mode;
    }

    private Task<object> Ask(string operation, object data) { return Task.Run(() => engine.Request(model, operation, data)); }
    private async Task Work(string working, Func<Task> action)
    {
        if (busy) return;
        busy = true;
        SetStatus(working);
        UpdateEnabled();
        try { await action(); }
        catch (Exception error) { SetStatus(error.Message, true); }
        finally { busy = false; if (!IsDisposed) UpdateEnabled(); }
    }

    private void UpdateEnabled()
    {
        tabs.Enabled = setup.Enabled = ready && !busy;
        results.Enabled = !busy;
        explore.Enabled = ready && !busy && routes.SelectedIndex >= 0 && activeQuery != null && activeQuery.Text("mode") == "tour";
        explain.Enabled = ready && !busy && (results.SelectedIndex == 0 ? routes.SelectedIndex >= 0 : tours.SelectedIndex >= 0);
        UseWaitCursor = busy;
    }
    private void SetStatus(string text, bool error = false) { if (!IsDisposed) { status.Text = text; status.ForeColor = error ? Color.Firebrick : Ink; } }

    private sealed class PlanItem
    {
        internal readonly Dictionary<string, object> Data;
        internal PlanItem(Dictionary<string, object> data) { Data = data; }
        public override string ToString() { return Data.Text("label") + " · " + Data.Text("facts") + " · " + Data.Text("reason"); }
    }

    private static ListBox PlanList(string name)
    {
        var list = new ListBox { Dock = DockStyle.Fill, IntegralHeight = false, BorderStyle = BorderStyle.None,
            DrawMode = DrawMode.OwnerDrawFixed, ItemHeight = 89, AccessibleName = name };
        list.DrawItem += (s, e) => {
            if (e.Index < 0) return;
            var item = (PlanItem)list.Items[e.Index];
            var bounds = e.Bounds;
            bool selected = (e.State & DrawItemState.Selected) != 0;
            e.Graphics.FillRectangle(Brushes.White, bounds);
            float d = Math.Min(DesktopTheme.Density(list), bounds.Height / 89f);
            var card = new RectangleF(bounds.X + d, bounds.Y + d, bounds.Width - 3 * d, bounds.Height - 7 * d);
            DesktopTheme.DrawSurface(e.Graphics, card, 8 * d, selected ? DesktopTheme.Mist : Color.White,
                selected ? Color.FromArgb(155, 192, 171) : DesktopTheme.Line, d);
            var flags = TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix;
            Func<int, int, Rectangle> line = (y, h) => new Rectangle(bounds.X + (int)(10 * d), bounds.Y + (int)(y * d),
                Math.Max(1, bounds.Width - (int)(20 * d)), (int)(h * d));
            using (var bold = new Font(e.Font, FontStyle.Bold))
                TextRenderer.DrawText(e.Graphics, item.Data.Text("label"), bold, line(7, 20), Green, flags | TextFormatFlags.SingleLine);
            TextRenderer.DrawText(e.Graphics, item.Data.Text("facts"), e.Font, line(27, 19), DesktopTheme.Muted, flags | TextFormatFlags.SingleLine);
            TextRenderer.DrawText(e.Graphics, item.Data.Text("reason"), e.Font, line(47, 34), Ink, flags | TextFormatFlags.WordBreak);
            if (list.Focused && selected && (e.State & DrawItemState.Focus) != 0)
                ControlPaint.DrawFocusRectangle(e.Graphics, Rectangle.Round(card));
        };
        EventHandler fit = (s, e) => { int height = Math.Min(255, DesktopTheme.Px(list, 89)); if (list.ItemHeight != height) list.ItemHeight = height; };
        list.HandleCreated += fit;
        list.FontChanged += fit;
        list.Resize += fit;
        return list;
    }

    private static DateTimePicker DateField(bool check = false) { return new DateTimePicker { Format = DateTimePickerFormat.Custom, CustomFormat = "yyyy-MM-dd HH:mm", Width = 303, ShowCheckBox = check, AccessibleName = check ? "最晚到达时间" : "出发时间" }; }
    private static NumericUpDown Number(string name, int max, int value = 0) { return new NumericUpDown { Width = 66, Maximum = max, Value = value, AccessibleName = name }; }
    private static Button ButtonOf(string text) { return new PlannerButton(text); }
    private static Button MainAction(string text) { return new PlannerButton(text, true) { AutoSize = false, Size = new Size(304, 38), Margin = new Padding(0, 8, 0, 6) }; }
    private static Label Note(string text, int width = 304) { return new Label { Text = text, AutoSize = true, ForeColor = DesktopTheme.Muted, MaximumSize = new Size(width, 0), MinimumSize = new Size(width, 0), Margin = new Padding(1, 4, 1, 4) }; }
    private static Label TitleOf(string text) { return new Label { Text = text, AutoSize = true, Font = new Font("Microsoft YaHei UI", 12, FontStyle.Bold), ForeColor = Ink, Margin = new Padding(1, 4, 1, 7) }; }
    private static FlowLayoutPanel Flow(bool scroll = true) { return new FlowLayoutPanel { Dock = scroll ? DockStyle.Fill : DockStyle.None, AutoScroll = scroll,
        FlowDirection = FlowDirection.TopDown, WrapContents = false, BackColor = Color.White, Padding = scroll ? new Padding(1, 3, 0, 0) : Padding.Empty }; }
    private static void ConfigureSubflow(FlowLayoutPanel panel) { panel.Width = 308; panel.AutoSize = true; panel.AutoSizeMode = AutoSizeMode.GrowAndShrink; panel.Margin = Padding.Empty; }
    private static FlowLayoutPanel Row(params Control[] controls)
    { var row = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, WrapContents = false, Margin = Padding.Empty }; row.Controls.AddRange(controls); return row; }
    private static SurfacePanel Frame(Control body, Padding padding)
    {
        var panel = new SurfacePanel { Dock = DockStyle.Fill, Margin = Padding.Empty, Padding = padding };
        body.Dock = DockStyle.Fill;
        panel.Controls.Add(body);
        return panel;
    }
    private static SurfacePanel InputFrame(TextBox field, int width, int height)
    {
        field.BorderStyle = BorderStyle.None;
        field.ForeColor = Ink;
        var frame = Frame(field, new Padding(9, 8, 9, 7));
        frame.Dock = DockStyle.None;
        frame.BackColor = Color.White;
        frame.Margin = new Padding(0, 0, 7, 3);
        frame.Size = new Size(width, height);
        return frame;
    }
    private static Control Stack(Control top, Control body, Control footer, int topHeight, int footerHeight)
    {
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 3, ColumnCount = 1, BackColor = Color.White, Margin = Padding.Empty };
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, topHeight));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, footerHeight));
        if (top != null) layout.Controls.Add(top, 0, 0);
        layout.Controls.Add(body, 0, 1);
        footer.Margin = new Padding(0, 4, 0, 0);
        layout.Controls.Add(footer, 0, 2);
        return layout;
    }
    private void FitWindowToScreen()
    {
        var area = Screen.FromControl(this).WorkingArea;
        MinimumSize = new Size(Math.Min(MinimumSize.Width, area.Width), Math.Min(MinimumSize.Height, area.Height));
        var width = Math.Min(Width, area.Width);
        var height = Math.Min(Height, area.Height);
        Bounds = new Rectangle(area.X + (area.Width - width) / 2, area.Y + (area.Height - height) / 2, width, height);
    }
}

internal sealed class PlacePicker : Form
{
    private sealed class LocationItem
    {
        internal readonly Dictionary<string, object> Data;
        internal LocationItem(Dictionary<string, object> data) { Data = data; }
        public override string ToString() { return String.Join(" · ", new[] { Data.Text("name"), Data.Text("type"), Data.Text("district") }.Where(s => s.Length > 0)); }
    }
    private readonly ListBox list = new ListBox { Dock = DockStyle.Fill, AccessibleName = "匹配地点" };
    internal Dictionary<string, object> Place { get { return ((LocationItem)list.SelectedItem).Data; } }

    internal PlacePicker(string title, IEnumerable<Dictionary<string, object>> locations, string initial = "",
        Func<string, Task<IEnumerable<Dictionary<string, object>>>> search = null)
    {
        Text = title;
        Font = new Font("Microsoft YaHei UI", 10);
        ClientSize = new Size(460, 318);
        StartPosition = FormStartPosition.CenterParent;
        MinimizeBox = MaximizeBox = false;
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(10), ColumnCount = 1, RowCount = 3 };
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, search == null ? 0 : 36));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        Controls.Add(layout);
        var accept = new Button { Text = "选择地点", DialogResult = DialogResult.OK, AutoSize = true };
        var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel, AutoSize = true };
        var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
        actions.Controls.AddRange(new Control[] { cancel, accept });
        layout.Controls.Add(list, 0, 1);
        layout.Controls.Add(actions, 0, 2);
        AcceptButton = accept;
        CancelButton = cancel;
        list.SelectedIndexChanged += (s, e) => accept.Enabled = list.SelectedIndex >= 0;
        list.DoubleClick += (s, e) => { if (accept.Enabled) DialogResult = DialogResult.OK; };
        Action<IEnumerable<Dictionary<string, object>>> populate = entries => {
            list.Items.Clear();
            foreach (var item in entries) list.Items.Add(new LocationItem(item));
            if (list.Items.Count > 0) list.SelectedIndex = 0;
            accept.Enabled = list.Items.Count > 0;
        };
        populate(locations);
        if (search == null) return;
        var field = new TextBox { Dock = DockStyle.Fill, Text = initial, AccessibleName = "搜索地点" };
        var timer = new Timer { Interval = 180 };
        int version = 0;
        layout.Controls.Add(field, 0, 0);
        field.TextChanged += (s, e) => { version++; list.Items.Clear(); accept.Enabled = false; timer.Stop(); timer.Start(); };
        timer.Tick += async (s, e) => {
            timer.Stop();
            int current = version;
            try { var matches = await search(field.Text); if (!IsDisposed && current == version) populate(matches); }
            catch (InvalidOperationException) { if (!IsDisposed) Text = "地点搜索失败，请重新打开应用。"; }
        };
        FormClosed += (s, e) => timer.Dispose();
        Shown += (s, e) => { field.Focus(); field.SelectAll(); };
    }
}
