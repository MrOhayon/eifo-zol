import Foundation
import Security

/// Minimal generic-password Keychain wrapper (no third-party code).
/// Items are stored under one service; the account string is the key.
struct KeychainStore: Sendable {
    let service: String

    init(service: String = "app.eifozol.ios") {
        self.service = service
    }

    enum KeychainError: Error, LocalizedError, Sendable {
        case unexpectedStatus(OSStatus)

        var errorDescription: String? {
            switch self {
            case .unexpectedStatus(let status):
                return "שמירת נתוני ההתחברות במכשיר נכשלה (\(status))."
            }
        }
    }

    private func baseQuery(account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
    }

    func string(for account: String) -> String? {
        var query = baseQuery(account: account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func set(_ value: String, for account: String) throws {
        let data = Data(value.utf8)
        let query = baseQuery(account: account)
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let updateStatus = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        switch updateStatus {
        case errSecSuccess:
            return
        case errSecItemNotFound:
            var addQuery = query
            addQuery.merge(attributes) { _, new in new }
            let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
            guard addStatus == errSecSuccess else { throw KeychainError.unexpectedStatus(addStatus) }
        default:
            throw KeychainError.unexpectedStatus(updateStatus)
        }
    }

    func remove(_ account: String) {
        _ = SecItemDelete(baseQuery(account: account) as CFDictionary)
    }
}

/// Persists the per-device identity and the per-server API token.
///
/// - The device id is generated once (UUID, or `identifierForVendor` when the app passes it in)
///   and kept in the Keychain so it survives reinstalls/re-signing where the Keychain does.
/// - Tokens are stored per server URL, so switching servers in Settings never sends a token
///   issued by another server.
struct DeviceCredentialStore: Sendable {
    private let keychain: KeychainStore
    private static let deviceIDAccount = "device-id"
    /// UserDefaults key prefix used as a fallback when the Keychain is unavailable
    /// (e.g. unsigned simulator builds without a Keychain entitlement).
    private static let fallbackDefaultsPrefix = "eifozol.credentials."

    init(keychain: KeychainStore = KeychainStore()) {
        self.keychain = keychain
    }

    /// Returns the stored device id, creating and storing one from `preferred` (or a new UUID).
    func deviceID(preferred: String?) -> String {
        if let existing = read(Self.deviceIDAccount), !existing.isEmpty {
            return existing
        }
        let created = (preferred?.isEmpty == false ? preferred : nil) ?? UUID().uuidString
        write(created, account: Self.deviceIDAccount)
        return created
    }

    func token(for server: URL) -> String? {
        read(Self.tokenAccount(server))
    }

    func setToken(_ token: String, for server: URL) {
        write(token, account: Self.tokenAccount(server))
    }

    func removeToken(for server: URL) {
        keychain.remove(Self.tokenAccount(server))
        UserDefaults.standard.removeObject(forKey: Self.fallbackDefaultsPrefix + Self.tokenAccount(server))
    }

    private static func tokenAccount(_ server: URL) -> String {
        "token:" + server.absoluteString.lowercased()
    }

    private func read(_ account: String) -> String? {
        if let value = keychain.string(for: account) { return value }
        return UserDefaults.standard.string(forKey: Self.fallbackDefaultsPrefix + account)
    }

    private func write(_ value: String, account: String) {
        do {
            try keychain.set(value, for: account)
            UserDefaults.standard.removeObject(forKey: Self.fallbackDefaultsPrefix + account)
        } catch {
            // Keychain unavailable: keep the app usable with a non-secure fallback.
            // The token only identifies an anonymous device user.
            UserDefaults.standard.set(value, forKey: Self.fallbackDefaultsPrefix + account)
        }
    }
}
