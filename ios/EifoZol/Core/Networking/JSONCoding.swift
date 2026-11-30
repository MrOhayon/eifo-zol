import Foundation

// MARK: - Decimal <-> JSON string helpers
//
// The API emits every price, quantity and unit price as a JSON string ("12.50").
// These helpers decode such strings into `Decimal` (falling back to a JSON number
// for tolerance) and encode `Decimal` back into strings for request bodies.

enum DecimalCoding {
    static let posix = Locale(identifier: "en_US_POSIX")

    /// Parses a decimal string such as "12.50", "-3", "0.4700", ".5" or Python's
    /// exponent form "1E+1" / "2.5e-3".
    /// Returns nil for empty strings or strings that are not fully numeric.
    static func parse(_ raw: String) -> Decimal? {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        let chars = Array(text)
        var index = 0
        if index < chars.count, chars[index] == "-" || chars[index] == "+" { index += 1 }
        var mantissaDigits = 0
        var sawDot = false
        while index < chars.count {
            let char = chars[index]
            if char.isASCII, char.isNumber {
                mantissaDigits += 1
            } else if char == "." && !sawDot {
                sawDot = true
            } else {
                break
            }
            index += 1
        }
        guard mantissaDigits > 0 else { return nil }
        if index < chars.count, chars[index] == "e" || chars[index] == "E" {
            index += 1
            if index < chars.count, chars[index] == "-" || chars[index] == "+" { index += 1 }
            var exponentDigits = 0
            while index < chars.count, chars[index].isASCII, chars[index].isNumber {
                exponentDigits += 1
                index += 1
            }
            guard exponentDigits > 0 else { return nil }
        }
        guard index == chars.count else { return nil }
        return Decimal(string: text, locale: posix)
    }

    /// Formats a decimal for the wire. `scale` = fixed number of fraction digits
    /// (e.g. 2 for prices), nil = shortest exact representation (e.g. "2", "1.5").
    static func string(_ value: Decimal, scale: Int? = nil) -> String {
        guard let scale else {
            return NSDecimalNumber(decimal: value).description(withLocale: posix)
        }
        var input = value
        var rounded = Decimal()
        NSDecimalRound(&rounded, &input, scale, .plain)
        var text = NSDecimalNumber(decimal: rounded).description(withLocale: posix)
        guard scale > 0 else { return text }
        if let dot = text.firstIndex(of: ".") {
            let fractionCount = text.distance(from: text.index(after: dot), to: text.endIndex)
            if fractionCount < scale {
                text += String(repeating: "0", count: scale - fractionCount)
            }
        } else {
            text += "." + String(repeating: "0", count: scale)
        }
        return text
    }
}

extension KeyedDecodingContainer {
    func decodeDecimal(forKey key: Key) throws -> Decimal {
        if let text = try? decode(String.self, forKey: key) {
            guard let value = DecimalCoding.parse(text) else {
                throw DecodingError.dataCorruptedError(
                    forKey: key, in: self,
                    debugDescription: "Expected a decimal string, got \"\(text)\""
                )
            }
            return value
        }
        return try decode(Decimal.self, forKey: key)
    }

    func decodeDecimalIfPresent(forKey key: Key) throws -> Decimal? {
        guard contains(key), try !decodeNil(forKey: key) else { return nil }
        return try decodeDecimal(forKey: key)
    }
}

extension KeyedEncodingContainer {
    mutating func encodeDecimal(_ value: Decimal, forKey key: Key, scale: Int? = nil) throws {
        try encode(DecimalCoding.string(value, scale: scale), forKey: key)
    }

    /// Encodes nil as an explicit JSON null (the API uses null to clear a value,
    /// e.g. `target_price`).
    mutating func encodeDecimalOrNull(_ value: Decimal?, forKey key: Key, scale: Int? = nil) throws {
        if let value {
            try encodeDecimal(value, forKey: key, scale: scale)
        } else {
            try encodeNil(forKey: key)
        }
    }
}

// MARK: - Dates

