import Foundation
import Security

/// Paths the app uses. The Python engine ships inside the .app bundle
/// (read-only); the venv, output and cache live in Application Support.
enum Paths {
    static let support: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("CourseSummarizer", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()
    static var venvPython: URL { support.appendingPathComponent("venv/bin/python") }
    static var outputRoot: URL { support.appendingPathComponent("output", isDirectory: true) }
    static var engine: URL { Bundle.main.resourceURL!.appendingPathComponent("engine", isDirectory: true) }
    static var setupScript: URL { Bundle.main.resourceURL!.appendingPathComponent("setup_env.sh") }
}

/// API key lives in the login Keychain, never in a plain file.
enum Keychain {
    private static let service = "com.coursesummarizer.app"
    private static let account = "ANTHROPIC_API_KEY"

    static func load() -> String? {
        let q: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    @discardableResult
    static func save(_ key: String) -> Bool {
        delete()
        let q: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecValueData as String: Data(key.utf8),
        ]
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    static func delete() {
        let q: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(q as CFDictionary)
    }
}

/// Mirrors src/config.py's folder discovery so the panel can show what a
/// run will cover before anything is sent to Claude.
struct CourseScan: Equatable {
    let url: URL
    let lectures: [String]          // .pdf / .pptx / .ppt, natural order
    let exercises: [String]
    let examsFolder: String?
    let exams: Int
    let transcriptsFolder: String?
    let transcripts: [String]       // .txt stems
    let cachedUnits: Int

    var name: String { url.lastPathComponent }
    var isValid: Bool { !lectures.isEmpty || !exercises.isEmpty || !transcripts.isEmpty }
    var decks: Int { lectures.filter { !$0.lowercased().hasSuffix(".pdf") }.count }

    /// Each lecture's number, like src/config.py's lecture_numbers: the number its name starts with
    /// ("L3 - Intro.pdf", "Lecture 3.pdf", "הרצאה 3.pdf" are 3), else its place in the list.
    var lectureNumbers: [Int?] {
        lectures.enumerated().map { i, f in Self.lectureKeys((f as NSString).deletingPathExtension).first ?? (i + 1) }
    }

    /// Lectures that have a transcript joined to them (same lecture number).
    func hasTranscript(_ lecture: String) -> Bool {
        let keys = Set(Self.lectureKeys((lecture as NSString).deletingPathExtension))
        return transcripts.contains { !keys.isDisjoint(with: Self.lectureKeys($0)) }
    }

    private static let lectureNames: Set<String> = ["lectures", "lecture", "slides", "הרצאות", "הרצאה", "שקפים", "מצגות"]
    private static let exerciseNames: Set<String> = ["exercises", "exercise", "exrecises", "tutorials", "tutorial",
                                                     "תרגולים", "תרגול", "תרגילים", "תרגיל"]
    private static let examNames: Set<String> = ["tests", "test", "exams", "exam", "past exams", "previous exams",
                                                 "מבחנים", "מבחנים קודמים", "בחינות"]
    private static let transcriptNames: Set<String> = ["transcript", "transcripts", "transcipts", "תמלול", "תמלולים"]
    private static let slideSuffixes = ["pdf", "pptx", "ppt"]   // a PDF wins over a same-named deck

    private static func norm(_ s: String) -> String {
        s.precomposedStringWithCanonicalMapping.trimmingCharacters(in: .whitespaces).lowercased()
    }

    /// src/config.py _lecture_keys: "L1 - Intro" / "Lecture 1" / "הרצאה 1" -> [1], "L1-3" -> [1,2,3],
    /// "L1,3" -> [1,3]; no leading number -> [].
    private static let keyPattern = try! NSRegularExpression(
        pattern: #"^\s*(?:L(?:ec(?:ture)?)?|lesson|class|week|הרצאה|שיעור|שבוע)?\s*[_.#-]?\s*(\d+(?:[-,]L?\d+)*)"#,
        options: [.caseInsensitive])

    static func lectureKeys(_ stem: String) -> [Int] {
        let ns = stem as NSString
        guard let m = keyPattern.firstMatch(in: stem, range: NSRange(location: 0, length: ns.length)) else { return [] }
        let spec = ns.substring(with: m.range(at: 1))
        var keys: [Int] = []
        for piece in spec.split(separator: ",") {
            let ends = piece.split(separator: "-").compactMap { Int($0.trimmingCharacters(in: CharacterSet(charactersIn: "Ll"))) }
            guard let a = ends.first else { continue }
            let b = ends.last ?? a
            keys += a <= b ? Array(a...b) : [a]
        }
        return keys
    }

