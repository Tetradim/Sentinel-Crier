import SwiftUI
import UIKit

struct IntentConnectionForm: View {
    @EnvironmentObject var model: AlpacaWorkspace
    @State private var service = QuickConnection.defaultService
    @State private var pairing = ""
    @State private var invitation = ""
    @State private var shareLink = ""
    @State private var message = ""
    @State private var working = false
    @State private var receivers: [QuickConnection.Receiver] = []
    private func connect(host: Bool, newInvite: Bool = false) {
        working = true; message = ""
        Task { @MainActor in
            defer { working = false }
            do {
                if let link = try await model.quickConnect(host: host, service: service, invitation: invitation, newInvite: newInvite) { shareLink = link }
                if !host { invitation = "" }
                message = model.message
            } catch { message = error.localizedDescription }
        }
    }
    private func receiverAction(_ receiver: QuickConnection.Receiver? = nil) {
        working = true
        Task { @MainActor in
            defer { working = false }
            do {
                guard let pair = try model.savedPairing() else { throw AlpacaError.invalid("Connect a host first.") }
                if let receiver { try await QuickConnection.revoke(receiver, pairing: pair) }
                receivers = try await QuickConnection.receivers(pair)
                message = receiver == nil ? "Receiver list refreshed." : "Receiver revoked. Existing broker orders still require reconciliation."
            } catch { message = error.localizedDescription }
        }
    }
    var body: some View {
        Section("Remote connection") {
            Text("Host and Receive share tracked instructions and device-reported fills with the channel host; receivers see host and self only. Balances, unrelated holdings and credentials stay private.").font(.caption)
            Button("Host") { connect(host: true) }.disabled(model.busy || working)
            SecureField("Invitation link or code (first connection)", text: $invitation)
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .disabled(model.busy || working)
            Button("Receive") { connect(host: false) }.disabled(model.busy || working)
            if (try? model.savedPairing())?.role == "host" {
                Button("Invite another receiver") { connect(host: true, newInvite: true) }.disabled(model.busy || working)
                Button("Refresh receivers") { receiverAction() }.disabled(working)
                ForEach(receivers) { receiver in
                    VStack(alignment: .leading) {
                        Text(receiver.id).font(.caption).textSelection(.enabled)
                        Text(receiver.revoked == 1 ? "Revoked" : "Connected receiver")
                        if receiver.revoked == 0 { Button("Revoke receiver", role: .destructive) { receiverAction(receiver) }.disabled(working) }
                    }
                }
            }
            if !shareLink.isEmpty {
                Text(shareLink).font(.caption).textSelection(.enabled)
                ShareLink("Share receiver invitation", item: shareLink)
                Button("Copy invitation") { UIPasteboard.general.string = shareLink }
                Text("Single use; expires after 10 minutes. Each additional receiver needs a new invitation.").font(.caption)
            }
            Text(model.lifecycle).font(.footnote)
            Button("Archive resolved channel and change connection", role: .destructive) {
                do { try model.changeChannel(); shareLink = ""; receivers = []; message = model.message }
                catch { message = error.localizedDescription }
            }.disabled(model.busy || working || model.account != nil)
            Text(message).font(.footnote)
            Text("Pair once; use Host or Receive to reconnect. Each device uses its own Alpaca keys. Keep this app open while following; iOS suspends background networking.").font(.caption)
            DisclosureGroup("Advanced connection setup") {
                TextField("HTTPS connection service URL", text: $service)
                    .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    .disabled(model.busy || working)
                Text("A hosted connection service is required. A receiver invitation link supplies its address automatically.").font(.caption)
                SecureField("Paste intent pairing JSON", text: $pairing).textInputAutocapitalization(.never).autocorrectionDisabled()
                Button("Save host / follower pairing") {
                    do {
                        guard try model.savedPairing() == nil else { throw AlpacaError.invalid("A pairing is already saved. Preserve its pinned journal; use Host or Receive to reconnect.") }
                        let value = try IntentPairing.decode(pairing)
                        guard value.environment == model.environment else { throw AlpacaError.invalid("Select the pairing's broker environment first.") }
                        try model.savePairing(value); pairing = ""; message = "Pairing saved. Press Host or Receive to activate."
                    } catch { message = error.localizedDescription }
                }.disabled(model.account != nil || model.busy || working)
            }
            if let intent = model.intent { IntentSettingsView(controller: intent) }
        }.onAppear { service = model.defaults.string(forKey: "connection-service-url") ?? QuickConnection.defaultService }
        .onChange(of: service) { value in model.defaults.set(value, forKey: "connection-service-url") }
    }
}
struct IntentFollowerReview {
    let account: String
    let environment: String
    let sizing: String
    let timeout: String

