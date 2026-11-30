import CoreLocation
import Foundation
import Observation

/// Location failures with Hebrew messages.
enum LocationError: Error, LocalizedError, Hashable, Sendable {
    case denied
    case restricted
    case unavailable
    case timeout

    var errorDescription: String? {
        switch self {
        case .denied:
            return "אין הרשאה למיקום. אפשר לאשר בהגדרות המכשיר או לבחור עיר בהגדרות האפליקציה."
        case .restricted:
            return "הגישה למיקום מוגבלת במכשיר זה. בחרו עיר בהגדרות האפליקציה."
        case .unavailable:
            return "לא הצלחנו לקבל מיקום כרגע. נסו שוב או בחרו עיר."
        case .timeout:
            return "קבלת המיקום לוקחת יותר מדי זמן. נסו שוב או בחרו עיר."
        }
    }
}

/// When-in-use location with an async one-shot API.
///
/// Inject with `.environment(locationService)` and read with
/// `@Environment(LocationService.self) private var location`; then
/// `let coordinate = try await location.currentLocation()`.
@MainActor
@Observable
final class LocationService: NSObject {
    /// Fixes newer than this are reused instead of asking the GPS again.
    nonisolated static let reuseInterval: TimeInterval = 120
    nonisolated static let requestTimeout: TimeInterval = 15

    private(set) var authorizationStatus: CLAuthorizationStatus
    private(set) var lastCoordinate: Coordinate?
    private(set) var lastFixDate: Date?
    private(set) var isLocating = false

    @ObservationIgnored private let manager: CLLocationManager
    @ObservationIgnored private var authorizationWaiters: [CheckedContinuation<CLAuthorizationStatus, Never>] = []
    @ObservationIgnored private var locationWaiters: [CheckedContinuation<Coordinate, Error>] = []
    @ObservationIgnored private var timeoutTask: Task<Void, Never>?

    override init() {
        let manager = CLLocationManager()
        self.manager = manager
        self.authorizationStatus = manager.authorizationStatus
        super.init()
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        manager.delegate = self
    }

    var isAuthorized: Bool {
        authorizationStatus == .authorizedWhenInUse || authorizationStatus == .authorizedAlways
    }

    var isDenied: Bool {
        authorizationStatus == .denied || authorizationStatus == .restricted
    }

    /// Shows the system permission prompt if the user has not answered yet.
    /// Returns the resulting status.
    @discardableResult
    func requestAuthorization() async -> CLAuthorizationStatus {
        let status = manager.authorizationStatus
        authorizationStatus = status
        guard status == .notDetermined else { return status }
        return await withCheckedContinuation { continuation in
            authorizationWaiters.append(continuation)
            if authorizationWaiters.count == 1 {
                manager.requestWhenInUseAuthorization()
            }
        }
    }

    /// Returns the current coordinate, asking for permission first when needed.
    /// - Parameter maxAge: reuse the last fix when it is younger than this.
    func currentLocation(maxAge: TimeInterval = LocationService.reuseInterval) async throws -> Coordinate {
        if let lastCoordinate, let lastFixDate, Date().timeIntervalSince(lastFixDate) < maxAge {
            return lastCoordinate
        }
        let status = await requestAuthorization()
        switch status {
        case .authorizedWhenInUse, .authorizedAlways:
            break
        case .denied:
            throw LocationError.denied
        case .restricted:
            throw LocationError.restricted
        case .notDetermined:
            throw LocationError.denied
        @unknown default:
            throw LocationError.unavailable
        }
        return try await withCheckedThrowingContinuation { continuation in
            locationWaiters.append(continuation)
            if locationWaiters.count == 1 {
                isLocating = true
                manager.requestLocation()
                startTimeout()
            }
        }
    }

    /// Like `currentLocation()` but returns nil instead of throwing.
    func currentLocationIfAvailable() async -> Coordinate? {
        try? await currentLocation()
    }

    // MARK: - Continuation bookkeeping (main actor only)

    private func startTimeout() {
        timeoutTask?.cancel()
        timeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(LocationService.requestTimeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.finishLocation(.failure(LocationError.timeout))
        }
    }

    private func finishLocation(_ result: Result<Coordinate, Error>) {
        timeoutTask?.cancel()
        timeoutTask = nil
        isLocating = false
        if case .success(let coordinate) = result {
            lastCoordinate = coordinate
            lastFixDate = Date()
        }
        let waiters = locationWaiters
        locationWaiters.removeAll()
        for waiter in waiters {
            waiter.resume(with: result)
        }
    }

    private func handleAuthorizationChange(_ status: CLAuthorizationStatus) {
        authorizationStatus = status
        guard status != .notDetermined else { return }
        let waiters = authorizationWaiters
        authorizationWaiters.removeAll()
        for waiter in waiters {
            waiter.resume(returning: status)
        }
        if status == .denied || status == .restricted, !locationWaiters.isEmpty {
            finishLocation(.failure(status == .denied ? LocationError.denied : LocationError.restricted))
        }
    }

    private func handleLocations(_ coordinates: [Coordinate]) {
        guard let latest = coordinates.last else { return }
        if locationWaiters.isEmpty {
            lastCoordinate = latest
            lastFixDate = Date()
            return
        }
        finishLocation(.success(latest))
    }

    private func handleFailure(_ code: CLError.Code?) {
        if code == .locationUnknown {
            // Core Location keeps trying after this error; the timeout ends the wait if it never succeeds.
            return
        }
        guard !locationWaiters.isEmpty else { return }
        if code == .denied {
            finishLocation(.failure(LocationError.denied))
        } else {
            finishLocation(.failure(LocationError.unavailable))
        }
    }
}

extension LocationService: CLLocationManagerDelegate {
    // The manager is created on the main thread, so Core Location calls these on the main thread.

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        MainActor.assumeIsolated {
            self.handleAuthorizationChange(status)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        let coordinates = locations.map {
            Coordinate(latitude: $0.coordinate.latitude, longitude: $0.coordinate.longitude)
        }
        MainActor.assumeIsolated {
            self.handleLocations(coordinates)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        let code = (error as? CLError)?.code
        MainActor.assumeIsolated {
            self.handleFailure(code)
        }
    }
}