    static func scan(_ url: URL) -> CourseScan {
        let fm = FileManager.default
        let children = ((try? fm.contentsOfDirectory(at: url, includingPropertiesForKeys: [.isDirectoryKey])) ?? [])
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
        func isDir(_ u: URL) -> Bool { (try? u.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true }

        func subdir(_ names: Set<String>) -> URL? {
            children.first { isDir($0) && names.contains(norm($0.lastPathComponent)) }
        }
        func slides(_ dir: URL?) -> [String] {
            guard let dir else { return [] }
            var best: [String: String] = [:]
            for f in (try? fm.contentsOfDirectory(atPath: dir.path)) ?? [] {
                let ext = (f as NSString).pathExtension.lowercased()
                guard let rank = slideSuffixes.firstIndex(of: ext), !f.hasPrefix("_"), !f.hasPrefix("~$") else { continue }
                let key = (f as NSString).deletingPathExtension.lowercased()
                if let cur = best[key], let curRank = slideSuffixes.firstIndex(of: (cur as NSString).pathExtension.lowercased()),
                   curRank <= rank { continue }
                best[key] = f
            }
            return best.values.sorted { $0.localizedStandardCompare($1) == .orderedAscending }
        }
        func files(_ dir: URL?, ext: String) -> [String] {
            guard let dir else { return [] }
            return ((try? fm.contentsOfDirectory(atPath: dir.path)) ?? [])
                .filter { $0.lowercased().hasSuffix("." + ext) && !$0.hasPrefix("_") }
                .sorted { $0.localizedStandardCompare($1) == .orderedAscending }
        }
        // Transcripts: a Transcripts/תמלולים folder anywhere under the course.
        // Like config.py: every match under the course, sorted by path, first one wins.
        var found: [URL] = []
        if let walker = fm.enumerator(at: url, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles]) {
            for case let u as URL in walker where isDir(u) && transcriptNames.contains(norm(u.lastPathComponent)) {
                found.append(u)
            }
        }
        let transcriptsDir = found.min { $0.path < $1.path }
        let examsDir = subdir(examNames)
        let cacheDir = Paths.outputRoot.appendingPathComponent(url.lastPathComponent).appendingPathComponent("cache")
        let cached = ((try? fm.contentsOfDirectory(atPath: cacheDir.path)) ?? []).filter { $0.hasPrefix("unit_") }.count

        return CourseScan(url: url,
                          lectures: slides(subdir(lectureNames)),
                          exercises: slides(subdir(exerciseNames)),
                          examsFolder: examsDir?.lastPathComponent,
                          exams: files(examsDir, ext: "pdf").count,
                          transcriptsFolder: transcriptsDir?.lastPathComponent,
                          transcripts: files(transcriptsDir, ext: "txt").map { ($0 as NSString).deletingPathExtension },
                          cachedUnits: cached)
    }
}

struct ClaudeModel: Identifiable, Hashable {
    let id: String
    let label: String
    let note: String
    static let all: [ClaudeModel] = [
        .init(id: "claude-haiku-5-5", label: "Haiku 5.5", note: "מהיר וזול — ברירת מחדל"),
        .init(id: "claude-sonnet-5-5", label: "Sonnet 5.5", note: "איכות גבוהה יותר, יקר יותר"),
        .init(id: "claude-opus-5-5", label: "Opus 5.5", note: "הכי מעמיק, הכי יקר"),
    ]
}

struct OutputItem: Codable, Identifiable, Hashable {
    var id: String { path }
    let path: String
    let course: String
    let date: Date
}

/// One line of output/usage_log.jsonl, written by src/usage.py per run.
struct CostRecord: Codable, Identifiable, Hashable {
    var id: String { date + courseDir }
    let date: String
    let course: String
    let courseDir: String
    let model: String
    let status: String
    let durationS: Int
    let pdf: String?
    let calls: Int
    let inputTokens: Int
    let outputTokens: Int
    let cacheWriteTokens: Int
    let cacheReadTokens: Int
    let costUsd: Double
    let units: [String: Double]

    enum CodingKeys: String, CodingKey {
        case date, course, model, status, pdf, calls, units
        case courseDir = "course_dir", durationS = "duration_s", inputTokens = "input_tokens"
        case outputTokens = "output_tokens", cacheWriteTokens = "cache_write_tokens"
        case cacheReadTokens = "cache_read_tokens", costUsd = "cost_usd"
    }

    var parsedDate: Date {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f.date(from: date) ?? .distantPast
    }
    var modelLabel: String { ClaudeModel.all.first { $0.id == model }?.label ?? model }
    var statusLabel: String {
        switch status { case "done": return "הושלם"; case "cancelled": return "בוטל"; default: return "נכשל" }
    }
}

/// Mirrors src/config.py `_clean_unit_name`, so the window can match
/// progress lines to the chapter list.
func unitName(forPDF file: String, exercise: Bool) -> String {
    let stem = (file as NSString).deletingPathExtension
    let name = stem.replacingOccurrences(of: "_+", with: " ", options: .regularExpression)
        .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
        .trimmingCharacters(in: .whitespaces)
    return exercise ? name + " (Exercise)" : name
}