    init(accountID: String?, environment: AlpacaEnvironment, preferences: IntentPreferences) {
        account = accountID.map { "Verified Alpaca account ending in " + String($0.suffix(4)) }
            ?? "Alpaca account pending verification"
        self.environment = environment.rawValue.capitalized
        let policy = preferences.execution_policy
        switch policy?.mode {
        case "fixed":
            sizing = policy?.fixed_quantity.map { "\($0) shares or contracts" } ?? "Fixed quantity"
        case "ratio":
            sizing = policy?.ratio_bps.map {
                let percent = NSDecimalNumber(decimal: Decimal($0) / 100).stringValue
                return "\(percent)% of source quantity"
            } ?? "Source ratio"
        case "budget":
            sizing = policy?.budget.map { "USD \($0) entry budget" } ?? "USD entry budget"
        default:
            sizing = "Match source quantity"
        }
        timeout = policy?.entry_timeout_seconds.map { "\($0) seconds" }
            ?? "\(IntentExecutionPolicy.defaultOptionEntryTimeout) seconds for options · stocks use day orders"
    }
}

struct IntentSettingsView: View {
    @EnvironmentObject var model: AlpacaWorkspace
    @ObservedObject var controller: IntentController
    @State private var preferences = IntentPreferences()
    @State private var selectedPolicy = false
    @State private var policy = IntentExecutionPolicy()
    @State private var fixed = 1; @State private var ratio = 5000
    @State private var budget = "100"; @State private var notional = ""
    @State private var timed = false; @State private var timeout = IntentExecutionPolicy.defaultOptionEntryTimeout
    @State private var message = ""

    private var draftPreferences: IntentPreferences {
        var next = preferences
        var chosen = policy
        chosen.fixed_quantity = chosen.mode == "fixed" ? fixed : nil
        chosen.ratio_bps = chosen.mode == "ratio" ? ratio : nil
        chosen.budget = chosen.mode == "budget" ? budget : nil
        chosen.max_entry_notional = notional.isEmpty ? nil : notional
        chosen.entry_timeout_seconds = timed ? timeout : nil
        next.execution_policy = selectedPolicy ? chosen : nil
        return next
    }

