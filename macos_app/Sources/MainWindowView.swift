import Charts
import SwiftUI

struct MainWindowView: View {
    @EnvironmentObject var model: AppModel
    enum Tab: String, CaseIterable, Identifiable {
        case summarize = "סיכום", transcribe = "תמלול", costs = "עלויות", settings = "הגדרות"
        var id: String { rawValue }
        var icon: String {
            switch self {
            case .summarize: return "sparkles"
            case .transcribe: return "waveform"
            case .costs: return "dollarsign.circle"
            case .settings: return "gearshape"
            }
        }
    }
    @State private var tab: Tab = .summarize

    var body: some View {
        NavigationSplitView {
            List(Tab.allCases, selection: $tab) { t in
                Label(t.rawValue, systemImage: t.icon).tag(t)
            }
            .navigationSplitViewColumnWidth(min: 150, ideal: 170, max: 220)
        } detail: {
            switch tab {
            case .summarize: SummarizeScreen()
            case .transcribe: TranscribeScreen().environmentObject(TranscribeModel.shared)
            case .costs: CostsScreen()
            case .settings:
                ScrollView { SettingsView(close: { tab = .summarize }).padding(24).frame(maxWidth: 480) }
            }
        }
        .onAppear { model.reloadCosts() }
    }
}

// MARK: - Summarize

struct SummarizeScreen: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    ControlsColumn()
                }
                .padding(20)
            }
            .frame(width: 400)
            Divider()
            VStack(alignment: .leading, spacing: 10) {
                ChaptersList()
                if !model.log.isEmpty {
                    Text("יומן").font(.headline)
                    LogView(lines: model.log, height: nil)
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }
}

/// Same controls as the menu bar panel, so both stay in sync.
struct ControlsColumn: View {
    @EnvironmentObject var model: AppModel
    var body: some View {
        UpdateBanner()
        switch model.env {
        case .checking, .missing, .installing:
            EnvInstallingView()
        case .failed(let msg):
            Card {
                Label(msg, systemImage: "xmark.octagon.fill").foregroundStyle(.red)
                Button("נסה שוב") { model.installEnvironment() }
            }
        case .ready:
            if !model.hasKey {
                ApiKeyView()
            } else if model.isRunning {
                RunningView()
            } else {
                ResultBanner()
                CourseCard()
                if model.course?.isValid == true { OptionsView() }
                RecentOutputs()
            }
        }
    }
}

struct ChaptersList: View {
    @EnvironmentObject var model: AppModel

