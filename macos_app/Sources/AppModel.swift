import AppKit
import Foundation
import ServiceManagement
import UserNotifications

/// One chapter's progress while a run is going. Chapters run in parallel
/// (src/pipeline.py), so each keeps its own step.
struct ChapterProgress {
    var name: String
    var fraction: Double = 0     // 0...1 of this chapter
    var step: String = "ממתין"
    var done = false
    var part = 1, parts = 1
}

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
    @Published var lectureRange = ""          // "", "3", "3-5", "5-"
    @Published var instructions = UserDefaults.standard.string(forKey: "instructions") ?? "" { didSet { save("instructions", instructions) } }
    @Published var model = UserDefaults.standard.string(forKey: "model") ?? ClaudeModel.all[0].id { didSet { save("model", model) } }

    // Run
    @Published var run: RunState = .idle
    @Published var runKind = ""
    @Published var log: [String] = []
    @Published var totalUnits = 0
    @Published var chapters: [Int: ChapterProgress] = [:]
    @Published var globalStep = ""
    @Published var buildingPDF = false
    @Published var startedAt: Date?
    @Published var runCost: Double = 0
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

    /// 0...1: a little for setup, an equal slice per chapter, a little for the PDF.
    var progress: Double {
        if buildingPDF { return 0.97 }
        guard totalUnits > 0 else { return chapters.isEmpty ? 0 : 0.03 }
        let sum = chapters.values.reduce(0) { $0 + ($1.done ? 1 : $1.fraction) }
        return min(0.03 + 0.92 * sum / Double(totalUnits), 0.96)
    }

    var doneCount: Int { chapters.values.filter(\.done).count }

    /// The chapter shown in the menu bar panel: the newest one still running.
    var activeChapter: ChapterProgress? {
        chapters.filter { !$0.value.done }.max { $0.key < $1.key }?.value
    }

    func chapterState(named name: String) -> ChapterProgress? {
        chapters.values.first { $0.name == name }
    }

    /// Lecture numbers chosen in the range box, nil when it's empty (= all).
    var rangeNumbers: Set<Int>? {
        let spec = lectureRange.trimmingCharacters(in: .whitespaces)
        guard !spec.isEmpty, let c = course else { return nil }
        let last = c.lectureNumbers.compactMap { $0 }.max() ?? 0
        var out = Set<Int>()
        for piece in spec.split(separator: ",") {
            let ends = piece.split(separator: "-", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
            guard let a = Int(ends[0]) else { return [] }
            let b = ends.count > 1 ? (ends[1].isEmpty ? last : (Int(ends[1]) ?? a)) : a
            if a <= b { out.formUnion(a...b) }
        }
        return out
    }

    func isLectureSelected(_ index: Int) -> Bool {
        guard let wanted = rangeNumbers, let c = course else { return true }
        return c.lectureNumbers[index].map(wanted.contains) ?? false
    }

    /// Clicking a lecture in the chapter list: add it to or drop it from the range box,
    /// written back as e.g. "1-2,5" (empty again when every lecture is picked).
    func toggleLecture(_ index: Int) {
        guard let c = course, let n = c.lectureNumbers[index] else { return }
        let all = Set(c.lectureNumbers.compactMap { $0 })
        var picked = rangeNumbers ?? all
        if picked.contains(n) { picked.remove(n) } else { picked.insert(n) }
        picked.formIntersection(all)
        if picked == all { lectureRange = ""; return }
        guard !picked.isEmpty else { lectureRange = ""; return }
        var runs: [(Int, Int)] = []
        for k in picked.sorted() {
            if let last = runs.last, k == last.1 + 1 { runs[runs.count - 1].1 = k } else { runs.append((k, k)) }
        }
        lectureRange = runs.map { $0.0 == $0.1 ? "\($0.0)" : "\($0.0)-\($0.1)" }.joined(separator: ",")
    }

    var unitsToRun: Int {
        guard let c = course else { return 0 }
        let lectures = c.lectures.indices.filter(isLectureSelected).count
        return lectures + (withExercises && rangeNumbers == nil ? c.exercises.count : 0)
    }

    // MARK: Python environment

    func checkEnvironment() {
        env = .checking
        let python = Paths.venvPython
        guard FileManager.default.isExecutableFile(atPath: python.path) else { env = .missing; installEnvironment(); return }
        Task.detached {
            let ok = Self.runQuick(python.path, ["-c", "import anthropic, pypdf, pypdfium2, fpdf, uharfbuzz, yaml, dotenv, matplotlib"])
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
        panel.message = "בחר תיקיית קורס שמכילה תיקיית הרצאות / Lectures (ואופציונלית תרגולים, תמלולים, מבחנים)"
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK, let url = panel.url { selectCourse(url) }
    }

    func selectCourse(_ url: URL) {
        course = CourseScan.scan(url)
        recentCourses.removeAll { $0 == url.path }
        recentCourses.insert(url.path, at: 0)
        recentCourses = Array(recentCourses.prefix(6))
        UserDefaults.standard.set(recentCourses, forKey: "recentCourses")
        lectureRange = ""
        if course?.exams == 0 { withTests = false }
        if course?.exercises.isEmpty == true { withExercises = false }
    }

    func rescan() { if let c = course { course = CourseScan.scan(c.url) } }

    // MARK: Running

    func start() {
        var args: [String] = []
        if withExercises { args.append("--with-exercises") }
        if withTests { args.append("--with-tests") }
        if noCache { args.append("--no-cache") }
        let range = lectureRange.trimmingCharacters(in: .whitespaces)
        if !range.isEmpty { args += ["--lectures", range] }
        let extra = instructions.trimmingCharacters(in: .whitespacesAndNewlines)
        if !extra.isEmpty { args += ["--instructions", extra] }
        launch(args, kind: range.isEmpty ? "מסכם" : "מסכם הרצאות \(range)")
    }

    /// One PDF of the whole course from what's already summarized: no Claude calls, no cost.
    func combine() {
        launch(["--combine"] + (withTests ? ["--with-tests"] : []) + (withExercises ? ["--with-exercises"] : []),
               kind: "מאחד ל-PDF אחד")
    }

    private func launch(_ extraArgs: [String], kind: String) {
        guard let course, course.isValid, env == .ready, let key = Keychain.load() else { return }
        log = []
        totalUnits = 0
        chapters = [:]
        globalStep = "מתחיל..."
        buildingPDF = false
        wrotePath = nil
        copiedPath = nil
        startedAt = Date()
        runCost = 0
        runKind = kind
        run = .running

        let args = [Paths.engine.appendingPathComponent("main.py").path,
                    "--course-dir", course.url.path,
                    "--model", model] + extraArgs

        let p = Process()
        p.executableURL = Paths.venvPython
        p.arguments = args
        p.currentDirectoryURL = Paths.engine
        var envVars = ProcessInfo.processInfo.environment
        envVars["ANTHROPIC_API_KEY"] = key
        envVars["COURSE_SUMMARIZER_DATA"] = Paths.outputRoot.path   // caches + cost log, outside the app bundle
        envVars["PYTHONUNBUFFERED"] = "1"
        envVars["PYTHONDONTWRITEBYTECODE"] = "1"   // keep the signed bundle untouched
        envVars["MPLCONFIGDIR"] = Paths.support.appendingPathComponent("mpl").path
        // GUI apps start with a bare PATH; LibreOffice/ffmpeg from Homebrew live here.
        envVars["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        p.environment = envVars
        attachOutput(to: p)
        p.terminationHandler = { proc in
            Task { @MainActor in self.finish(status: proc.terminationStatus) }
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

    private func finish(status: Int32) {
        process = nil
        flushBuffer()
        reloadCosts()
        rescan()
        if run == .cancelled { notify("הריצה בוטלה", course?.name ?? ""); return }
        if status == 0, let pdf = copiedPath ?? wrotePath {
            for k in chapters.keys { chapters[k]?.done = true }
            run = .finished(pdf)
            outputs.removeAll { $0.path == pdf.path }
            outputs.insert(OutputItem(path: pdf.path, course: course?.name ?? "", date: Date()), at: 0)
            outputs = Array(outputs.prefix(8))
            if let d = try? JSONEncoder().encode(outputs) { UserDefaults.standard.set(d, forKey: "outputs") }
            notify("הסיכום מוכן ✨", "\(course?.name ?? "") • עלות \(Self.money(runCost)) — לחץ לפתיחה", pdf: pdf)
        } else {
            let lastError = log.last { $0.contains("Error") || $0.contains("error:") || $0.hasPrefix("Couldn't") || $0.hasPrefix("Nothing") }
                ?? log.last ?? "קוד יציאה \(status)"
            run = .failed(Self.friendlyError(lastError))
            notify("הריצה נכשלה", Self.friendlyError(lastError))
        }
    }

    static func friendlyError(_ line: String) -> String {
        let l = line.lowercased()
        if l.contains("credit balance") { return "אין מספיק קרדיט בחשבון Anthropic. טען קרדיט ב-console.anthropic.com" }
        if l.contains("authentication") || l.contains("401") || l.contains("invalid x-api-key") { return "מפתח ה-API שגוי. עדכן אותו בהגדרות." }
        if l.contains("rate limit") || l.contains("429") { return "חריגה ממגבלת קצב — נסה שוב בעוד כמה דקות." }
        if l.contains("no pdfs found") { return "לא נמצאו קבצי הרצאה בתיקיות ההרצאות/התרגולים." }
        if l.contains("nothing to combine") { return "אין עדיין מה לאחד — סכם קודם כמה הרצאות." }
        if l.contains("--lectures") { return "טווח ההרצאות לא תקין או שאין הרצאות בטווח הזה. דוגמאות: 3, 3-5, 5-" }
        if l.contains("is it open in a pdf reader") { return "קובץ הסיכום פתוח בתוכנה אחרת — סגור אותו והרץ שוב (המטמון יהפוך את זה למהיר)." }
        if l.contains("install powerpoint") { return "לא הצלחתי להמיר מצגת PowerPoint ל-PDF. שמור את המצגת כ-PDF בתיקיית ההרצאות ונסה שוב." }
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
        var line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return }
        if line.hasPrefix("@@USAGE@@ ") {
            if let d = line.dropFirst(10).data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
               let c = obj["cost_usd"] as? Double { runCost = c }
            return
        }
        log.append(line)
        if log.count > 3000 { log.removeFirst(log.count - 3000) }

        // "[3] Writing topics ..." -> chapter 3 (src/log.py tags each chapter's lines).
        if line.hasPrefix("["), let close = line.firstIndex(of: "]"),
           let n = Int(line[line.index(after: line.startIndex)..<close]) {
            line = line[line.index(after: close)...].trimmingCharacters(in: .whitespaces)
            handleChapter(n, line)
            return
        }

        if line.hasPrefix("Course:"), let r = line.range(of: "units: "),
           let v = Int(line[r.upperBound...].prefix { $0.isNumber }) {
            totalUnits = v
        } else if line.hasPrefix("[course_context]") {
            globalStep = "קורא את כל חומר הקורס..."
        } else if line.hasPrefix("Transcripts:") {
            globalStep = "נמצאו תמלולים"
        } else if line.hasPrefix("converting ") {
            globalStep = "ממיר מצגת ל-PDF..."
        } else if line.hasPrefix("[pipeline] Uploading") {
            globalStep = "מעלה מבחנים קודמים..."
        } else if line.hasPrefix("Building the PDF") {
            buildingPDF = true
            globalStep = "מרכיב את ה-PDF..."
        } else if line.hasPrefix("Done. Wrote: ") {
            wrotePath = URL(fileURLWithPath: String(line.dropFirst("Done. Wrote: ".count)))
        } else if line.hasPrefix("Copied to: ") {
            copiedPath = URL(fileURLWithPath: String(line.dropFirst("Copied to: ".count)))
        }
    }

    /// The integers in a line, in order: "Part 1/2:" -> [1, 2].
    private static func ints(_ s: String) -> [Int] {
        s.split { !$0.isNumber }.compactMap { Int($0) }
    }

    private func handleChapter(_ n: Int, _ line: String) {
        var c = chapters[n] ?? ChapterProgress(name: "פרק \(n)")
        // Share of the chapter reached at `x` (0...1) through its current part.
        func through(_ x: Double) -> Double { (Double(c.part - 1) + x) / Double(max(c.parts, 1)) * 0.95 }

        if line.hasPrefix("[pipeline] Processing unit") {
            c.name = Self.quoted(line) ?? c.name
            c.step = "מתחיל"
            c.fraction = 0.02
        } else if line.hasPrefix("[pipeline] Using cached result") {
            c.name = Self.quoted(line) ?? c.name
            c.step = "מהמטמון"
            c.fraction = 0.95
        } else if line.hasPrefix("[pipeline] Finished unit") {
            c.name = Self.quoted(line) ?? c.name
            c.done = true
            c.step = "הושלם"
            c.fraction = 1
        } else if line.hasPrefix("Part "), case let v = Self.ints(line), v.count >= 2 {
            c.part = v[0]
            c.parts = v[1]
            let cached = line.hasSuffix("using cached result")
            c.step = cached ? "חלק \(c.part)/\(c.parts) מהמטמון" : "קורא חלק \(c.part)/\(c.parts)"
            c.fraction = through(cached ? 1 : 0.05)
        } else if line.hasPrefix("Agenda:") {
            c.step = "בונה תוכן עניינים"
            c.fraction = through(0.15)
        } else if line.hasPrefix("Planning") {
            c.step = "מתכנן את מבנה הסיכום"
            c.fraction = through(0.25)
        } else if line.hasPrefix("Writing topics"), case let v = Self.ints(line), v.count >= 3 {
            c.step = "כותב נושאים \(v[0])–\(v[1]) מתוך \(v[2])"
            c.fraction = max(c.fraction, through(0.25 + 0.65 * Double(v[1]) / Double(max(v[2], 1))))
        } else if line.hasPrefix("Writing glossary") {
            c.step = "כותב מילון מושגים"
            c.fraction = through(0.95)
        } else if line.hasPrefix("Looking for a past-exam") {
            c.step = "מחפש שאלה ממבחנים קודמים"
            c.fraction = 0.96
        } else if line.hasPrefix("[retry]") || line.hasPrefix("[continue]") {
            c.step = "ממשיך אחרי הפסקה בחיבור..."
        } else {
            return
        }
        chapters[n] = c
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
