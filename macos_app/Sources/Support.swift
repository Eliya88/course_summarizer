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
    let lectures: [String]
    let exercises: [String]
    let examsFolder: String?
    let exams: Int
    let cachedUnits: Int

    var name: String { url.lastPathComponent }
    var isValid: Bool { !lectures.isEmpty || !exercises.isEmpty }

    private static let lectureNames: Set<String> = ["lectures", "lecture", "slides", "הרצאות", "הרצאה", "שקפים", "מצגות"]
    private static let exerciseNames: Set<String> = ["exercises", "exercise", "exrecises", "tutorials", "tutorial",
                                                     "תרגולים", "תרגול", "תרגילים", "תרגיל"]
    private static let examNames: Set<String> = ["tests", "test", "exams", "exam", "past exams", "previous exams",
                                                 "מבחנים", "מבחנים קודמים", "בחינות"]

    static func scan(_ url: URL) -> CourseScan {
        let fm = FileManager.default
        let children = ((try? fm.contentsOfDirectory(at: url, includingPropertiesForKeys: [.isDirectoryKey])) ?? [])
            .sorted { $0.lastPathComponent < $1.lastPathComponent }

        func subdir(_ names: Set<String>) -> URL? {
            children.first {
                (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true &&
                names.contains($0.lastPathComponent.precomposedStringWithCanonicalMapping
                    .trimmingCharacters(in: .whitespaces).lowercased())
            }
        }
        func pdfs(_ dir: URL?) -> [String] {
            guard let dir else { return [] }
            return ((try? fm.contentsOfDirectory(atPath: dir.path)) ?? [])
                .filter { $0.lowercased().hasSuffix(".pdf") && !$0.hasPrefix("_") }
                .sorted { $0.localizedStandardCompare($1) == .orderedAscending }
        }
        let examsDir = subdir(examNames)
        let cacheDir = Paths.outputRoot.appendingPathComponent(url.lastPathComponent).appendingPathComponent("cache")
        let cached = ((try? fm.contentsOfDirectory(atPath: cacheDir.path)) ?? []).filter { $0.hasPrefix("unit_") }.count

        return CourseScan(url: url,
                          lectures: pdfs(subdir(lectureNames)),
                          exercises: pdfs(subdir(exerciseNames)),
                          examsFolder: examsDir?.lastPathComponent,
                          exams: pdfs(examsDir).count,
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
