import SwiftUI
import UIKit

struct FeatureTutorialView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @ObservedObject var model: AlpacaWorkspace
    @State private var report: String?
    @State private var mailUnavailable = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("Crier lets you trade, share or follow orders, and send fill alerts.")
                    tutorialSection("Connect a paper account", "From Setup & connections, choose a purpose, connect Alpaca and verify your Paper account before trying Live.")
                    tutorialSection("Trade and mirror", "Use Trade to review orders before submitting. A host chooses Trade / share and sends an invitation. A receiver chooses Follow trades, accepts it and verifies a separate Alpaca account before enabling entries.")
                    tutorialSection("Send fill alerts", "In Fill alerts, preview and enable Discord delivery for verified broker fills. Alerts never place orders.")
                    tutorialSection("Pause and recover", "Pause new follower entries or tap Stop all to stop this device. Putting the host app in the background can stop it from sending. Broker-accepted orders can remain working. Check Positions and Orders against your broker before resuming.")
                    Button("Report a Bug") {
                        mailUnavailable = false
                        let webullFailures = model.legacyRoute ? WebullHostController.supportFailures.entries : []
                        report = BugReport.make(health: model.health.snapshot(), healthUnavailable: model.health.unavailable,
                                                records: model.intent?.state.diagnostics ?? [:],
                                                failures: model.supportFailures.entries + webullFailures)
                    }
                    if let report {
                        Text("Review the diagnostics before opening your email draft.").font(.footnote)
                        Text(report).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                        Button("Copy Report") { UIPasteboard.general.string = report }
                        Button("Open Email Draft") {
                            guard let url = BugReport.mailto(report) else { mailUnavailable = true; return }
                            openURL(url) { accepted in mailUnavailable = !accepted }
                        }
                        if mailUnavailable {
                            Text("Copy the report and email it to \(BugReport.recipient).").font(.footnote)
                        }
                    }
                }
                .padding(20)
            }
            .background(CrierPalette.canvas.ignoresSafeArea())
            .navigationTitle("Feature tutorial")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }

    private func tutorialSection(_ title: String, _ details: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.headline)
                .accessibilityAddTraits(.isHeader)
            Text(details)
                .foregroundStyle(CrierPalette.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct SupportFailureLog {
    private(set) var entries: [(Date, String)] = []

    mutating func record(_ error: Error, prefix: String = "") {
        guard !(error is CancellationError) else { return }
        entries.append((Date(), prefix + BugReport.failureCode(error)))
        if entries.count > 12 { entries.removeFirst() }
    }
}

enum BugReport {
    static let recipient = "signallab@signalforgelab.com"
    private static let stages: Set<String> = [
        "journaled", "received", "relay_accepted", "relay_rejected", "execution_pending",
        "diagnostics_pending", "cancel_dispatch", "reconciled", "entry_invalidated",
        "entry_deferred", "entry_skipped", "entry_timed_out", "order_dispatch", "broker_response",
        "order_not_submitted", "broker_rejected"
    ]

    static func make(health: [HealthRow], healthUnavailable: Bool, records: [String: IntentDiagnosticRecord],
                     failures: [(Date, String)] = [], bundle: Bundle = .main, now: Date = Date()) -> String {
        let version = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown"
        let build = bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown"
        let formatter = ISO8601DateFormatter()
        let history = records.values.flatMap(\.timeline).compactMap { step -> (Date, String)? in
            guard stages.contains(step.stage), let date = IntentEvent.date(step.at) else { return nil }
            return (date, step.stage)
        }
        let steps = (history + failures).sorted { $0.0 > $1.0 }.prefix(12)
        var lines = ["What happened?", "", "Steps to reproduce:", "",
                     "Sentinel Crier \(version) (\(build)) · iOS", "Collected at \(formatter.string(from: now))",
                     "", "Selected connection health"]
        if healthUnavailable { lines.append("Health history may be incomplete.") }
        for row in health {
            let reason = row.reason?.rawValue ?? "not_checked"
            let last = row.lastSuccess.map { " · last success \(formatter.string(from: $0))" } ?? ""
            lines.append("\(row.component.rawValue) · \(row.state) · \(reason)\(last)")
        }
        lines += ["", "Recent diagnostics (newest first)"]
        lines += steps.isEmpty ? ["No recent diagnostics recorded."]
            : steps.map { "\(formatter.string(from: $0.0)) \($0.1)" }
        return lines.joined(separator: "\n")
    }

    static func failureCode(_ error: Error) -> String {
        if let error = error as? AlpacaError {
            switch error {
            case .http(let status) where (100...599).contains(status): return "broker_http_\(status)"
            case .unknownSubmission: return "submission_unknown"
            default: break
            }
        }
        return error is URLError ? "network_error" : "operation_failed"
    }

    static func mailto(_ body: String) -> URL? {
        var parts = URLComponents()
        parts.scheme = "mailto"
        parts.path = recipient
        parts.queryItems = [URLQueryItem(name: "subject", value: "Sentinel Crier bug report"),
                            URLQueryItem(name: "body", value: body)]
        return parts.url
    }
}
