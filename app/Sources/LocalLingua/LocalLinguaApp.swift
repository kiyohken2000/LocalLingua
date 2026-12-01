import AppKit
import SwiftUI
import UserNotifications

final class AppDelegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    var engine: EngineClient?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        if Bundle.main.bundleIdentifier != nil {
            let center = UNUserNotificationCenter.current()
            center.delegate = self
            center.requestAuthorization(options: [.alert, .sound]) { _, _ in }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        // closing stdin lets the engine stop the running job at its next unit; it resumes next launch
        MainActor.assumeIsolated {
            engine?.stop()
            ControlServer.shared.stop()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }
}

@main
struct LocalLinguaApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var engine = EngineClient()
    @AppStorage("watchAutoStart") private var watchAutoStart = false
    @AppStorage("watchInbox") private var watchInbox = ""
    @AppStorage("watchOutbox") private var watchOutbox = ""

    var body: some Scene {
        Window("LocalLingua", id: "main") {
            ContentView()
                .environmentObject(engine)
                .frame(minWidth: 820, minHeight: 540)
                .onAppear {
                    delegate.engine = engine
                    engine.start()
                    if ControlServer.requested { ControlServer.shared.start(engine: engine) }
                }
                .onChange(of: engine.connected) { _, connected in
                    if connected && watchAutoStart && !watchInbox.isEmpty && !watchOutbox.isEmpty && !engine.watching {
                        engine.startWatch(inbox: watchInbox, outbox: watchOutbox)
                    }
                }
        }
        .commands {
            CommandGroup(replacing: .newItem) {}
        }

        Settings {
            SettingsView().environmentObject(engine)
        }

        MenuBarExtra {
            MenuBarContent().environmentObject(engine)
        } label: {
            Image(systemName: engine.jobs.contains { $0.status == "running" } ? "character.bubble.fill" : "character.bubble")
        }
    }
}

struct MenuBarContent: View {
    @EnvironmentObject var engine: EngineClient
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        let running = engine.jobs.filter { $0.status == "running" }
        let waiting = engine.jobs.filter { $0.status == "queued" }.count
        if let r = running.first {
            Text("処理中：\(r.file)")
            if let f = r.fraction { Text("\(r.stageTitle) \(Int(f * 100))%") }
        } else {
            Text(engine.connected ? "待機中" : "エンジン未接続")
        }
        Text("待ち：\(waiting) 件")
        if engine.watching { Text("フォルダ監視中") }
        Divider()
        Button(engine.paused ? "キューを再開" : "キューを一時停止") { engine.paused ? engine.resume() : engine.pause() }
        Button("ウインドウを開く") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }
        Divider()
        Button("LocalLinguaを終了") { NSApp.terminate(nil) }
    }
}
