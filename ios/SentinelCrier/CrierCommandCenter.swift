import SwiftUI
import UIKit

/// Original native SwiftUI shell: five primary tabs, with account settings
/// available from Home instead of consuming a permanent tab.
struct CrierCommandCenter: View {
    @ObservedObject var model: AlpacaWorkspace
    @ObservedObject var routes: ConnectionRoutes
    @State private var routeError = ""
    @State private var workspaceSheet: WorkspaceSheet?
    @State private var checkedFirstLaunchTutorial = false
    @AppStorage("crierFeatureTutorialSeen") private var featureTutorialSeen = false
    @StateObject private var connections = ProviderConnections()
    @Environment(\.scenePhase) private var scenePhase
    private enum WorkspaceSheet: String, Identifiable {
        case accountBank, featureTutorial
        var id: String { rawValue }
    }

    var body: some View {
        VStack(spacing: 0) {
            workspaceHeader
            Rectangle()
                .fill(CrierPalette.line)
                .frame(height: 1)
                .accessibilityHidden(true)
            if let status = routes.stopStatus.message {
                HStack {
                    Text(status)
                        .font(.footnote)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if routes.stopStatus == .stopped {
                        Button("Dismiss") { routes.dismissStopStatus() }
                            .accessibilityLabel("Dismiss stop status")
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
            }
            if !routeError.isEmpty {
                Text(routeError)
                    .font(.caption)
                    .foregroundStyle(CrierPalette.danger)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
            }
            if !model.legacyRoute { Text("Alpaca API-key route · OAuth, Webull and Discord delivery remain on the original connection.").font(.caption).padding(.horizontal) }
            TabView {
                CrierAccountHome { presentSheet(.featureTutorial) }
                    .tabItem { Label("Home", systemImage: "building.columns") }
                CrierMarketsView()
                    .tabItem { Label("Markets", systemImage: "chart.xyaxis.line") }
                AlpacaTradingView()
                    .tabItem { Label(model.purpose == .follow ? "Follow" : "Trade", systemImage: "arrow.left.arrow.right") }
                CrierPositionsView()
                    .tabItem { Label("Positions", systemImage: "square.stack.3d.up") }
                CrierOrdersView()
                    .tabItem { Label("Orders", systemImage: "list.bullet.rectangle") }
            }
            .id(routes.selected)
            .toolbarBackground(CrierPalette.surface, for: .tabBar)
            .toolbarBackground(.visible, for: .tabBar)
        }
        .tint(CrierPalette.accent)
        .background(CrierPalette.canvas.ignoresSafeArea())
        .sheet(item: $workspaceSheet) { sheet in
            switch sheet {
            case .accountBank:
                AccountIDBankView(routes: routes)
            case .featureTutorial:
                FeatureTutorialView(model: model)
                    .onAppear { featureTutorialSeen = true }
            }
        }
        .onAppear {
            guard !checkedFirstLaunchTutorial else { return }
            checkedFirstLaunchTutorial = true
            if !featureTutorialSeen { presentSheet(.featureTutorial) }
        }
        .environmentObject(model)
        .environmentObject(connections)
        .onOpenURL { url in
            // Provider callbacks always belong to the original route, never the visible editor.
            if let original = routes.sessions["legacy"] {
                Task { await connections.receive(url, environment: original.environment, purpose: original.purpose == .alerts ? "alerts" : "trade") }
            }
        }
        .preferredColorScheme(.dark)
        .onChange(of: routes.stopStatus) { status in
            if let message = status.message {
                UIAccessibility.post(notification: .announcement, argument: message)
            }
        }
        .onChange(of: model.account?.id) { account in
            if account != nil { routes.dismissStopStatus() }
        }
        .task(id: scenePhase) {
            guard !Task.isCancelled else { return }
            connections.suspend(scenePhase != .active)
            await routes.sceneActive(scenePhase == .active)
            guard scenePhase == .active else { return }
            while !Task.isCancelled {
                await routes.refresh()
                let paired = routes.sessions.values.contains { $0.intent?.connected == true }
                do { try await Task.sleep(nanoseconds: paired ? 2_000_000_000 : 15_000_000_000) } catch { return }
            }
        }
    }

    private func presentSheet(_ sheet: WorkspaceSheet) {
        guard workspaceSheet == nil else { return }
        workspaceSheet = sheet
    }

    private var workspaceHeader: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .center) {
                Text("Crier")
                    .font(.title2.weight(.bold))
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                CrierEnvironmentTag(environment: model.environment)
            }

            HStack(spacing: 4) {
                VStack(alignment: .leading, spacing: 0) {
                    Picker("Connection", selection: Binding(get: { routes.selected }, set: { id in
                        do { try routes.select(id) } catch { routeError = error.localizedDescription }
                    })) {
                        ForEach(routes.registry.routes) { route in Text(route.name).tag(route.id) }
                    }
                    .pickerStyle(.menu)
                    .labelsHidden()
                    .font(.subheadline.weight(.semibold))
                    .frame(minHeight: 44, alignment: .leading)
                    .disabled(connections.busy)

                    Text(model.account.map { "Alpaca account ending in " + String($0.id.suffix(4)) } ?? "Alpaca disconnected")
                        .font(.caption)
                        .foregroundStyle(CrierPalette.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                Button {
                    do { try routes.add() } catch { routeError = error.localizedDescription }
                } label: {
                    controlIcon("plus")
                }
                .accessibilityLabel("Add connection")
                .disabled(connections.busy || routes.stopStatus == .draining)

                Button { presentSheet(.accountBank) } label: {
                    controlIcon("number")
                }
                .accessibilityLabel("Account ID bank")

                Button(role: .destructive) { routes.requestStopAll() } label: {
                    controlIcon("stop.fill", color: CrierPalette.danger)
                }
                .accessibilityLabel("Stop all")
                .accessibilityHint("Stops all connections. Existing broker orders remain active.")
                .disabled(routes.stopStatus == .draining)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(CrierPalette.canvas)
    }

    private func controlIcon(_ icon: String, color: Color = CrierPalette.accent) -> some View {
        Image(systemName: icon)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(color)
            .frame(width: 36, height: 36)
            .background(color.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
    }

}
