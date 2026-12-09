import AppKit
import SwiftUI

/// The Update button: compares the commit this app was built from with master on GitHub
/// (Resources/updater.sh), and on request pulls master, rebuilds the app and restarts it.
/// No release is needed: whatever Omer or Eliya merged into master is what an update brings.
@MainActor
final class UpdateModel: ObservableObject {
    static let shared = UpdateModel()

    struct Change: Identifiable {
        let id: String       // short commit hash
        let author: String
        let when: String
        let title: String
    }

    enum State: Equatable {
        case idle, checking, upToDate, localBuild, available, updating, failed(String)
    }

    @Published var state: State = .idle
    @Published var changes: [Change] = []
    @Published var step = ""
    @Published var log: [String] = []
    @Published var lastChecked: Date?

    let builtCommit = Bundle.main.object(forInfoDictionaryKey: "CSBuildCommit") as? String ?? ""
    let builtDirty = Bundle.main.object(forInfoDictionaryKey: "CSBuildDirty") as? Bool ?? false
    let builtDate = Bundle.main.object(forInfoDictionaryKey: "CSBuildDate") as? String ?? ""

    private var process: Process?
    private var timer: Timer?

    var hasUpdate: Bool { state == .available && !changes.isEmpty }
    var shortCommit: String { String(builtCommit.prefix(7)) }

    init() {
        // First look shortly after launch (not at once: the app is still starting), then every 3 hours.
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { self.check() }
        timer = Timer.scheduledTimer(withTimeInterval: 3 * 3600, repeats: true) { _ in
            Task { @MainActor in self.check() }
        }
    }

    /// Something else is running that an update (which restarts the app) would cut off.
    var blockedReason: String? {
        if AppModel.shared.isRunning { return "אפשר לעדכן אחרי שהסיכום יסתיים" }
        if TranscribeModel.shared.isRunning { return "אפשר לעדכן אחרי שהתמלול יסתיים" }
        return nil
    }

    func check() {
        guard process == nil, state != .updating else { return }
        state = .checking
        log = []
        var found: [Change] = []
        var upToDate = false
        var local = false
        run(["check", builtCommit]) { tag, value in
            switch tag {
            case "UPTODATE": upToDate = true
            case "LOCAL": local = true
            case "COMMIT":
                let p = value.split(separator: "|", maxSplits: 3).map(String.init)
                if p.count == 4 { found.append(Change(id: p[0], author: p[1], when: p[2], title: p[3])) }
            default: break
            }
        } onExit: { status in
            self.lastChecked = Date()
            if status != 0 {
                // Offline or GitHub unreachable: say nothing loud, just try again later.
                self.log = []   // a failed background check isn't a failed update: no banner for it
                self.state = .failed("לא הצלחתי לבדוק עדכונים (אין חיבור לגיטהאב?)")
                return
            }
            self.changes = found
            self.state = local ? .localBuild : (upToDate || found.isEmpty) ? .upToDate : .available
        }
    }

    func apply() {
        guard process == nil, blockedReason == nil else { return }
        state = .updating
        step = "מתחיל..."
        log = []
        var done = false
        run(["apply"]) { tag, value in
            if tag == "STEP" { self.step = value }
            if tag == "DONE" { done = true; self.step = "מפעיל מחדש..." }
        } onExit: { status in
            if status == 0 && done { return }   // the installer quits and reopens the app
            let last = self.log.last { $0.lowercased().contains("error") } ?? self.log.last ?? "קוד יציאה \(status)"
            self.state = .failed("העדכון נכשל — האפליקציה הנוכחית לא השתנתה. \(last)")
        }
    }

    // MARK: Plumbing

    private func run(_ args: [String], onTag: @escaping (String, String) -> Void, onExit: @escaping (Int32) -> Void) {
        let script = Bundle.main.resourceURL!.appendingPathComponent("updater.sh")
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = [script.path] + args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        var buf = Data()
        pipe.fileHandleForReading.readabilityHandler = { h in
            let data = h.availableData
            if data.isEmpty { h.readabilityHandler = nil; return }
            Task { @MainActor in
                buf.append(data)
                while let nl = buf.firstIndex(of: 0x0A) {
                    let line = String(decoding: buf[buf.startIndex..<nl], as: UTF8.self)
                    buf.removeSubrange(buf.startIndex...nl)
                    self.handle(line, onTag)
                }
            }
        }
        p.terminationHandler = { proc in
            Task { @MainActor in
                if !buf.isEmpty { self.handle(String(decoding: buf, as: UTF8.self), onTag) }
                self.process = nil
                onExit(proc.terminationStatus)
            }
        }
        do {
            try p.run()
            process = p
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    private func handle(_ raw: String, _ onTag: (String, String) -> Void) {
        let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return }
        if line.hasPrefix("@@"), let end = line.range(of: "@@", range: line.index(line.startIndex, offsetBy: 2)..<line.endIndex) {
            let tag = String(line[line.index(line.startIndex, offsetBy: 2)..<end.lowerBound])
            onTag(tag, line[end.upperBound...].trimmingCharacters(in: .whitespaces))
        } else {
            log.append(line)
            if log.count > 1500 { log.removeFirst(log.count - 1500) }
        }
    }
}

// MARK: - Views

/// Shown at the top of the panel and the window when master has something new.
struct UpdateBanner: View {
    @ObservedObject var up = UpdateModel.shared
    @ObservedObject private var model = AppModel.shared
    @ObservedObject private var tr = TranscribeModel.shared
    @State private var showChanges = false
    @State private var showLog = false