    /// Every lecture (picked or not, so it can be clicked back in), then the exercises when included.
    private var chapters: [(name: String, file: String, exercise: Bool, lecture: Int?)] {
        guard let c = model.course else { return [] }
        var out = c.lectures.enumerated().map { (unitName(forPDF: $0.element, exercise: false), $0.element, false, Optional($0.offset)) }
        if model.withExercises && model.rangeNumbers == nil {
            out += c.exercises.map { (unitName(forPDF: $0, exercise: true), $0, true, nil) }
        }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("פרקים").font(.headline)
                if model.course != nil && !model.isRunning {
                    Text("לחץ על הרצאה כדי לבחור / לבטל").font(.caption).foregroundStyle(.secondary)
                    if model.rangeNumbers != nil {
                        Button("בחר הכל") { model.lectureRange = "" }.buttonStyle(.link).font(.caption)
                    }
                }
                Spacer()
                if model.isRunning || model.runCost > 0 {
                    Label("עלות הריצה: \(AppModel.money(model.runCost))", systemImage: "dollarsign.circle")
                        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                }
            }
            if chapters.isEmpty {
                Text("בחר תיקיית קורס כדי לראות את הפרקים שיסוכמו.").foregroundStyle(.secondary)
            } else {
                ScrollView {
                    VStack(spacing: 2) {
                        ForEach(Array(chapters.enumerated()), id: \.offset) { i, ch in
                            row(ch.lecture.flatMap { model.course?.lectureNumbers[$0] } ?? (i + 1),
                                ch.name, ch.file, ch.exercise, lecture: ch.lecture)
                        }
                    }
                }
                .frame(maxHeight: model.log.isEmpty ? .infinity : 260)
            }
        }
    }

    private func row(_ n: Int, _ name: String, _ file: String, _ exercise: Bool, lecture: Int?) -> some View {
        let state = model.chapterState(named: name)
        let done = state?.done == true
        let active = model.isRunning && state != nil && !done
        let picked = lecture.map(model.isLectureSelected) ?? true
        let transcript = !exercise && model.course?.hasTranscript(file) == true
        return HStack(spacing: 10) {
            Group {
                if done { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                else if active { ProgressView().controlSize(.small) }
                else if picked { Image(systemName: "checkmark.circle.fill").foregroundStyle(.orange) }
                else { Image(systemName: "circle").foregroundStyle(.tertiary) }
            }
            .frame(width: 18)
            Text("\(n).").monospacedDigit().foregroundStyle(.secondary)
            Image(systemName: exercise ? "pencil.and.list.clipboard" : "doc.richtext").foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 1) {
                Text(name).lineLimit(1)
                if active, let state { Text(state.step).font(.caption).foregroundStyle(.secondary) }
            }
            Spacer()
            if transcript {
                Image(systemName: "text.quote").foregroundStyle(.secondary).help("יש תמלול להרצאה הזו — ישולב בסיכום")
            }
            Text(file).font(.caption).foregroundStyle(.tertiary).lineLimit(1)
        }
        .padding(.vertical, 5).padding(.horizontal, 8)
        .opacity(picked || model.isRunning ? 1 : 0.45)
        .background(RoundedRectangle(cornerRadius: 6).fill(active ? Color.orange.opacity(0.12) : .clear))
        .contentShape(Rectangle())
        .onTapGesture { if let lecture, !model.isRunning { model.toggleLecture(lecture) } }
        .help(lecture == nil || model.isRunning ? "" : (picked ? "לחץ כדי לא לסכם את ההרצאה הזו" : "לחץ כדי לסכם את ההרצאה הזו"))
    }
}

// MARK: - Costs

struct CourseCost: Identifiable {
    var id: String { dir }
    let dir: String
    let name: String
    let runs: [CostRecord]
    var total: Double { runs.reduce(0) { $0 + $1.costUsd } }
    var lastPDF: String? { runs.first { $0.status == "done" }?.pdf }
}

struct CostsScreen: View {
    @EnvironmentObject var model: AppModel
    @State private var expanded: Set<String> = []

    private var courses: [CourseCost] {
        Dictionary(grouping: model.costRecords, by: \.courseDir)
            .map { CourseCost(dir: $0.key, name: $0.value.first?.course ?? "", runs: $0.value.sorted { $0.date > $1.date }) }
            .sorted { $0.total > $1.total }
    }

