import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct PanelView: View {
    @EnvironmentObject var model: AppModel
    @State private var showSettings = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            Divider()
            if showSettings {
                SettingsView(close: { showSettings = false })
            } else {
                content
            }
            Divider()
            footer
        }
        .padding(14)
        .frame(width: 380)
    }

    private var header: some View {
        HStack(spacing: 10) {
            ZStack {
                RoundedRectangle(cornerRadius: 8).fill(LinearGradient(colors: [.orange, .pink], startPoint: .topLeading, endPoint: .bottomTrailing))
                Image(systemName: "graduationcap.fill").foregroundStyle(.white).font(.system(size: 15, weight: .semibold))
            }
            .frame(width: 30, height: 30)
            VStack(alignment: .leading, spacing: 1) {
                Text("Course Summarizer").font(.headline)
                Text(statusLine).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Button { WindowManager.shared.show() } label: {
                Image(systemName: "macwindow")
            }
            .buttonStyle(.borderless)
            .help("פתח בחלון גדול")
            Button { showSettings.toggle() } label: {
                Image(systemName: showSettings ? "xmark.circle.fill" : "gearshape")
            }
            .buttonStyle(.borderless)
            .help("הגדרות")
        }
    }

    private var statusLine: String {
        switch model.run {
        case .running: return "מסכם... \(Int(model.progress * 100))%"
        case .finished: return "הסיכום האחרון מוכן"
        case .failed: return "הריצה האחרונה נכשלה"
        case .cancelled: return "בוטל"
        case .idle:
            switch model.env {
            case .ready: return model.hasKey ? "מוכן לעבודה" : "חסר מפתח API"
            case .installing: return "מתקין סביבה..."
            case .checking: return "בודק סביבה..."
            case .missing, .failed: return "הסביבה לא מוכנה"
            }
        }
    }

    @ViewBuilder private var content: some View {
        ControlsColumn()
        TranscribeBadge()
        if case .failed = model.env { LogView(lines: model.log) }
    }

    private var footer: some View {
        HStack {
            Button {
                NSWorkspace.shared.open(Paths.outputRoot)
            } label: { Label("תיקיית הפלט", systemImage: "folder") }
            .buttonStyle(.borderless)
            Spacer()
            Button("יציאה") { NSApp.terminate(nil) }
                .buttonStyle(.borderless)
                .keyboardShortcut("q")
        }
        .font(.callout)
    }
}

// MARK: - Building blocks

struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) { content }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(.quaternary.opacity(0.5)))
    }
}

struct LogView: View {
    let lines: [String]
    var height: CGFloat? = 140
    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 1) {
                    ForEach(Array(lines.suffix(300).enumerated()), id: \.offset) { i, l in
                        Text(l).font(.system(size: 10, design: .monospaced)).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading).id(i)
                    }
                }
                .environment(\.layoutDirection, .leftToRight)
            }
            .frame(minHeight: 80, maxHeight: height ?? .infinity)
            .frame(height: height)
            .background(RoundedRectangle(cornerRadius: 6).fill(Color(nsColor: .textBackgroundColor)))
            .onChange(of: lines.count) { _, _ in proxy.scrollTo(min(lines.count, 300) - 1, anchor: .bottom) }
        }
    }
}

// MARK: - Setup

struct EnvInstallingView: View {
    @EnvironmentObject var model: AppModel
    @State private var showLog = false
    var body: some View {
        Card {
            HStack { ProgressView().controlSize(.small); Text("מכין את סביבת Python — פעם אחת בלבד, כדקה.") }
            DisclosureGroup("פרטים", isExpanded: $showLog) { LogView(lines: model.log) }.font(.caption)
        }
    }
}

struct ApiKeyView: View {
    @EnvironmentObject var model: AppModel
    @State private var key = ""
    var body: some View {
        Card {
            Label("חיבור ל-Claude", systemImage: "key.fill").font(.subheadline.bold())
            Text("הדבק מפתח API של Anthropic. הוא נשמר בצורה מאובטחת ב-Keychain של המק.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            SecureField("sk-ant-...", text: $key)
                .textFieldStyle(.roundedBorder)
                .environment(\.layoutDirection, .leftToRight)
                .onSubmit { model.setKey(key) }
            HStack {
                Button("שמור") { model.setKey(key) }.buttonStyle(.borderedProminent).disabled(key.isEmpty)
                Spacer()
                Link("קבלת מפתח ↗", destination: URL(string: "https://console.anthropic.com/settings/keys")!).font(.caption)
            }
        }
    }
}

// MARK: - Course

struct CourseCard: View {
    @EnvironmentObject var model: AppModel
    @State private var dropHover = false

