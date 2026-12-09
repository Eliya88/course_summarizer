import AppKit
import Foundation
import UserNotifications

/// The Transcribe tab: runs transcribe_cli.py (which wraps src/transcribe.py) and
/// reads its "@@TAG@@ json" lines. Recordings are transcribed on the university's
/// Slurm GPU cluster over ssh; the .txt lands in the course's Transcripts folder,
/// where the summarizer picks it up.
@MainActor
final class TranscribeModel: ObservableObject {
    static let shared = TranscribeModel()

    struct Recording: Identifiable {
        var id: String { path }
        let path: String
        let name: String
        let size: Int
        var status = "ממתין"
        var fraction: Double = 0
        var failed = false
        var done = false
    }

    // Cluster settings (saved by src/settings.py in the app's data folder).
    @Published var host = ""
    @Published var user = ""
    @Published var key = ""
    @Published var folder = "transcription"
    @Published var audio = "audio"
    @Published var partition = ""
    @Published var preferGPU = ""
    @Published var fallbackGPU = ""
    @Published var exclude = ""
    @Published var condaEnv = ""
    @Published var sshHosts: [String] = []

    @Published var busy = ""                  // what's running now: "", "check", "setup", "list", "run"
    @Published var clusterStatus = ""         // last answer from check/setup
    @Published var clusterOK: Bool?
    @Published var recordings: [Recording] = []
    @Published var runMessage = ""
    @Published var log: [String] = []

    private var process: Process?
    private var buffer = Data()

    init() {
        sshHosts = Self.readSSHHosts()
        loadConfig()
    }

    var isRunning: Bool { busy == "run" }
    var overall: Double {
        guard !recordings.isEmpty else { return 0 }
        return recordings.reduce(0) { $0 + ($1.done ? 1 : $1.fraction) } / Double(recordings.count)
    }

    // MARK: Settings

