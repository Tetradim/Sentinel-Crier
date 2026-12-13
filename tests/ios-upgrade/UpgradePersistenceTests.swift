import XCTest
@testable import SentinelCrier

@MainActor final class UpgradePersistenceTests: XCTestCase {
    private let bundleID = "com.tetradim.sentinelcrier"
    private let account = "upgrade-test-paper"
    private let key = "synthetic-upgrade-test-key"
    private let secret = "synthetic-upgrade-test-secret"
    private let orderID = "upgrade-test-unknown-order"

    private var support: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    }

    private func pairing(role: String) -> IntentPairing {
        IntentPairing(url: URL(string: "https://relay.invalid")!,
                      token: String(repeating: role == "host" ? "h" : "f", count: 32),
                      environment: .paper, role: role)
    }

    private func checkHost(build: String? = nil) throws {
        try XCTSkipUnless(targetEnvironmentIsSimulator)
        XCTAssertEqual(Bundle.main.bundleIdentifier, bundleID)
        if let build {
            XCTAssertEqual(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String, build)
        }
    }

    private var targetEnvironmentIsSimulator: Bool {
        #if targetEnvironment(simulator)
        true
        #else
        false
        #endif
    }

    func testSeedBuildTwo() async throws {
        try checkHost(build: "2")
        let routes = try ConnectionRoutes()
        let legacy = try XCTUnwrap(routes.registry.routes.first(where: { $0.legacy }))
        XCTAssertEqual(routes.registry.routes.count, 1, "Seed only a fresh simulator")
        let storage = ConnectionRouteStorage(route: legacy)
        XCTAssertNil(try storage.pairing())
        try routes.registry.bind(legacy.id, account: account, environment: .paper)
        try storage.save(AlpacaCredentials(key: key, secret: secret), environment: .paper)
        try storage.save(pairing(role: "follower"))

        let journal = try AlpacaJournal.local()
        try await journal.begin(AlpacaTicket(id: orderID, environment: .paper, accountID: account,
                                             symbol: "SPY", quantity: 1, limitPrice: 10, side: "buy",
                                             positionIntent: nil, multiplier: 1, reviewedAt: Date()))
        try await journal.setBaseline("upgrade-test-fill-cursor", environment: .paper, accountID: account)

        let intentFile = try IntentController.local().journalFile
        var intent = IntentState()
        intent.accountID = account
        intent.pairingID = pairing(role: "follower").fingerprint
        intent.pairingRole = "follower"
        intent.cursor = 17
        var preferences = intent.preferences
        preferences.paused = true
        intent.preferences = preferences
        try JSONEncoder().encode(intent).write(to: intentFile, options: .atomic)

        let hostPair = pairing(role: "host")
        try WebullHostPairVault().save(hostPair)
        var webull = WebullHostState()
        webull.pairingID = hostPair.fingerprint
        let trade = try webull.enter(symbol: "SPY", asset: "stock", quantity: 1, price: "10",
                                     environment: "sandbox", account: "upgrade-test-webull", stocks: ["SPY"])
        try webull.prepareOrder(trade: trade, quantity: 1, price: "10", sell: false)
        try webull.validate()
        try JSONEncoder().encode(webull).write(to: support.appendingPathComponent("webull-host-v1.json"), options: .atomic)
    }

    func testReadAfterReplacement() async throws {
        try checkHost()
        let installedBuild = try XCTUnwrap(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String)
        XCTAssertGreaterThan(Int(installedBuild) ?? 0, 2)
        let routes = try ConnectionRoutes()
        let route = try XCTUnwrap(routes.registry.routes.first(where: { $0.legacy }))
        XCTAssertEqual(route.account, account)
        XCTAssertEqual(route.environment, .paper)
        let storage = ConnectionRouteStorage(route: route)
        let credentials = try storage.credentials(.paper)
        XCTAssertEqual(credentials.key, key)
        XCTAssertEqual(credentials.secret, secret)
        XCTAssertEqual(try storage.pairing()?.fingerprint, pairing(role: "follower").fingerprint)

        let journal = try AlpacaJournal.local()
        let evidence = await journal.snapshot()
        XCTAssertEqual(evidence.submissions.map(\.id), [orderID])
        XCTAssertEqual(evidence.submissions.first?.state, "unknown")
        XCTAssertEqual(evidence.baselines["paper:" + account], "upgrade-test-fill-cursor")

        let intent = try XCTUnwrap(routes.model.intent)
        XCTAssertEqual(intent.state.cursor, 17)
        XCTAssertEqual(intent.state.pairingID, pairing(role: "follower").fingerprint)
        XCTAssertTrue(intent.state.preferences.paused)
        XCTAssertFalse(intent.connected)

        let webull = WebullHostController()
        XCTAssertTrue(webull.paired)
        XCTAssertNil(webull.connection)
        XCTAssertEqual(webull.state.history.map(\.symbol), ["SPY"])
        XCTAssertEqual(webull.state.outgoing.count, 1)
        XCTAssertEqual(webull.state.trades.values.first?.orders.first?.status, "unknown")
    }
}
