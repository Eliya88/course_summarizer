import SwiftUI

struct TranscribeScreen: View {
    @EnvironmentObject var model: AppModel
    @EnvironmentObject var tr: TranscribeModel
    @State private var advanced = false
    @State private var showLog = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("תמלול הקלטות על שרת ה-GPU").font(.title2.bold())
                Text("ההקלטות עולות לקלאסטר של האוניברסיטה, מתומללות שם ב-Whisper עברי (ivrit.ai) על GPU, והתמלול נשמר אצלך בתיקיית התמלולים של הקורס — ומשם נכנס אוטומטית לסיכום.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)

                steps
                clusterCard
                recordingsCard
            }
            .padding(24)
            .frame(maxWidth: 820, alignment: .leading)
        }
        .onAppear {
            tr.autoConnect()
            tr.refresh(course: model.course?.url)
        }
        .onChange(of: model.course?.url) { _, url in tr.refresh(course: url) }
    }

    private var steps: some View {
        HStack(alignment: .top, spacing: 12) {
            StepTile(n: 1, title: "מתחברים ל-VPN", text: "של האוניברסיטה. זה הכל — אין צורך ב-sinteractive, האפליקציה שולחת את העבודות לבד.", done: tr.clusterOK == true)
            StepTile(n: 2, title: "הגדרה חד-פעמית", text: "\"הגדר קלאסטר\" מעלה את הקוד ומוריד את מודל התמלול (~3GB, 10–30 דק׳).", done: tr.clusterOK == true)
            StepTile(n: 3, title: "תמלול", text: "שמים את ההקלטות בתיקייה הקלטות / Recordings בקורס ולוחצים תמלל.", done: false)
        }
    }

    // MARK: Cluster

    private var clusterCard: some View {
        Card {
            HStack {
                Label("חיבור לקלאסטר", systemImage: "server.rack").font(.headline)
                Spacer()
                if let ok = tr.clusterOK {
                    Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle.fill").foregroundStyle(ok ? .green : .red)
                }
            }
            Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 8) {
                GridRow {
                    Text("שרת (SSH host)")
                    HStack {
                        field("cluster-login", $tr.host)
                        if !tr.sshHosts.isEmpty {
                            Menu {
                                ForEach(tr.sshHosts, id: \.self) { h in Button(h) { tr.host = h } }
                            } label: { Image(systemName: "list.bullet") }
                            .menuStyle(.borderlessButton).fixedSize()
                            .help("שרתים מתוך ~/.ssh/config")
                        }
                    }
                }
                GridRow { Text("שם משתמש"); field("לא חובה", $tr.user) }
                GridRow { Text("קובץ מפתח"); field("לא חובה", $tr.key) }
            }
            Text("שם המשתמש בקלאסטר ומפתח ה-SSH כבר מוגדרים אצלך במק תחת השם שבשדה \"שרת\", כך שלא חייבים למלא אותם — מספיק שה-VPN מחובר. החיבור נבדק אוטומטית כשנכנסים ללשונית.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup("הגדרות מתקדמות (Slurm)", isExpanded: $advanced) {
                Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 8) {
                    GridRow { Text("תיקייה בקלאסטר"); field("transcription", $tr.folder) }
                    GridRow { Text("תיקיית אודיו"); field("audio", $tr.audio) }
                    GridRow { Text("Partition"); field("ריק = ברירת המחדל (sinfo -s)", $tr.partition) }
                    GridRow { Text("GPU מועדף"); field("ריק = כל GPU, למשל rtx_3090", $tr.preferGPU) }
                    GridRow { Text("GPU חלופי"); field("אם המועדף לא פנוי תוך דקה", $tr.fallbackGPU) }
                    GridRow { Text("צמתים להחרגה"); field("מופרדים בפסיק", $tr.exclude) }
                    GridRow { Text("סביבת conda"); field("ריק = ~/.conda/envs/whisper", $tr.condaEnv) }
                }
                .padding(.top, 6)
            }
            .font(.callout)
            HStack {
                Button { tr.check() } label: { Label("בדוק חיבור", systemImage: "antenna.radiowaves.left.and.right") }
                Button { tr.setUpCluster() } label: { Label("הגדר קלאסטר (פעם אחת)", systemImage: "square.and.arrow.up.on.square") }
                    .help("מעלה את הקוד לקלאסטר, יוצר סביבת Python ומוריד את מודל Whisper העברי. בטוח להריץ שוב אחרי עדכון.")
                Spacer()
                if ["check", "setup", "save"].contains(tr.busy) { ProgressView().controlSize(.small) }
            }
            .disabled(!tr.busy.isEmpty && tr.busy != "list")
            if !tr.clusterStatus.isEmpty {
                Text(tr.clusterStatus).font(.callout)
                    .foregroundStyle(tr.clusterOK == false ? .red : .primary)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
            if tr.clusterOK == false {
                Text("טיפים: ודא שה-VPN מחובר ושאפשר להתחבר בטרמינל עם ‎ssh \(tr.host.isEmpty ? "cluster-login" : tr.host)‎ בלי סיסמה. אם אין לך מפתח SSH: ssh-keygen -t ed25519 ואז ssh-copy-id לשרת (פעם אחת, עם הסיסמה).")
                    .font(.caption).foregroundStyle(.secondary).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func field(_ placeholder: String, _ text: Binding<String>) -> some View {
        TextField(placeholder, text: text)
            .textFieldStyle(.roundedBorder)
            .environment(\.layoutDirection, .leftToRight)
            .frame(maxWidth: 360)
    }

    // MARK: Recordings

    private var recordingsCard: some View {
        Card {
            HStack {
                Label("הקלטות לתמלול", systemImage: "waveform").font(.headline)
                if let c = model.course { Text("• \(c.name)").foregroundStyle(.secondary) }
                Spacer()
                Button { tr.refresh(course: model.course?.url) } label: { Image(systemName: "arrow.clockwise") }
                    .buttonStyle(.borderless).disabled(tr.isRunning).help("רענן")
            }
            if model.course == nil {
                Text("בחר קורס בלשונית סיכום.").foregroundStyle(.secondary)
            } else if tr.recordings.isEmpty {
                Text("אין הקלטות שמחכות לתמלול. שים קבצי ‎.mp4 / .m4a / .mp3‎ בתיקייה הקלטות (או Recordings) בתוך תיקיית הקורס. הקלטה שכבר יש לידה קובץ ‎.srt‎ נחשבת מתומללת.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Button { if let c = model.course { model.reveal(c.url) } } label: { Label("פתח את תיקיית הקורס", systemImage: "folder") }
            } else {
                if tr.isRunning {
                    ProgressView(value: tr.overall).tint(.orange)
                }
                VStack(spacing: 4) {
                    ForEach(tr.recordings) { r in row(r) }
                }
                HStack {
                    if tr.isRunning {
                        Button(role: .destructive) { tr.stop() } label: { Label("עצור", systemImage: "stop.fill") }
                        Text("עבודות שכבר רצות בקלאסטר ממשיכות; לחיצה חוזרת על תמלל תמשיך מאותה נקודה.")
                            .font(.caption).foregroundStyle(.secondary)
                    } else {
                        Button { if let c = model.course { tr.transcribe(course: c.url) } } label: {
                            Label("תמלל \(tr.recordings.count) הקלטות", systemImage: "waveform.badge.mic")
                        }
                        .buttonStyle(.borderedProminent).tint(.orange)
                        .disabled(!tr.busy.isEmpty && tr.busy != "list")
                        Text("עד 3 הקלטות במקביל, כל אחת על GPU משלה.").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if !tr.runMessage.isEmpty {
                Text(tr.runMessage).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
            if !tr.log.isEmpty {
                DisclosureGroup("יומן", isExpanded: $showLog) { LogView(lines: tr.log) }.font(.caption)
            }
        }
    }

    private func row(_ r: TranscribeModel.Recording) -> some View {
        HStack(spacing: 10) {
            Group {
                if r.done { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                else if r.failed { Image(systemName: "xmark.circle.fill").foregroundStyle(.red) }
                else if tr.isRunning { ProgressView().controlSize(.small) }
                else { Image(systemName: "circle").foregroundStyle(.tertiary) }
            }
            .frame(width: 18)
            Image(systemName: "film").foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text(r.name).lineLimit(1)
                if tr.isRunning || r.done || r.failed {
                    Text(r.status).font(.caption).foregroundStyle(r.failed ? .red : .secondary).lineLimit(1)
                }
            }
            Spacer()
            if tr.isRunning && !r.done && !r.failed {
                ProgressView(value: r.fraction).frame(width: 120)
            } else {
                Text(ByteCountFormatter.string(fromByteCount: Int64(r.size), countStyle: .file))
                    .font(.caption).foregroundStyle(.tertiary)
            }
        }
        .padding(.vertical, 4).padding(.horizontal, 8)
    }
}

struct StepTile: View {
    let n: Int, title: String, text: String, done: Bool
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                ZStack {
                    Circle().fill(done ? Color.green : Color.orange).frame(width: 22, height: 22)
                    if done { Image(systemName: "checkmark").font(.caption.bold()).foregroundStyle(.white) }
                    else { Text("\(n)").font(.caption.bold()).foregroundStyle(.white) }
                }
                Text(title).font(.subheadline.bold())
            }
            Text(text).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.quaternary.opacity(0.5)))
    }
}
