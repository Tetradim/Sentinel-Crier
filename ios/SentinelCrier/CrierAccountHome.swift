import SwiftUI

/// Account-first overview. Values come only from the loaded broker snapshot.
struct CrierAccountHome: View {
    @EnvironmentObject var model: AlpacaWorkspace
    @AppStorage(TradingPreferences.hideBalancesKey) private var hideBalances = false
    let onFeatureTutorial: () -> Void

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    accountSummary
                    activitySummary
                    accountTools
                }
                .padding(16)
            }
            .background(CrierPalette.canvas)
            .navigationTitle("Account")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Help", action: onFeatureTutorial)
                        .accessibilityHint("Opens the feature tutorial")
                        .accessibilityIdentifier("crier.account.feature-tutorial")
                }
            }
            .refreshable { await model.refresh() }
        }
    }

    private var accountSummary: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("TOTAL ACCOUNT VALUE")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(CrierPalette.muted)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 4)
                Button { hideBalances.toggle() } label: {
                    Image(systemName: hideBalances ? "eye.slash" : "eye")
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(CrierPalette.accent)
                .accessibilityLabel(hideBalances ? "Show balances" : "Hide balances")
            }

            Text(balance(model.account?.equity))
                .font(.system(.largeTitle, design: .monospaced).weight(.semibold))
                .minimumScaleFactor(0.75)
                .accessibilityLabel(balanceAccessibility(model.account?.equity))

            Rectangle().fill(CrierPalette.line).frame(height: 1).accessibilityHidden(true)

            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 24) {
                    buyingPower.fixedSize(horizontal: true, vertical: false)
                    cash.fixedSize(horizontal: true, vertical: false)
                }
                VStack(alignment: .leading, spacing: 12) {
                    buyingPower
                    cash
                }
            }

            if model.account == nil {
                NavigationLink(destination: GuidedSetupView()) {
                    Label("Setup & connections", systemImage: "arrow.right.circle")
                }
                .buttonStyle(CrierPrimaryAction())
                .accessibilityIdentifier("crier.account.setup")
            } else if let updated = model.updatedAt {
                Label("Broker snapshot at " + updated.formatted(date: .omitted, time: .standard),
                      systemImage: "clock")
                    .font(.caption)
                    .foregroundStyle(CrierPalette.muted)
            }
        }
        .crierPanel()
    }

    private var activitySummary: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Account activity").font(.headline).accessibilityAddTraits(.isHeader)
            VStack(spacing: 0) {
                activityRow("Positions", icon: "square.stack.3d.up", count: model.positions.count)
                Divider()
                activityRow("Saved orders", icon: "list.bullet.rectangle", count: model.submissions.count)
            }
            .crierPanel(inset: 12)
            Text(model.message)
                .font(.footnote)
                .foregroundStyle(CrierPalette.muted)
        }
    }

    private var accountTools: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Account tools").font(.headline).accessibilityAddTraits(.isHeader)
            if model.account != nil {
                NavigationLink(destination: GuidedSetupView()) {
                    toolLabel("Setup & connections", icon: "person.crop.circle")
                }
                .accessibilityIdentifier("crier.account.setup")
            }
            NavigationLink(destination: CrierExecutionsView()) {
                toolLabel("Fill alerts", icon: "bell")
            }
            .disabled(!model.legacyRoute)
            NavigationLink(destination: PracticeGuideView()) {
                toolLabel("Optional paper practice", icon: "book")
            }
            .accessibilityIdentifier("open-practice-guide")
            DisclosureGroup("Health & recovery") {
                NavigationLink("Connection health", destination: NativeHealthView())
                    .frame(minHeight: 44, alignment: .leading)
                NavigationLink("Original order evidence", destination: CrierRecoveryView())
                    .frame(minHeight: 44, alignment: .leading)
            }
            .frame(minHeight: 44, alignment: .leading)
        }
    }

    private func toolLabel(_ title: String, icon: String) -> some View {
        HStack {
            Label(title, systemImage: icon)
            Spacer()
            Image(systemName: "chevron.right")
                .font(.caption.weight(.semibold))
                .accessibilityHidden(true)
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }

    private func activityRow(_ title: String, icon: String, count: Int) -> some View {
        HStack(spacing: 12) {
            Label(title, systemImage: icon)
            Spacer(minLength: 4)
            if model.account == nil && count == 0 {
                Text("Unavailable")
                    .font(.caption)
                    .foregroundStyle(CrierPalette.muted)
            } else {
                Text(count, format: .number)
                    .font(.subheadline.weight(.semibold))
                    .monospacedDigit()
            }
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }

    private var buyingPower: some View { accountValue("Buying power", value: model.account?.buying_power) }
    private var cash: some View { accountValue("Cash", value: model.account?.cash) }

    private func accountValue(_ title: String, value: String?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(CrierPalette.muted)
            Text(balance(value))
                .font(.subheadline.weight(.semibold))
                .monospacedDigit()
                .accessibilityLabel(balanceAccessibility(value))
        }
        .accessibilityElement(children: .combine)
    }

    private func balance(_ value: String?) -> String {
        value.map { hideBalances ? "••••" : "$" + $0 } ?? "—"
    }

    private func balanceAccessibility(_ value: String?) -> String {
        guard let value else { return "Unavailable" }
        return hideBalances ? "Hidden balance" : "$" + value
    }
}
