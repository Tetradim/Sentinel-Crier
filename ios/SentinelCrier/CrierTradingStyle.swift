import SwiftUI

enum CrierPalette {
    static let canvas = Color(red: 0.043, green: 0.063, blue: 0.083)
    static let surface = Color(red: 0.079, green: 0.110, blue: 0.139)
    static let raised = Color(red: 0.107, green: 0.154, blue: 0.182)
    static let line = Color(red: 0.190, green: 0.272, blue: 0.313)
    static let muted = Color(red: 0.653, green: 0.730, blue: 0.758)
    static let accent = Color(red: 0.459, green: 0.862, blue: 0.816)
    static let live = Color(red: 1.0, green: 0.746, blue: 0.497)
    static let danger = Color(red: 1.0, green: 0.519, blue: 0.557)
}

struct CrierEnvironmentTag: View {
    let environment: AlpacaEnvironment

    private var tone: Color { environment == .paper ? CrierPalette.accent : CrierPalette.live }

    var body: some View {
        Text(environment.rawValue.uppercased())
            .font(.system(.caption, design: .monospaced).weight(.bold))
            .foregroundStyle(tone)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(tone.opacity(0.12), in: Capsule())
            .accessibilityLabel("Broker environment: " + environment.rawValue)
    }
}

struct CrierRecordEmptyState: View {
    let title: String
    let detail: String
    let icon: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Image(systemName: icon)
                .font(.title3)
                .foregroundStyle(CrierPalette.accent)
                .accessibilityHidden(true)
            Text(title).font(.headline)
            Text(detail).font(.subheadline).foregroundStyle(CrierPalette.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .crierPanel()
    }
}

extension View {
    func crierPanel(inset: CGFloat = 16) -> some View {
        padding(inset)
            .background(CrierPalette.surface, in: RoundedRectangle(cornerRadius: 16))
            .overlay {
                RoundedRectangle(cornerRadius: 16)
                    .strokeBorder(CrierPalette.line, lineWidth: 1)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
    }
}

struct CrierPrimaryAction: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.headline)
            .multilineTextAlignment(.center)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, minHeight: 44)
            .foregroundStyle(isEnabled ? CrierPalette.canvas : CrierPalette.muted)
            .background(isEnabled ? CrierPalette.accent : CrierPalette.raised,
                        in: RoundedRectangle(cornerRadius: 12))
            .opacity(configuration.isPressed ? 0.80 : 1)
    }
}