    var body: some View {
        Group {
            if let c = model.course {
                selected(c)
            } else {
                dropZone
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $dropHover) { providers in
            guard let p = providers.first else { return false }
            _ = p.loadObject(ofClass: URL.self) { url, _ in
                guard let url, (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else { return }
                Task { @MainActor in model.selectCourse(url) }
            }
            return true
        }
    }

    private var dropZone: some View {
        Button { model.chooseCourse() } label: {
            VStack(spacing: 6) {
                Image(systemName: "folder.badge.plus").font(.system(size: 28)).foregroundStyle(.orange)
                Text("גרור לכאן תיקיית קורס").font(.subheadline.bold())
                Text("או לחץ לבחירה • תיקייה עם הרצאות / תרגולים / מבחנים").font(.caption).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 18)
            .background(RoundedRectangle(cornerRadius: 12)
                .strokeBorder(style: StrokeStyle(lineWidth: 1.5, dash: [6]))
                .foregroundStyle(dropHover ? Color.orange : Color.secondary.opacity(0.5)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func selected(_ c: CourseScan) -> some View {
        Card {
            HStack {
                Image(systemName: "books.vertical.fill").foregroundStyle(.orange)
                Text(c.name).font(.subheadline.bold()).lineLimit(1).truncationMode(.middle)
                Spacer()
                Menu {
                    Button("בחר תיקייה אחרת...") { model.chooseCourse() }
                    Button("רענן") { model.rescan() }
                    Button("הצג ב-Finder") { model.reveal(c.url) }
                    let others = model.recentCourses.filter { $0 != c.url.path }
                    if !others.isEmpty {
                        Divider()
                        Section("קורסים אחרונים") {
                            ForEach(others, id: \.self) { path in
                                Button(URL(fileURLWithPath: path).lastPathComponent) { model.selectCourse(URL(fileURLWithPath: path)) }
                            }
                        }
                    }
                } label: { Image(systemName: "arrow.triangle.2.circlepath") }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("החלף קורס")
            }
            if c.isValid {
                HStack(spacing: 6) {
                    Chip(icon: "doc.richtext", text: "\(c.lectures.count) הרצאות", on: !c.lectures.isEmpty)
                    Chip(icon: "pencil.and.list.clipboard", text: "\(c.exercises.count) תרגולים", on: !c.exercises.isEmpty)
                    Chip(icon: "text.quote", text: "\(c.transcripts.count) תמלולים", on: !c.transcripts.isEmpty)
                    Chip(icon: "checkmark.seal", text: "\(c.exams) מבחנים", on: c.exams > 0)
                }
                if c.decks > 0 {
                    Label("\(c.decks) מצגות PowerPoint יומרו ל-PDF אוטומטית (PowerPoint / Keynote)", systemImage: "rectangle.on.rectangle")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                if c.cachedUnits > 0 {
                    Label("\(c.cachedUnits) פרקים כבר סוכמו בעבר — יילקחו מהמטמון בחינם", systemImage: "bolt.fill")
                        .font(.caption).foregroundStyle(.green)
                }
            } else {
                Label("לא נמצאו הרצאות. צריך תת-תיקייה בשם הרצאות / Lectures (קבצי PDF או PowerPoint), תרגולים, או תמלולים.", systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

struct Chip: View {
    let icon: String, text: String, on: Bool
    var body: some View {
        Label(text, systemImage: icon)
            .font(.caption2)
            .padding(.horizontal, 7).padding(.vertical, 3)
            .background(Capsule().fill(on ? Color.orange.opacity(0.18) : Color.secondary.opacity(0.12)))
            .foregroundStyle(on ? .primary : .secondary)
    }
}

struct OptionsView: View {
    @EnvironmentObject var model: AppModel
    @State private var advanced = false

    var body: some View {
        let c = model.course!
        VStack(alignment: .leading, spacing: 8) {
            Toggle("לכלול גם תרגולים", isOn: $model.withExercises).disabled(c.exercises.isEmpty)
            Toggle("להוסיף שאלה ממבחנים קודמים אחרי כל פרק", isOn: $model.withTests).disabled(c.exams == 0)
            HStack {
                Text("הרצאות:")
                TextField("כולן", text: $model.lectureRange)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 90)
                    .environment(\.layoutDirection, .leftToRight)
                Text("למשל 1-4, 5-, 3").font(.caption).foregroundStyle(.secondary)
            }
            .help("לסכם רק חלק מהקורס. אחר כך אפשר לאחד הכל ל-PDF אחד.")
            Picker("מודל", selection: $model.model) {
                ForEach(ClaudeModel.all) { m in Text("\(m.label) — \(m.note)").tag(m.id) }
            }
            DisclosureGroup("מתקדם", isExpanded: $advanced) {
                VStack(alignment: .leading, spacing: 4) {
                    Toggle("להתעלם מהמטמון ולסכם הכל מחדש", isOn: $model.noCache)
                    Text("הנחיות נוספות ל-Claude").font(.caption).foregroundStyle(.secondary)
                    TextField("למשל: הסבר מילים לא מוכרות בהערת שוליים", text: $model.instructions, axis: .vertical)
                        .textFieldStyle(.roundedBorder)
                        .lineLimit(1...3)
                }
                .padding(.top, 4)
            }
            .font(.callout)

            Button {
                model.start()
            } label: {
                Label("סכם \(model.unitsToRun) פרקים", systemImage: "sparkles")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .tint(.orange)
            .controlSize(.large)
            .keyboardShortcut(.return)
            .disabled(model.unitsToRun == 0)

            if c.cachedUnits > 0 {
                Button { model.combine() } label: {
                    Label("אחד את כל מה שסוכם ל-PDF אחד (חינם)", systemImage: "square.stack.3d.down.right")
                        .frame(maxWidth: .infinity)
                }
                .help("בונה PDF של כל הקורס מהפרקים שכבר סוכמו, בלי לקרוא ל-Claude. הדגשות שסימנת נשמרות.")
            }

            if model.unitsToRun > 6 && !model.noCache {
                Text("טיפ: כל פרק לוקח כמה דקות. אפשר לסגור את החלון — תקבל התראה כשזה מוכן.")
                    .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .toggleStyle(.switch)
        .controlSize(.small)
    }
}

// MARK: - Running / results

struct RunningView: View {
    @EnvironmentObject var model: AppModel
    @State private var showLog = false

    var body: some View {
        Card {
            HStack {
                Text(model.course?.name ?? "").font(.subheadline.bold()).lineLimit(1)
                Spacer()
                if let s = model.startedAt {
                    Text(s, style: .timer).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
            }
            ProgressView(value: model.progress).tint(.orange)
            HStack {
                Text(model.totalUnits > 0 ? "\(model.runKind) • \(model.doneCount) מתוך \(model.totalUnits) פרקים הושלמו" : model.runKind)
                    .font(.caption.bold())
                Spacer()
                Text("\(Int(model.progress * 100))%").font(.caption.monospacedDigit())
            }
            if let ch = model.activeChapter, !model.buildingPDF {
                Text(ch.name).font(.callout).lineLimit(2)
                HStack(spacing: 6) {
                    ProgressView().controlSize(.mini)
                    Text(ch.step).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
                let others = model.chapters.values.filter { !$0.done }.count - 1
                if others > 0 {
                    Text("ועוד \(others) פרקים במקביל").font(.caption2).foregroundStyle(.secondary)
                }
            } else {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.mini)
                    Text(model.globalStep).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
            }
            Label("עלות עד כה: \(AppModel.money(model.runCost))", systemImage: "dollarsign.circle")
                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            DisclosureGroup("יומן", isExpanded: $showLog) { LogView(lines: model.log) }.font(.caption)
            Button(role: .destructive) { model.cancel() } label: {
                Label("בטל", systemImage: "stop.fill").frame(maxWidth: .infinity)
            }
            Text("סיכומים של פרקים שהסתיימו נשמרים — ריצה חוזרת תמשיך מאיפה שעצרת.")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }
}

struct ResultBanner: View {
    @EnvironmentObject var model: AppModel
    @State private var showLog = false

    var body: some View {
        switch model.run {
        case .finished(let pdf):
            Card {
                Label("הסיכום מוכן!", systemImage: "checkmark.circle.fill").foregroundStyle(.green).font(.subheadline.bold())
                Text("\(pdf.lastPathComponent) • עלות \(AppModel.money(model.runCost))").font(.caption).foregroundStyle(.secondary)
                HStack {
                    Button { model.open(pdf) } label: { Label("פתח PDF", systemImage: "doc.text.magnifyingglass") }
                        .buttonStyle(.borderedProminent).tint(.green)
                    Button { model.reveal(pdf) } label: { Label("הצג ב-Finder", systemImage: "folder") }
                    Spacer()
                    Button { model.run = .idle } label: { Image(systemName: "xmark") }.buttonStyle(.borderless)
                }
            }
        case .failed(let msg):
            Card {
                Label("משהו השתבש", systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.subheadline.bold())
                Text(msg).font(.caption).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                DisclosureGroup("יומן מלא", isExpanded: $showLog) { LogView(lines: model.log) }.font(.caption)
                HStack {
                    Button("נסה שוב") { model.start() }
                    Spacer()
                    Button { model.run = .idle } label: { Image(systemName: "xmark") }.buttonStyle(.borderless)
                }
            }
        case .cancelled:
            Card {
                HStack {
                    Label("הריצה בוטלה. פרקים שהושלמו נשמרו.", systemImage: "pause.circle").font(.caption)
                    Spacer()
                    Button { model.run = .idle } label: { Image(systemName: "xmark") }.buttonStyle(.borderless)
                }
            }
        default:
            EmptyView()
        }
    }
}

struct RecentOutputs: View {
    @EnvironmentObject var model: AppModel
    var body: some View {
        let items = model.outputs.filter { FileManager.default.fileExists(atPath: $0.path) }
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text("סיכומים אחרונים").font(.caption.bold()).foregroundStyle(.secondary)
                ForEach(items.prefix(4)) { item in
                    Button { model.open(URL(fileURLWithPath: item.path)) } label: {
                        HStack {
                            Image(systemName: "doc.fill").foregroundStyle(.orange)
                            Text(item.course).lineLimit(1)
                            Spacer()
                            Text(item.date, style: .relative).font(.caption2).foregroundStyle(.secondary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .contextMenu {
                        Button("הצג ב-Finder") { model.reveal(URL(fileURLWithPath: item.path)) }
                    }
                }
            }
        }
    }
}

// MARK: - Settings

struct SettingsView: View {
    @EnvironmentObject var model: AppModel
    let close: () -> Void
    @State private var newKey = ""
    @State private var login = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("הגדרות").font(.subheadline.bold())
            Card {
                Label(model.hasKey ? "מפתח API שמור ב-Keychain" : "אין מפתח API", systemImage: "key.fill").font(.callout)
                SecureField("מפתח חדש (sk-ant-...)", text: $newKey)
                    .textFieldStyle(.roundedBorder)
                    .environment(\.layoutDirection, .leftToRight)
                HStack {
                    Button("עדכן מפתח") { model.setKey(newKey); newKey = "" }.disabled(newKey.isEmpty)
                    if model.hasKey { Button("מחק מפתח", role: .destructive) { model.removeKey() } }
                    Spacer()
                    Link("Billing ↗", destination: URL(string: "https://console.anthropic.com/settings/billing")!).font(.caption)
                }
            }
            UpdateSettings()
            Toggle("הפעל אוטומטית עם הדלקת המחשב", isOn: $login)
                .toggleStyle(.switch).controlSize(.small)
                .onAppear { login = model.launchAtLogin }
                .onChange(of: login) { _, v in model.launchAtLogin = v; login = model.launchAtLogin }
            HStack {
                Button("התקן מחדש את סביבת Python") { model.installEnvironment(); close() }
                Spacer()
                Button("סגור") { close() }.keyboardShortcut(.cancelAction)
            }
            .font(.callout)
        }
    }
}

/// One line in the menu bar panel while recordings are being transcribed.
struct TranscribeBadge: View {
    @ObservedObject var tr = TranscribeModel.shared
    var body: some View {
        if tr.isRunning {
            Button { WindowManager.shared.show() } label: {
                HStack(spacing: 6) {
                    Image(systemName: "waveform").foregroundStyle(.orange)
                    Text("מתמלל \(tr.recordings.filter(\.done).count)/\(tr.recordings.count) הקלטות בקלאסטר")
                        .font(.caption)
                    Spacer()
                    ProgressView(value: tr.overall).frame(width: 70)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
    }
}
