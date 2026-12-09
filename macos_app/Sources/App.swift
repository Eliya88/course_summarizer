import AppKit
import SwiftUI
import UserNotifications

/// The big window. Built in AppKit so we control exactly when it appears:
/// while it's open the app shows in the Dock / Cmd-Tab; closing it puts the
/// app back to living only in the menu bar.
@MainActor
final class WindowManager: NSObject, NSWindowDelegate {
    static let shared = WindowManager()
    private var window: NSWindow?

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 620),
                             styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                             backing: .buffered, defer: false)
            w.title = "Course Summarizer"
            w.titlebarAppearsTransparent = true
            w.minSize = NSSize(width: 760, height: 520)
            w.isReleasedWhenClosed = false
            w.contentView = NSHostingView(rootView: MainWindowView()
                .environmentObject(AppModel.shared)
                .environment(\.layoutDirection, .rightToLeft))
            w.center()
            w.setFrameAutosaveName("MainWindow")
            w.delegate = self
            window = w
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        UNUserNotificationCenter.current().delegate = self
        // Opened by hand (Finder, Spotlight, Launchpad) -> show the window.
        // Started at login -> stay quietly in the menu bar.
        let event = NSAppleEventManager.shared().currentAppleEvent
        let atLogin = event?.eventID == kAEOpenApplication &&
            event?.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
        if !atLogin { WindowManager.shared.show() }
    }

    // Opening the app again while it's already running (Spotlight, Dock click).
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        WindowManager.shared.show()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // Show banners even though we're the "active" app.
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }

    // Clicking the "ready" notification opens the PDF.
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        if let path = response.notification.request.content.userInfo["pdf"] as? String {
            NSWorkspace.shared.open(URL(fileURLWithPath: path))
        }
        completionHandler()
    }
}

@main
struct CourseSummarizerApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var model = AppModel.shared

    var body: some Scene {
        MenuBarExtra {
            PanelView()
                .environmentObject(model)
                .environment(\.layoutDirection, .rightToLeft)
        } label: {
            MenuBarLabel().environmentObject(model)
        }
        .menuBarExtraStyle(.window)
    }
}

struct MenuBarLabel: View {
    @EnvironmentObject var model: AppModel
    @ObservedObject private var up = UpdateModel.shared
    var body: some View {
        switch model.run {
        case .running:
            HStack(spacing: 3) {
                Image(systemName: "graduationcap.fill")
                Text("\(Int(model.progress * 100))%").monospacedDigit()
            }
        case .failed:
            Image(systemName: "exclamationmark.triangle")
        default:
            if up.hasUpdate {
                // the cap with a small arrow: there's an update waiting
                HStack(spacing: 1) {
                    Image(systemName: "graduationcap")
                    Image(systemName: "arrow.down.circle.fill").font(.system(size: 8))
                }
            } else {
                Image(systemName: "graduationcap")
            }
        }
    }
}