    /// Hosts from ~/.ssh/config, so the user can pick the alias they already use.
    static func readSSHHosts() -> [String] {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".ssh/config")
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        var out: [String] = []
        for line in text.split(separator: "\n") {
            let parts = line.trimmingCharacters(in: .whitespaces).split(separator: " ", omittingEmptySubsequences: true)
            guard parts.first?.lowercased() == "host" else { continue }
            for name in parts.dropFirst() where !name.contains("*") && !name.contains("?") && !out.contains(String(name)) {
                out.append(String(name))
            }
        }
        return out
    }

    func loadConfig(then next: (() -> Void)? = nil) {
        runCLI(["config"], busyAs: nil) { tag, json in
            guard tag == "CONFIG", let d = json as? [String: Any] else { return }
            self.apply(d)
            if self.host.isEmpty, let guess = self.sshHosts.first(where: { $0.contains("slurm") || $0.contains("cluster") || $0.contains("login") }) {
                self.host = guess
            }
        } onExit: { _ in next?() }
    }

    /// Opening the Transcribe tab: reload the saved settings and connect, so with the VPN up
    /// the tab is ready without pressing anything. Only reads; nothing is saved here.
    func autoConnect() {
        guard busy.isEmpty else { return }
        loadConfig {
            guard !self.host.isEmpty, self.busy.isEmpty else { return }
            self.clusterOK = nil
            self.clusterStatus = "מתחבר לקלאסטר..."
            self.runCLI(["check"], busyAs: "check") { tag, json in
                if tag == "RESULT", let d = json as? [String: Any] {
                    self.clusterOK = d["ok"] as? Bool
                    self.clusterStatus = Self.hebrew(d["message"] as? String ?? "")
                }
            }
        }
    }

    private func apply(_ d: [String: Any]) {
        host = d["host"] as? String ?? host
        user = d["user"] as? String ?? user
        key = d["key"] as? String ?? key
        folder = d["folder"] as? String ?? folder
        audio = d["audio"] as? String ?? audio
        partition = d["partition"] as? String ?? partition
        preferGPU = d["prefer_gpu"] as? String ?? preferGPU
        fallbackGPU = d["fallback_gpu"] as? String ?? fallbackGPU
        exclude = d["exclude"] as? String ?? exclude
        condaEnv = d["env"] as? String ?? condaEnv
    }

    private var configPairs: [String] {
        ["host=\(host)", "user=\(user)", "key=\(key)", "folder=\(folder)", "audio=\(audio)",
         "partition=\(partition)", "prefer_gpu=\(preferGPU)", "fallback_gpu=\(fallbackGPU)",
         "exclude=\(exclude)", "env=\(condaEnv)"].map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// Saves the settings, then runs `next` (check / setup) once they're stored.
    private func saveThen(_ next: @escaping () -> Void) {
        runCLI(["config"] + configPairs, busyAs: "save") { tag, json in
            if tag == "CONFIG", let d = json as? [String: Any], let problems = d["problems"] as? [String], !problems.isEmpty {
                self.clusterOK = false
                self.clusterStatus = problems.joined(separator: " ")
            }
        } onExit: { status in
            if status == 0 && self.clusterOK != false { next() }
        }
    }

    func check() {
        clusterOK = nil
        clusterStatus = "מתחבר לקלאסטר..."
        saveThen {
            self.runCLI(["check"], busyAs: "check") { tag, json in
                if tag == "RESULT", let d = json as? [String: Any] {
                    self.clusterOK = d["ok"] as? Bool
                    self.clusterStatus = Self.hebrew(d["message"] as? String ?? "")
                }
            }
        }
    }

    func setUpCluster() {
        clusterOK = nil
        clusterStatus = "מתחבר לקלאסטר..."
        saveThen {
            self.runCLI(["setup"], busyAs: "setup") { tag, json in
                if tag == "STATUS", let s = json as? String {
                    self.clusterStatus = Self.hebrew(s)
                } else if tag == "RESULT", let d = json as? [String: Any] {
                    self.clusterOK = d["ok"] as? Bool
                    self.clusterStatus = Self.hebrew(d["message"] as? String ?? "")
                }
            }
        }
    }

    // MARK: Recordings

    func refresh(course: URL?) {
        guard let course, busy != "run" else { return }
        runCLI(["list", "--course", course.path], busyAs: "list") { tag, json in
            if tag == "LIST", let arr = json as? [[String: Any]] {
                self.recordings = arr.map { Recording(path: $0["path"] as? String ?? "", name: $0["name"] as? String ?? "",
                                                      size: $0["size"] as? Int ?? 0) }
            }
        }
    }

    func transcribe(course: URL) {
        runMessage = ""
        log = []
        saveThen {
            self.runCLI(["run", "--course", course.path] + self.recordings.map(\.path), busyAs: "run") { tag, json in
                switch tag {
                case "LIST":
                    if let arr = json as? [[String: Any]] {
                        self.recordings = arr.map { Recording(path: $0["path"] as? String ?? "", name: $0["name"] as? String ?? "",
                                                              size: $0["size"] as? Int ?? 0) }
                    }
                case "ROW":
                    guard let d = json as? [String: Any], let i = d["row"] as? Int, self.recordings.indices.contains(i) else { return }
                    let status = d["status"] as? String ?? ""
                    self.recordings[i].status = Self.hebrew(status)
                    if let f = d["fraction"] as? Double { self.recordings[i].fraction = f }
                    self.recordings[i].failed = status == "Failed"
                    self.recordings[i].done = (d["fraction"] as? Double) == 1.0
                case "RESULT":
                    if let d = json as? [String: Any] {
                        var msg = Self.hebrew(d["message"] as? String ?? "")
                        if let errs = d["errors"] as? [String: String], !errs.isEmpty {
                            msg += "\n" + errs.map { "\($0.key): \(Self.hebrew($0.value))" }.joined(separator: "\n")
                        }
                        self.runMessage = msg
                    }
                default: break
                }
            } onExit: { status in
                AppModel.shared.rescan()
                let done = self.recordings.filter(\.done).count
                if done > 0 {
                    self.notify("התמלול הסתיים", "\(done) הקלטות תומללו ונשמרו בתיקיית התמלולים")
                } else if status != 0 {
                    self.notify("התמלול לא הושלם", self.runMessage)
                }
            }
        }
    }

    func stop() {
        guard let p = process, p.isRunning else { return }
        p.interrupt()
        DispatchQueue.main.asyncAfter(deadline: .now() + 40) { if p.isRunning { p.terminate() } }
    }

    // MARK: Plumbing

    /// Runs transcribe_cli.py; `onTagged` gets each "@@TAG@@ payload" line (payload JSON-decoded
    /// when it is JSON), other lines go to the log.
    private func runCLI(_ args: [String], busyAs: String?,
                        onTagged: @escaping (String, Any) -> Void,
                        onExit: ((Int32) -> Void)? = nil) {
        guard FileManager.default.isExecutableFile(atPath: Paths.venvPython.path) else {
            clusterStatus = "סביבת Python עוד לא מוכנה"
            return
        }
        if busyAs != nil, let p = process, p.isRunning { return }
        let p = Process()
        p.executableURL = Paths.venvPython
        p.arguments = [Paths.engine.appendingPathComponent("transcribe_cli.py").path] + args
        p.currentDirectoryURL = Paths.engine
        var env = ProcessInfo.processInfo.environment
        env["COURSE_SUMMARIZER_DATA"] = Paths.outputRoot.path
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
        p.environment = env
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
                    self.handle(line, onTagged)
                }
            }
        }
        p.terminationHandler = { proc in
            Task { @MainActor in
                if !buf.isEmpty { self.handle(String(decoding: buf, as: UTF8.self), onTagged) }
                if busyAs != nil { self.busy = ""; self.process = nil }
                onExit?(proc.terminationStatus)
            }
        }
        do {
            try p.run()
            if let busyAs { busy = busyAs; process = p }
        } catch {
            clusterStatus = error.localizedDescription
        }
    }

    private func handle(_ raw: String, _ onTagged: (String, Any) -> Void) {
        let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return }
        if line.hasPrefix("@@"), let end = line.range(of: "@@ ", range: line.index(line.startIndex, offsetBy: 2)..<line.endIndex) {
            let tag = String(line[line.index(line.startIndex, offsetBy: 2)..<end.lowerBound])
            let payload = String(line[end.upperBound...])
            let json = (try? JSONSerialization.jsonObject(with: Data(payload.utf8), options: [.fragmentsAllowed])) ?? payload
            onTagged(tag, json)
            if tag != "STATUS" && tag != "ROW" { log.append(line) }
            return
        }
        log.append(line)
        if log.count > 2000 { log.removeFirst(log.count - 2000) }
    }

    private func notify(_ title: String, _ body: String) {
        let c = UNMutableNotificationContent()
        c.title = title
        c.body = body
        c.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }

    /// The engine speaks English; the common messages read better in Hebrew.
    static func hebrew(_ s: String) -> String {
        let l = s.lowercased()
        if l.hasPrefix("couldn't connect") && (l.contains("timed out") || l.contains("no route") || l.contains("could not resolve")) {
            return "לא הצלחתי להתחבר לקלאסטר. האם ה-VPN של האוניברסיטה מחובר?"
        }
        if l.contains("permission denied") {
            return "הקלאסטר דחה את ההתחברות (Permission denied). צריך מפתח SSH שמחובר בלי סיסמה — ראה הסבר למטה."
        }
        if l.contains("host key verification failed") {
            return "המק עוד לא מכיר את הקלאסטר. הרץ פעם אחת בטרמינל: ssh \(TranscribeModel.shared.host) ואשר עם yes."
        }
        let table: [(String, String)] = [
            ("Connected. The cluster folder is set up.", "מחובר ✓ הקלאסטר מוכן לתמלול."),
            ("Connected. Set up cluster is still running there (the model download takes 10-30 min); check again in a few minutes.",
             "מחובר. ההתקנה החד-פעמית עוד רצה בקלאסטר (הורדת המודל לוקחת 10–30 דק׳) — בדוק שוב בעוד כמה דקות."),
            ("Connected, but the Whisper env or model isn't there yet. Press Set up cluster.",
             "מחובר, אבל סביבת התמלול או המודל עוד לא מותקנים. לחץ \"הגדר קלאסטר\"."),
            ("Connected, but there's no transcription folder yet. Press Set up cluster.",
             "מחובר, אבל הקלאסטר עוד לא הוגדר. לחץ \"הגדר קלאסטר (פעם אחת)\"."),
            ("Converting to mp3", "ממיר ל-mp3"),
            ("Uploading the cluster code", "מעלה את הקוד לקלאסטר"),
            ("Uploading", "מעלה לקלאסטר"),
            ("Waiting for a GPU", "ממתין ל-GPU פנוי"),
            ("Transcribing on the GPU", "מתמלל על ה-GPU"),
            ("Downloading", "מוריד את התמלול"),
            ("Connection lost, retrying", "החיבור נפל — מנסה שוב (בדוק VPN)"),
            ("Stopped", "נעצר"),
            ("Failed", "נכשל"),
            ("Done", "הושלם ✓"),
            ("kept the existing .txt", "נשמר קובץ ה-txt הקיים"),
            ("Setting up:", "מתקין על הקלאסטר:"),
            ("Setup finished.", "ההתקנה הסתיימה."),
            ("Nothing to transcribe: every recording has a transcript.", "אין מה לתמלל — לכל ההקלטות יש כבר תמלול."),
        ]
        var out = s
        for (en, he) in table where out.contains(en) { out = out.replacingOccurrences(of: en, with: he) }
        if let r = out.range(of: #"^(\d+) of (\d+) transcribed\."#, options: .regularExpression) {
            let nums = out[r].split { !$0.isNumber }
            if nums.count >= 2 { out.replaceSubrange(r, with: "\(nums[0]) מתוך \(nums[1]) תומללו.") }
        }
        return out
    }
}
