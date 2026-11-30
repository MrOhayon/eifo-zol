import Foundation

/// Typed API failure with a Hebrew message for the user (`errorDescription`)
/// and the server's English `detail` kept for logs (`debugDetail`).
enum APIError: Error, LocalizedError, Hashable, Sendable {
    /// The configured server URL is not a valid http(s) URL.
    case invalidServerURL(String)
    /// No network connection.
    case offline
    /// Request timed out.
    case timeout
    /// TLS / host lookup / connection refused, etc.
    case cannotReachServer(String)
    /// 401 after a fresh device registration.
    case unauthorized
    /// 404 (unknown barcode, list, ...).
    case notFound(String?)
    /// 422 / 400 from the server.
    case invalidRequest(String?)
    /// 5xx.
    case server(status: Int, detail: String?)
    /// Any other non-2xx status.
    case unexpectedStatus(Int, String?)
    /// The response body did not match the expected JSON.
    case decoding(String)
    /// The task was cancelled (view disappeared, new search typed...). Usually not shown.
    case cancelled

    var errorDescription: String? {
        switch self {
        case .invalidServerURL:
            return "כתובת השרת בהגדרות אינה תקינה."
        case .offline:
            return "אין חיבור לאינטרנט. בדקו את החיבור ונסו שוב."
        case .timeout:
            return "השרת לא הגיב בזמן. נסו שוב בעוד רגע."
        case .cannotReachServer:
            return "לא הצלחנו להתחבר לשרת. בדקו את כתובת השרת בהגדרות."
        case .unauthorized:
            return "לא הצלחנו לזהות את המכשיר מול השרת. נסו שוב."
        case .notFound:
            return "לא מצאנו את מה שחיפשתם."
        case .invalidRequest:
            return "הבקשה לא התקבלה בשרת. בדקו את הנתונים ונסו שוב."
        case .server:
            return "תקלה זמנית בשרת. נסו שוב מאוחר יותר."
        case .unexpectedStatus:
            return "התקבלה תשובה לא צפויה מהשרת."
        case .decoding:
            return "התקבל מידע לא תקין מהשרת. ייתכן שהאפליקציה צריכה עדכון."
        case .cancelled:
            return "הבקשה בוטלה."
        }
    }

    /// Technical detail for logs / a debug section; never localized.
    var debugDetail: String? {
        switch self {
        case .invalidServerURL(let value): return "Invalid server URL: \(value)"
        case .cannotReachServer(let value): return value
        case .notFound(let detail), .invalidRequest(let detail): return detail
        case .server(let status, let detail): return "HTTP \(status): \(detail ?? "")"
        case .unexpectedStatus(let status, let detail): return "HTTP \(status): \(detail ?? "")"
        case .decoding(let value): return value
        case .offline, .timeout, .unauthorized, .cancelled: return nil
        }
    }

    /// True for failures where showing cached data is the right fallback.
    var isConnectivityProblem: Bool {
        switch self {
        case .offline, .timeout, .cannotReachServer: return true
        default: return false
        }
    }

    var isNotFound: Bool {
        if case .notFound = self { return true }
        return false
    }

    var isCancelled: Bool {
        if case .cancelled = self { return true }
        return false
    }

    /// Maps any error thrown by the networking stack into an APIError.
    static func wrap(_ error: Error) -> APIError {
        if let apiError = error as? APIError { return apiError }
        if error is CancellationError { return .cancelled }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .cancelled:
                return .cancelled
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed, .internationalRoamingOff:
                return .offline
            case .timedOut:
                return .timeout
            default:
                return .cannotReachServer(urlError.localizedDescription)
            }
        }
        if let decodingError = error as? DecodingError {
            return .decoding(describe(decodingError))
        }
        return .cannotReachServer(error.localizedDescription)
    }

    private static func describe(_ error: DecodingError) -> String {
        func path(_ context: DecodingError.Context) -> String {
            context.codingPath.map { key in key.intValue.map { String($0) } ?? key.stringValue }.joined(separator: ".")
        }
        switch error {
        case .typeMismatch(let type, let context):
            return "Type mismatch for \(type) at \(path(context)): \(context.debugDescription)"
        case .valueNotFound(let type, let context):
            return "Missing value for \(type) at \(path(context)): \(context.debugDescription)"
        case .keyNotFound(let key, let context):
            return "Missing key \(key.stringValue) at \(path(context))"
        case .dataCorrupted(let context):
            return "Corrupted data at \(path(context)): \(context.debugDescription)"
        @unknown default:
            return String(describing: error)
        }
    }
}

/// Error-only helper so views can write `Text(error.userMessage)` for any Error.
extension Error {
    var userMessage: String {
        if let apiError = self as? APIError {
            return apiError.errorDescription ?? "אירעה שגיאה."
        }
        if let localized = self as? LocalizedError, let description = localized.errorDescription {
            return description
        }
        return APIError.wrap(self).errorDescription ?? "אירעה שגיאה."
    }
}
