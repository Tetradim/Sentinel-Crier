import SwiftUI

struct CrierPositionsView: View {
    @EnvironmentObject var model: AlpacaWorkspace
    @State private var symbolQuery = ""
    var body: some View {
        NavigationStack {
            List {
                Section {
                    if model.account != nil {
                        Text("\(model.positions.count) loaded")
                            .font(.subheadline.weight(.semibold))
                            .monospacedDigit()
                            .foregroundStyle(CrierPalette.muted)
                            .listRowBackground(Color.clear)
                    }
                    if model.positions.isEmpty {
                        CrierRecordEmptyState(
                            title: "No positions loaded",
                            detail: "Connect your account or pull down to refresh the broker snapshot.",
                            icon: "square.stack.3d.up"
                        )
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                    } else if !model.positions.contains(where: { symbolQuery.isEmpty || $0.symbol.localizedCaseInsensitiveContains(symbolQuery) }) {
                        Text("No symbols match your search.").foregroundStyle(.secondary)
                    }
                    ForEach(model.positions.filter { symbolQuery.isEmpty || $0.symbol.localizedCaseInsensitiveContains(symbolQuery) }) { position in
                        VStack(alignment: .leading, spacing: 10) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(position.symbol).font(.headline).textSelection(.enabled)
                                Spacer(minLength: 12)
                                VStack(alignment: .trailing, spacing: 3) {
                                    Text(position.market_value.map { "$" + $0 } ?? "—")
                                        .font(.headline).monospacedDigit()
                                    Text("Market value").font(.caption2).foregroundStyle(.secondary)
                                }
                            }
                            HStack {
                                Text("Qty \(position.qty)")
                                Spacer()
                                Text("Avg $\(position.avg_entry_price)")
                            }.font(.subheadline).monospacedDigit().foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .crierPanel(inset: 12)
                        .padding(.vertical, 4)
                        .accessibilityElement(children: .combine)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                    }
                }
                Text(model.message).font(.footnote)
            }.listStyle(.plain)
                .scrollContentBackground(.hidden)
                .background(CrierPalette.canvas)
                .navigationTitle("Positions").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .navigationBarTrailing) {
                        NavigationLink(destination: CrierRecoveryView()) {
                            Label("Recovery", systemImage: "cross.case")
                        }
                    }
                }
                .searchable(text: $symbolQuery, prompt: "Search held symbols")
                .refreshable { await model.refresh() }
        }
    }
}
