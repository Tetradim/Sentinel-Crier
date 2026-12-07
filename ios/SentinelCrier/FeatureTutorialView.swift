import SwiftUI

struct FeatureTutorialView: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("Crier lets you trade, share or follow orders, and send fill alerts.")
                    tutorialSection("Connect a paper account", "From Setup & connections, choose a purpose, connect Alpaca and verify your Paper account before trying Live.")
                    tutorialSection("Trade and mirror", "Use Trade to review orders before submitting. A host chooses Trade / share and sends an invitation. A receiver chooses Follow trades, accepts it and verifies a separate Alpaca account before enabling entries.")
                    tutorialSection("Send fill alerts", "In Fill alerts, preview and enable Discord delivery for verified broker fills. Alerts never place orders.")
                    tutorialSection("Pause and recover", "Pause new follower entries or tap Stop all to stop this device. Putting the host app in the background can stop it from sending. Broker-accepted orders can remain working. Check Positions and Orders against your broker before resuming.")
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
