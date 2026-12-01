import SwiftUI

struct CrierOrdersView: View {
    @EnvironmentObject var model: AlpacaWorkspace
    @State private var workingOnly = false
    private let terminal: Set<String> = ["filled", "canceled", "expired", "rejected", "replaced"]
    private var orders: [AlpacaJournal.Submission] {
        model.submissions.reversed().filter { !workingOnly || !terminal.contains($0.state) }
    }
    var body: some View {
        NavigationStack {
            List {
                Section {
                    Picker("Saved order filter", selection: $workingOnly) {
                        Text("All saved").tag(false)
                        Text("Working / unresolved").tag(true)
                    }.pickerStyle(.segmented)
                    Text("Original client IDs · pull down to reconcile").font(.caption).foregroundStyle(.secondary)
                    if orders.isEmpty {
                        CrierRecordEmptyState(
                            title: "No saved orders loaded",
                            detail: "Connect the original account to see retained Crier orders.",
                            icon: "doc.text"
                        )
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                    }
                    ForEach(orders) { submission in
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text(submission.ticket.symbol).font(.headline)
                                Spacer()
                                orderStatus(submission.state)
                            }
                            HStack {
                                Text(submission.ticket.side.uppercased())
                                    .foregroundStyle(submission.ticket.side == "buy" ? CrierPalette.accent : CrierPalette.danger)
                                Text("\(submission.ticket.quantity) @ $" + NSDecimalNumber(decimal: submission.ticket.limitPrice).stringValue)
                                Spacer()
                                Text("Filled " + (submission.order?.filled_qty ?? "—"))
                            }.font(.subheadline).monospacedDigit()
                            DisclosureGroup("Order details") {
                                Text("Client ID: " + submission.id).font(.caption).textSelection(.enabled)
                                if let order = submission.order {
                                    Text("Broker ID: " + order.id).font(.caption).textSelection(.enabled)
                                    if !terminal.contains(order.status) {
                                        Button("Request cancellation", role: .destructive) { Task { await model.cancel(submission) } }.frame(minHeight: 44).disabled(model.busy)
                                    }
                                } else {
                                    Text("Outcome unresolved. Reconcile this ID before submitting another order.").font(.caption)
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .crierPanel(inset: 12)
                        .padding(.vertical, 4)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                    }
                }
                if let controller = model.intent {
                    IntentTradesView(controller: controller)
                }
                Text(model.message).font(.footnote).foregroundStyle(.secondary)
            }.listStyle(.plain).scrollContentBackground(.hidden)
                .background(CrierPalette.canvas)
                .navigationTitle("Orders").navigationBarTitleDisplayMode(.inline)
                .toolbar { NavigationLink(destination: CrierRecoveryView()) { Label("Recovery", systemImage: "cross.case") } }
                .refreshable { await model.refresh() }
        }
    }

    private func orderStatus(_ state: String) -> some View {
        let tone = state == "rejected" ? CrierPalette.danger :
            (terminal.contains(state) ? CrierPalette.muted : CrierPalette.accent)

        return Text(state.replacingOccurrences(of: "_", with: " ").capitalized)
            .font(.caption.weight(.semibold))
            .foregroundStyle(tone)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(tone.opacity(0.10), in: RoundedRectangle(cornerRadius: 6))
    }

}