    var body: some View {
        Group {
            NavigationLink("Copy dashboard") { CopyDashboardView(controller: controller) }
            if model.purpose == .follow || controller.state.pairingRole == "follower" {
                let review = IntentFollowerReview(accountID: model.account?.id,
                                                  environment: model.environment,
                                                  preferences: draftPreferences)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Review before enabling follower entries").font(.headline)
                    Text(review.account)
                    LabeledContent("Environment", value: review.environment)
                    LabeledContent("Entry sizing", value: review.sizing)
                    LabeledContent("Working entry timeout", value: review.timeout)
                }
                .font(.subheadline)
            }
            Toggle("Pause new follower entries", isOn: $preferences.paused)
            Picker("Follower pricing", selection: $preferences.mode) {
                Text("Exact source limit").tag("exact_limit")
                Text("Market (unbounded price)").tag("market")
                Text("Bounded limit").tag("bounded_limit")
            }
            Stepper("Slippage: \(preferences.maxSlippageBps) bps", value: $preferences.maxSlippageBps, in: 0...1000)
            TextField("Maximum absolute slippage", text: $preferences.maxSlippageAmount).keyboardType(.decimalPad)
            Stepper("Entry submit age: \(preferences.maxAgeSeconds)s", value: $preferences.maxAgeSeconds, in: 1...30)
            Stepper("Source quantity cap: \(preferences.maxQuantity)", value: $preferences.maxQuantity, in: 1...1000)
            Toggle("Select an advanced follower policy", isOn: $selectedPolicy)
            if selectedPolicy {
                Picker("Entry sizing", selection: $policy.mode) {
                    Text("Source quantity").tag("source"); Text("Fixed quantity").tag("fixed")
                    Text("Source ratio").tag("ratio"); Text("USD premium budget").tag("budget")
                }
                if policy.mode == "fixed" { Stepper("Fixed units: \(fixed)", value: $fixed, in: 1...1000) }
                if policy.mode == "ratio" { Stepper("Ratio: \(ratio) bps", value: $ratio, in: 1...10000) }
                if policy.mode == "budget" { TextField("USD entry budget", text: $budget).keyboardType(.decimalPad) }
                Stepper("Pinned source cap: \(policy.max_source_quantity)", value: $policy.max_source_quantity, in: 1...1000)
                Stepper("Local target cap: \(policy.max_local_quantity)", value: $policy.max_local_quantity, in: 1...1000)
                TextField("Optional maximum entry premium (USD)", text: $notional).keyboardType(.decimalPad)
                Picker("Exit sizing", selection: $policy.exit_mode) {
                    Text("Requested source units").tag("requested")
                    Text("Proportional source intent").tag("proportional")
                    Text("Close tracked local units").tag("close_tracked")
                }
                Text("Proportional exits use the sum of distinct source exit instructions against the last source entry target. They do not establish source fills and can differ when brokers fill or reject differently. Close tracked explicitly closes all tracked local units.").font(.caption)
                Toggle("Cancel timed entry remainder", isOn: $timed)
                if timed { Stepper("Entry timer: \(timeout)s", value: $timeout, in: 1...86400) }
                Text("Timed buys cancel on restart/reconnect after reconciliation; racing fills remain holdings. Suspension or network loss can delay cancellation. Policies require a verified USD account and standard US instruments.").font(.caption)
            }
            Text("The source cap rejects larger instructions. Selected policies affect new follower trade IDs only; existing trades keep their saved policy. Host quantities are unchanged. Policy edits must be saved with entries paused, then resumed separately.").font(.footnote)
            Text("Entry age is checked before submission. The follower requests cancellation of unfilled option entry quantity after the working-entry timeout. Keep Crier connected for cancellation.").font(.footnote)
            Button("Apply follower settings") {
                do {
                    let next = draftPreferences
                    try controller.settings(next); preferences = next; message = "Saved."
                } catch { message = error.localizedDescription }
            }
            Text(controller.message).font(.footnote)
            Text("Unresolved tracked trades: \(controller.state.unresolved.count) • queued relay events: \(controller.state.outgoing.count)").font(.caption)
            ForEach(controller.state.unresolved, id: \.self) { id in Text(id).font(.caption).textSelection(.enabled) }
            if let records = controller.state.quarantine, !records.isEmpty {
                DisclosureGroup("Quarantined relay records (\(records.count))") {
                    ForEach(Array(records.enumerated()), id: \.offset) { _, record in
                        Text("Cursor \(record.cursor): \(record.reason)").font(.caption)
                    }
                }
            }
            Text(message).font(.footnote)
        }.onAppear {
            preferences = controller.state.preferences
            selectedPolicy = preferences.execution_policy != nil
            policy = preferences.execution_policy ?? IntentExecutionPolicy()
            fixed = policy.fixed_quantity ?? 1; ratio = policy.ratio_bps ?? 5000
            budget = policy.budget ?? "100"; notional = policy.max_entry_notional ?? ""
            timed = policy.entry_timeout_seconds != nil
            timeout = policy.entry_timeout_seconds ?? IntentExecutionPolicy.defaultOptionEntryTimeout
        }
    }
}
struct IntentTradesView: View {
    @ObservedObject var controller: IntentController
    var body: some View {
        Section("Tracked intent trades") {
            ForEach(controller.state.trades.keys.sorted(), id: \.self) { id in
                if let trade = controller.state.trades[id], let event = trade.desired {
                    IntentTradeRow(controller: controller, tradeID: id, event: event, owned: trade.owned)
                }
            }
        }
    }
}
struct IntentTradeRow: View {
    @ObservedObject var controller: IntentController
    let tradeID: String; let event: IntentEvent; let owned: Int
    @State private var quantity = 1
    @State private var price = ""
    @State private var message = ""
    private func send(_ action: String) {
        do { _ = try controller.host(symbol: event.symbol, asset: event.asset, quantity: quantity, price: price, tradeID: tradeID, action: action); message = "\(action.capitalized) journaled." }
        catch { message = error.localizedDescription }
    }
    var body: some View {
        VStack(alignment: .leading) {
            Text("\(event.symbol) • \(event.action) • owned \(owned)")
            Text(tradeID).font(.caption).textSelection(.enabled)
            if let trade = controller.state.trades[tradeID], let plan = trade.entryPlans?[event.event_id] {
                Text("Saved local target: \(plan.target) • cumulative bought: \(trade.bought) • limit: \(plan.price ?? "market") USD").font(.caption)
            }
            if let refusal = controller.state.trades[tradeID]?.policyRefusals?[event.event_id] { Text(refusal).font(.caption) }
            if controller.state.trades[tradeID]?.entryClosed == true { Text("Entry phase closed by timer; tracked fills retained.").font(.caption) }
            NavigationLink("Execution diagnostics") { IntentDiagnosticsView(controller: controller, tradeID: tradeID) }
            if controller.hosting {
                Stepper("Target / exit quantity: \(quantity)", value: $quantity, in: 1...1000)
                TextField("Limit price", text: $price).keyboardType(.decimalPad)
                Button("Replace remaining entry") { send("replace") }
                Button("Cancel entry remainder", role: .destructive) { send("cancel") }
                Button("Exit owned holdings", role: .destructive) { send("exit") }
            }
            Text(message).font(.caption)
        }
        .buttonStyle(.borderless)
        .onAppear { quantity = event.quantity; price = event.limit_price }
    }
}