    var body: some View {
        switch up.state {
        case .available where up.hasUpdate:
            Card {
                HStack {
                    Image(systemName: "arrow.down.circle.fill").foregroundStyle(.blue)
                    Text("יש עדכון: \(up.changes.count) שינויים חדשים").font(.subheadline.bold())
                    Spacer()
                }
                DisclosureGroup("מה חדש", isExpanded: $showChanges) {
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(up.changes) { c in
                            VStack(alignment: .leading, spacing: 0) {
                                Text(c.title).font(.caption).environment(\.layoutDirection, .leftToRight)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                Text("\(c.author) • \(c.when)").font(.caption2).foregroundStyle(.secondary)
                                    .environment(\.layoutDirection, .leftToRight)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                    .padding(.top, 4)
                }
                .font(.caption)
                HStack {
                    Button { up.apply() } label: { Label("עדכן עכשיו", systemImage: "arrow.down.circle") }
                        .buttonStyle(.borderedProminent).tint(.blue)
                        .disabled(up.blockedReason != nil)
                    if let why = up.blockedReason { Text(why).font(.caption).foregroundStyle(.secondary) }
                    else { Text("לוקח כדקה; האפליקציה תיפתח מחדש").font(.caption).foregroundStyle(.secondary) }
                }
            }
        case .updating:
            Card {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("מעדכן: \(up.step)").font(.subheadline)
                }
                DisclosureGroup("פרטים", isExpanded: $showLog) { LogView(lines: up.log) }.font(.caption)
            }
        case .failed(let msg) where !up.log.isEmpty:
            // Only a failed *update* is worth a banner; a failed background check stays in Settings.
            Card {
                Label("העדכון נכשל", systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.subheadline.bold())
                Text(msg).font(.caption).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                DisclosureGroup("יומן", isExpanded: $showLog) { LogView(lines: up.log) }.font(.caption)
                Button("בדוק שוב") { up.log = []; up.check() }
            }
        default:
            EmptyView()
        }
    }
}

/// The Updates part of Settings: which version this is, and a manual check.
struct UpdateSettings: View {
    @ObservedObject var up = UpdateModel.shared
    var body: some View {
        Card {
            Label("עדכונים", systemImage: "arrow.triangle.2.circlepath").font(.callout.bold())
            Text("הגרסה מתעדכנת מהענף המשותף (master) בגיטהאב — כל שינוי שאתה או אליה מיזגתם.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Text("גרסה נוכחית:").font(.caption)
                Text(up.builtCommit.isEmpty ? "לא ידוע" : up.shortCommit + (up.builtDirty ? " +שינויים מקומיים" : ""))
                    .font(.caption.monospaced())
                if !up.builtDate.isEmpty { Text("(\(up.builtDate.prefix(10)))").font(.caption).foregroundStyle(.secondary) }
            }
            HStack {
                Button { up.check() } label: { Label("בדוק עכשיו", systemImage: "arrow.clockwise") }
                    .disabled(up.state == .checking || up.state == .updating)
                switch up.state {
                case .checking: ProgressView().controlSize(.small)
                case .upToDate: Label("מעודכן ✓", systemImage: "checkmark.circle").font(.caption).foregroundStyle(.green)
                case .localBuild: Text("גרסה מקומית שעוד לא בגיטהאב — אין מה לעדכן").font(.caption).foregroundStyle(.secondary)
                case .available: Text("יש עדכון — ראה למעלה").font(.caption).foregroundStyle(.blue)
                case .failed(let m): Text(m).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                default: EmptyView()
                }
                Spacer()
                if let t = up.lastChecked {
                    Text(t, style: .relative).font(.caption2).foregroundStyle(.tertiary)
                }
            }
        }
    }
}
