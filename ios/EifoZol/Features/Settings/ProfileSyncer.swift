import Foundation
import Observation

/// Mirrors the local settings to the server profile (`PATCH /v1/me`).
///
/// The device's AppSettings stay the source of truth; the server copy lets the backend use the
/// user's city, radius, channels and club chains. Changes are debounced (a dragged radius
/// slider sends one request), deduplicated per server, and run in an unstructured task so
/// that switching tabs does not cancel a pending sync.
@MainActor
@Observable
final class ProfileSyncer {
    static let shared = ProfileSyncer()

    enum Status: Equatable {
        case idle
        case pending
        case syncing
        case synced(Date)
        case failed(String)
    }

    /// What was (or will be) sent: the server and the profile fields.
    struct Key: Hashable {
        var server: String
        var update: UserProfileUpdate
    }

    private(set) var status: Status = .idle

    @ObservationIgnored private var task: Task<Void, Never>?
    @ObservationIgnored private var pendingKey: Key?
    @ObservationIgnored private var lastSyncedKey: Key?

    /// Schedules a sync of `update` to `server` after `delay`. A newer call replaces a pending one.
    func schedule(
        _ update: UserProfileUpdate,
        server: URL,
        api: APIClient,
        delay: Duration = .milliseconds(800)
    ) {
        let key = Key(server: server.absoluteString, update: update)
        if key == lastSyncedKey, task == nil { return }
        if key == pendingKey, task != nil { return }
        task?.cancel()
        pendingKey = key
        status = .pending
        task = Task { [weak self] in
            if delay > .zero {
                try? await Task.sleep(for: delay)
            }
            guard !Task.isCancelled else { return }
            await self?.perform(key, server: server, api: api)
        }
    }

    /// Sends `update` now, even when the same values were already synced (retry button).
    func syncNow(_ update: UserProfileUpdate, server: URL, api: APIClient) {
        lastSyncedKey = nil
        pendingKey = nil
        schedule(update, server: server, api: api, delay: .zero)
    }

    private func perform(_ key: Key, server: URL, api: APIClient) async {
        status = .syncing
        // The app also points the client at the server when the URL changes; doing it here
        // too makes sure the PATCH never goes to the previous server.
        await api.setBaseURL(server)
        do {
            _ = try await api.updateMe(key.update)
            guard !Task.isCancelled else { return }
            lastSyncedKey = key
            status = .synced(Date())
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled, !Task.isCancelled else { return }
            status = .failed(apiError.userMessage)
        }
        if pendingKey == key {
            pendingKey = nil
            task = nil
        }
    }

    /// Hebrew one-liner for the settings screen.
    var statusText: String {
        switch status {
        case .idle:
            return "ההגדרות נשמרות במכשיר ומסונכרנות לשרת."
        case .pending, .syncing:
            return "שומר את ההגדרות בשרת…"
        case .synced(let date):
            return "ההגדרות נשמרו בשרת " + DateFormatting.relative(date) + "."
        case .failed(let message):
            return "ההגדרות נשמרו במכשיר, אבל לא בשרת. " + message
        }
    }

    var isFailed: Bool {
        if case .failed = status { return true }
        return false
    }
}