    var body: some View {
        let all = courses
        let total = all.reduce(0) { $0 + $1.total }
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack {
                    Text("מעקב עלויות").font(.title2.bold())
                    Spacer()
                    Button { model.reloadCosts() } label: { Label("רענן", systemImage: "arrow.clockwise") }
                    Link(destination: URL(string: "https://console.anthropic.com/settings/usage")!) {
                        Label("Console ↗", systemImage: "chart.bar")
                    }
                }

                HStack(spacing: 12) {
                    StatTile(title: "סה״כ הוצאה", value: AppModel.money(total), icon: "dollarsign.circle.fill")
                    StatTile(title: "מחברות שנוצרו", value: "\(model.costRecords.filter { $0.status == "done" }.count)", icon: "book.closed.fill")
                    StatTile(title: "קורסים", value: "\(all.count)", icon: "folder.fill")
                    StatTile(title: "ממוצע למחברת", value: avgPerNotebook, icon: "divide.circle.fill")
                }

                if all.isEmpty {
                    Card {
                        Label("עוד אין נתונים. אחרי הסיכום הראשון יופיע כאן כמה עלתה כל מחברת.", systemImage: "info.circle")
                            .foregroundStyle(.secondary)
                    }
                } else {
                    Text("עלות לפי קורס").font(.headline)
                    Chart(all) { c in
                        BarMark(x: .value("עלות", c.total), y: .value("קורס", c.name))
                            .foregroundStyle(.orange.gradient)
                            .annotation(position: .trailing) {
                                Text(AppModel.money(c.total)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                            }
                    }
                    .chartXAxis(.hidden)
                    .frame(height: CGFloat(max(all.count, 1)) * 34 + 10)
                    .environment(\.layoutDirection, .leftToRight)

                    Text("פירוט").font(.headline)
                    ForEach(all) { c in courseCard(c) }
                }

                Text("העלויות מחושבות לפי מחירון Anthropic ומספר הטוקנים שכל קריאה דיווחה. זו הערכה; החשבון הקובע נמצא ב-Console.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            .padding(24)
        }
        .onAppear { model.reloadCosts() }
    }

    private var avgPerNotebook: String {
        let done = model.costRecords.filter { $0.status == "done" }
        guard !done.isEmpty else { return "—" }
        return AppModel.money(model.costRecords.reduce(0) { $0 + $1.costUsd } / Double(done.count))
    }

    private func courseCard(_ c: CourseCost) -> some View {
        Card {
            HStack {
                Image(systemName: "books.vertical.fill").foregroundStyle(.orange)
                VStack(alignment: .leading, spacing: 1) {
                    Text(c.name).font(.headline)
                    Text(c.dir).font(.caption).foregroundStyle(.tertiary).lineLimit(1).truncationMode(.head)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 1) {
                    Text(AppModel.money(c.total)).font(.title3.bold().monospacedDigit())
                    Text("\(c.runs.count) ריצות").font(.caption).foregroundStyle(.secondary)
                }
            }
            HStack {
                if let pdf = c.lastPDF, FileManager.default.fileExists(atPath: pdf) {
                    Button { model.open(URL(fileURLWithPath: pdf)) } label: { Label("פתח מחברת", systemImage: "doc.text") }
                }
                Button { model.reveal(URL(fileURLWithPath: c.dir)) } label: { Label("תיקייה", systemImage: "folder") }
                Spacer()
                Button(expanded.contains(c.dir) ? "הסתר ריצות" : "הצג ריצות") {
                    if expanded.contains(c.dir) { expanded.remove(c.dir) } else { expanded.insert(c.dir) }
                }
                .buttonStyle(.link)
            }
            .controlSize(.small)
            if expanded.contains(c.dir) {
                Divider()
                ForEach(c.runs) { r in runRow(r) }
            }
        }
    }

    private func runRow(_ r: CostRecord) -> some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: 3) {
                Text("טוקנים: קלט \(r.inputTokens.formatted()) • פלט \(r.outputTokens.formatted()) • כתיבה למטמון \(r.cacheWriteTokens.formatted()) • קריאה ממטמון \(r.cacheReadTokens.formatted())")
                    .font(.caption).foregroundStyle(.secondary)
                if !r.units.isEmpty {
                    ForEach(r.units.sorted { $0.value > $1.value }, id: \.key) { k, v in
                        HStack {
                            Text(k).font(.caption).lineLimit(1)
                            Spacer()
                            Text(AppModel.money(v)).font(.caption.monospacedDigit())
                        }
                    }
                }
            }
            .padding(.top, 4)
        } label: {
            HStack {
                Text(r.parsedDate, format: .dateTime.day().month().year().hour().minute())
                    .font(.callout.monospacedDigit())
                Text(r.modelLabel).font(.caption).padding(.horizontal, 6).padding(.vertical, 2)
                    .background(Capsule().fill(.quaternary))
                Text(r.statusLabel).font(.caption)
                    .foregroundStyle(r.status == "done" ? .green : (r.status == "cancelled" ? .orange : .red))
                Text(Duration.seconds(r.durationS).formatted(.time(pattern: .hourMinute)))
                    .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                Spacer()
                Text(AppModel.money(r.costUsd)).font(.callout.bold().monospacedDigit())
            }
        }
    }
}

struct StatTile: View {
    let title: String, value: String, icon: String
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(title, systemImage: icon).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title2.bold().monospacedDigit())
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.quaternary.opacity(0.5)))
    }
}
