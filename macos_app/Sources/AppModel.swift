import AppKit
import Foundation
import ServiceManagement
import UserNotifications

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    enum EnvState: Equatable { case checking, missing, installing, ready, failed(String) }
    enum RunState: Equatable { case idle, running, finished(URL), failed(String), cancelled }

    // Setup
    @Published var env: EnvState = .checking
    @Published var hasKey: Bool = Keychain.load() != nil

    // Course + options
    @Published var course: CourseScan?
    @Published var recentCourses: [String] = UserDefaults.standard.stringArray(forKey: "recentCourses") ?? []
    @Published var withExercises = UserDefaults.standard.bool(forKey: "withExercises") { didSet { save("withExercises", withExercises) } }
    @Published var withTests = UserDefaults.standard.bool(forKey: "withTests") { didSet { save("withTests", withTests) } }
    @Published var noCache = false
    @Published var refreshContext = false
    @Published var model = UserDefaults.standard.string(forKey: "model") ?? ClaudeModel.all[0].id { didSet { save("model", model) } }

    // Run
    @Published var run: RunState = .idle
    @Published var log: [String] = []
    @Published var totalUnits = 0
    @Published var unitsStarted = 0
    @Published var currentUnit = ""
    @Published var currentStep = ""
    @Published var startedAt: Date?
    @Published var runCost: Double = 0
    @Published var completedUnits: [String] = []
    @Published var costRecords: [CostRecord] = []
    @Published var outputs: [OutputItem] = {
        guard let d = UserDefaults.standard.data(forKey: "outputs"),
              let v = try? JSONDecoder().decode([OutputItem].self, from: d) else { return [] }
        return v
    }()

    private var process: Process?
    private var buffer = Data()
    private var wrotePath: URL?
    private var copiedPath: URL?

    init() {
        if let last = recentCourses.first, FileManager.default.fileExists(atPath: last) {
            course = CourseScan.scan(URL(fileURLWithPath: last))
        }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        checkEnvironment()
        reloadCosts()
    }

    private func save(_ key: String, _ value: Any) { UserDefaults.standard.set(value, forKey: key) }

    var isRunning: Bool { run == .running }

    /// 0...1, counting a unit as half-done while it's in progress.
    var progress: Double {
        guard totalUnits > 0 else { return 0 }
        let done = Double(max(unitsStarted - 1, 0)) + (unitsStarted > 0 ? 0.5 : 0)
        return min(done / Double(totalUnits), 0.99)
    }

    var unitsToRun: Int {
        guard let c = course else { return 0 }
        return c.lectures.count + (withExercises ? c.exercises.count : 0)
    }

    // MARK: Python environment

    func checkEnvironment() {
        env = .checking
        let python = Paths.venvPython
        guard FileManager.default.isExecutableFile(atPath: python.path) else { env = .missing; installEnvironment(); return }
        Task.detached {
            let ok = Self.runQuick(python.path, ["-c", "import anthropic, pypdf, fpdf, uharfbuzz, yaml, dotenv, matplotlib"])
            await MainActor.run { self.env = ok ? .ready : .missing; if !ok { self.installEnvironment() } }
        }
    }

    func installEnvironment() {
        env = .installing
        log = ["מתקין סביבת Python (פעם אחת בלבד)..."]
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = [Paths.setupScript.path, Paths.support.path, Paths.engine.appendingPathComponent("requirements.txt").path]
        attachOutput(to: p)
        p.terminationHandler = { proc in
            Task { @MainActor in
                self.env = proc.terminationStatus == 0 ? .ready : .failed("ההתקנה נכשלה — פרטים ביומן")
            }
        }
        do { try p.run() } catch { env = .failed(error.localizedDescription) }
    }

    nonisolated private static func runQuick(_ exe: String, _ args: [String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run(); p.waitUntilExit(); return p.terminationStatus == 0 } catch { return false }
    }

    // MARK: API key

    func setKey(_ key: String) {
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !k.isEmpty else { return }
        hasKey = Keychain.save(k)
    }

    func removeKey() { Keychain.delete(); hasKey = false }

    // MARK: Course selection

    func chooseCourse() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = "בחר קורס"
        panel.message = "בחר תיקיית קורס שמכילה תיקיית הרצאות / Lectures (ואופציונלית תרגולים, מבחנים)"
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK, let url = panel.url { selectCourse(url) }
    }

    func selectCourse(_ url: URL) {
        course = CourseScan.scan(url)
        recentCourses.removeAll { $0 == url.path }
        recentCourses.insert(url.path, at: 0)
        recentCourses = Array(recentCourses.prefix(6))
        UserDefaults.standard.set(recentCourses, forKey: "recentCourses")
        if course?.exams == 0 { withTests = false }
        if course?.exercises.isEmpty == true { withExercises = false }
    }

    func rescan() { if let c = course { course = CourseScan.scan(c.url) } }

    // MARK: Running

    func start() {
        guard let course, course.isValid, env == .ready, let key = Keychain.load() else { return }
        log = []
        totalUnits = unitsToRun
        unitsStarted = 0
        currentUnit = ""
        currentStep = "מתחיל..."
        wrotePath = nil
        copiedPath = nil
        startedAt = Date()
        runCost = 0
        completedUnits = []
        run = .running

        var args = [Paths.engine.appendingPathComponent("main.py").path,
                    "--course-dir", course.url.path,
                    "--model", model,
                    "--output-root", Paths.outputRoot.path]
        if withExercises { args.append("--with-exercises") }
        if withTests { args.append("--with-tests") }
        if noCache { args.append("--no-cache") }
        if refreshContext { args.append("--refresh-context") }

        let p = Process()
        p.executableURL = Paths.venvPython
        p.arguments = args
        p.currentDirectoryURL = Paths.engine
        var envVars = ProcessInfo.processInfo.environment
        envVars["ANTHROPIC_API_KEY"] = key
        envVars["PYTHONUNBUFFERED"] = "1"
        envVars["PYTHONDONTWRITEBYTECODE"] = "1"   // keep the signed bundle untouched
        envVars["MPLCONFIGDIR"] = Paths.support.appendingPathComponent("mpl").path
        p.environment = envVars
        attachOutput(to: p)
        p.terminationHandler = { proc in
            Task { @MainActor in self.finish(status: proc.terminationStatus, reason: proc.terminationReason) }
        }
        do { try p.run(); process = p } catch { run = .failed(error.localizedDescription) }
    }

    func cancel() {
        guard let p = process, p.isRunning else { return }
        run = .cancelled
        p.interrupt()
        // Give Python time to log what the run cost before forcing it down.
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { if p.isRunning { p.terminate() } }
    }

    private func finish(status: Int32, reason: Process.TerminationReason) {
        process = nil
        flushBuffer()
        reloadCosts()
        if run == .cancelled { notify("הסיכום בוטל", course?.name ?? ""); return }
        if status == 0, let pdf = copiedPath ?? wrotePath {
            if !currentUnit.isEmpty, !completedUnits.contains(currentUnit) { completedUnits.append(currentUnit) }
            run = .finished(pdf)
            outputs.removeAll { $0.path == pdf.path }
            outputs.insert(OutputItem(path: pdf.path, course: course?.name ?? "", date: Date()), at: 0)
            outputs = Array(outputs.prefix(8))
            if let d = try? JSONEncoder().encode(outputs) { UserDefaults.standard.set(d, forKey: "outputs") }
            notify("הסיכום מוכן ✨", "\(course?.name ?? "") • עלות \(Self.money(runCost)) — לחץ לפתיחה", pdf: pdf)
        } else {
            let lastError = log.last { $0.contains("Error") || $0.contains("error") } ?? "קוד יציאה \(status)"
            run = .failed(Self.friendlyError(lastError))
            notify("הסיכום נכשל", Self.friendlyError(lastError))
        }
    }

    static func friendlyError(_ line: String) -> String {
        let l = line.lowercased()
        if l.contains("credit balance") { return "אין מספיק קרדיט בחשבון Anthropic. טען קרדיט ב-console.anthropic.com" }
        if l.contains("authentication") || l.contains("401") || l.contains("invalid x-api-key") { return "מפתח ה-API שגוי. עדכן אותו בהגדרות." }
        if l.contains("rate limit") || l.contains("429") { return "חריגה ממגבלת קצב — נסה שוב בעוד כמה דקות." }
        if l.contains("no pdfs found") { return "לא נמצאו קבצי PDF בתיקיות ההרצאות/התרגולים." }
        if l.contains("connection") { return "בעיית חיבור לאינטרנט." }
        return line
    }

    // MARK: Output parsing

    private func attachOutput(to p: Process) {
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { h in
            let data = h.availableData
            guard !data.isEmpty else { h.readabilityHandler = nil; return }
            Task { @MainActor in self.consume(data) }
        }
    }

    private func consume(_ data: Data) {
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let lineData = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            handle(String(decoding: lineData, as: UTF8.self))
        }
    }

    private func flushBuffer() {
        if !buffer.isEmpty { handle(String(decoding: buffer, as: UTF8.self)); buffer.removeAll() }
    }

    private func handle(_ raw: String) {
        let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return }
        if line.hasPrefix("@@USAGE@@ ") {
            if let d = line.dropFirst(10).data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
               let c = obj["cost_usd"] as? Double { runCost = c }
            return
        }
        log.append(line)
        if log.count > 2000 { log.removeFirst(log.count - 2000) }

        if let r = line.range(of: "units: ") , let n = Int(line[r.upperBound...].prefix { $0.isNumber }) {
            totalUnits = n
        } else if line.hasPrefix("[pipeline] Processing unit") || line.hasPrefix("[pipeline] Using cached result") {
            unitsStarted += 1
            if !currentUnit.isEmpty, !completedUnits.contains(currentUnit) { completedUnits.append(currentUnit) }
            currentUnit = Self.quoted(line) ?? currentUnit
            currentStep = line.contains("cached") ? "נטען מהמטמון" : "מתחיל פרק"
        } else if line.hasPrefix("[course_context]") {
            currentStep = "בונה תקציר של כל הקורס..."
        } else if line.hasPrefix("Part ") {
            currentStep = "מעלה חלק " + (line.split(separator: ":").first.map { String($0.dropFirst(5)) } ?? "")
        } else if line.hasPrefix("Agenda:") {
            currentStep = "נבנה תוכן עניינים — " + line.dropFirst(8)
        } else if line.hasPrefix("Planning") {
            currentStep = "מתכנן את מבנה הסיכום..."
        } else if line.hasPrefix("Writing topics") {
            let nums = line.dropFirst("Writing topics ".count).prefix { $0 != ":" }
            currentStep = "כותב נושאים \(nums)"
        } else if line.hasPrefix("Writing glossary") {
            currentStep = "כותב מילון מושגים..."
        } else if line.hasPrefix("Looking for a past-exam") {
            currentStep = "מחפש שאלה ממבחנים קודמים..."
        } else if line.hasPrefix("[continue]") {
            currentStep = "התשובה ארוכה — ממשיך..."
        } else if line.hasPrefix("Done. Wrote: ") {
            wrotePath = URL(fileURLWithPath: String(line.dropFirst("Done. Wrote: ".count)))
            currentStep = "מרכיב PDF..."
        } else if line.hasPrefix("Copied to: ") {
            copiedPath = URL(fileURLWithPath: String(line.dropFirst("Copied to: ".count)))
        }
    }

    private static func quoted(_ s: String) -> String? {
        guard let a = s.firstIndex(of: "'"), let b = s.lastIndex(of: "'"), a < b else { return nil }
        return String(s[s.index(after: a)..<b])
    }

    // MARK: Costs

    func reloadCosts() {
        let url = Paths.outputRoot.appendingPathComponent("usage_log.jsonl")
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { costRecords = []; return }
        let dec = JSONDecoder()
        costRecords = text.split(separator: "\n").compactMap { try? dec.decode(CostRecord.self, from: Data($0.utf8)) }
            .sorted { $0.date > $1.date }
    }

    static func money(_ v: Double) -> String {
        v < 0.01 && v > 0 ? String(format: "$%.4f", v) : String(format: "$%.2f", v)
    }

    // MARK: Misc

    func open(_ url: URL) { NSWorkspace.shared.open(url) }
    func reveal(_ url: URL) { NSWorkspace.shared.activateFileViewerSelecting([url]) }

    private func notify(_ title: String, _ body: String, pdf: URL? = nil) {
        let c = UNMutableNotificationContent()
        c.title = title
        c.body = body
        c.sound = .default
        if let pdf { c.userInfo = ["pdf": pdf.path] }
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }

    var launchAtLogin: Bool {
        get { SMAppService.mainApp.status == .enabled }
        set {
            do { newValue ? try SMAppService.mainApp.register() : try SMAppService.mainApp.unregister() } catch {}
            objectWillChange.send()
        }
    }
}