/// Parses the date strings the backend emits:
/// - "2026-11-29T13:07:15Z"
/// - "2026-11-29T13:07:15.123456Z" / "+00:00" / "+0200" (any number of fraction digits)
/// - "2026-11-29T13:07:15" (no zone = UTC)
/// - "2026-11-29 13:07:15+00:00" (space separator)
/// - "2026-01-01" (date only = midnight UTC)
enum ISODate {
    private static let utc = TimeZone(identifier: "UTC") ?? TimeZone(secondsFromGMT: 0) ?? .current

    static func parse(_ raw: String) -> Date? {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        let chars = Array(text)
        var index = 0

        func readInt(_ count: Int) -> Int? {
            guard index + count <= chars.count else { return nil }
            var value = 0
            for offset in 0..<count {
                guard let digit = chars[index + offset].wholeNumberValue, chars[index + offset].isASCII else {
                    return nil
                }
                value = value * 10 + digit
            }
            index += count
            return value
        }

        func expect(_ char: Character) -> Bool {
            guard index < chars.count, chars[index] == char else { return false }
            index += 1
            return true
        }

        guard let year = readInt(4), expect("-"),
              let month = readInt(2), expect("-"),
              let day = readInt(2) else { return nil }

        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = day
        components.hour = 0
        components.minute = 0
        components.second = 0

        var offsetSeconds = 0
        var fraction: Double = 0

        if index < chars.count {
            guard chars[index] == "T" || chars[index] == "t" || chars[index] == " " else { return nil }
            index += 1
            guard let hour = readInt(2), expect(":"), let minute = readInt(2) else { return nil }
            components.hour = hour
            components.minute = minute
            if expect(":") {
                guard let second = readInt(2) else { return nil }
                components.second = second
            }
            if index < chars.count, chars[index] == "." || chars[index] == "," {
                index += 1
                var digits = ""
                while index < chars.count, chars[index].isASCII, chars[index].isNumber {
                    digits.append(chars[index])
                    index += 1
                }
                guard !digits.isEmpty else { return nil }
                // Keep millisecond precision; more digits add nothing for display.
                fraction = Double("0." + String(digits.prefix(6))) ?? 0
            }
            if index < chars.count {
                let zone = chars[index]
                if zone == "Z" || zone == "z" {
                    index += 1
                } else if zone == "+" || zone == "-" {
                    index += 1
                    guard let zoneHour = readInt(2) else { return nil }
                    _ = expect(":")
                    let zoneMinute = readInt(2) ?? 0
                    let magnitude = zoneHour * 3600 + zoneMinute * 60
                    offsetSeconds = zone == "+" ? magnitude : -magnitude
                } else {
                    return nil
                }
            }
            guard index == chars.count else { return nil }
        }

        let zone: TimeZone
        if offsetSeconds == 0 {
            zone = utc
        } else if let offsetZone = TimeZone(secondsFromGMT: offsetSeconds) {
            zone = offsetZone
        } else {
            return nil
        }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        components.timeZone = zone
        guard let date = calendar.date(from: components) else { return nil }
        return date.addingTimeInterval(fraction)
    }

    /// UTC, "2026-11-29T13:07:15.123Z".
    private static let outputStyle = Date.ISO8601FormatStyle(includingFractionalSeconds: true)

    static func string(_ date: Date) -> String {
        date.formatted(outputStyle)
    }
}

extension JSONDecoder {
    /// Decoder configured for the Eifo Zol API.
    static func eifoZol() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let text = try container.decode(String.self)
            guard let date = ISODate.parse(text) else {
                throw DecodingError.dataCorruptedError(
                    in: container, debugDescription: "Unrecognised date \"\(text)\""
                )
            }
            return date
        }
        return decoder
    }
}

extension JSONEncoder {
    /// Encoder configured for the Eifo Zol API (and for caching API models locally).
    static func eifoZol() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .custom { date, encoder in
            var container = encoder.singleValueContainer()
            try container.encode(ISODate.string(date))
        }
        return encoder
    }
}
