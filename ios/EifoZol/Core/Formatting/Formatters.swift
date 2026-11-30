import Foundation

/// Price strings for the UI: "₪12.50" (he_IL digits/grouping, 2 decimals, shekel sign first).
///
/// The he_IL `.currency` style would produce "‏12.50 ‏₪"; the contract wants "₪12.50",
/// so the number is formatted in he_IL and the sign is prefixed.
enum PriceFormatter {
    static let locale = Locale(identifier: "he_IL")
    static let shekel = "₪"

    private static let twoDigits = Decimal.FormatStyle(locale: locale)
        .precision(.fractionLength(2))
        .grouping(.automatic)

    private static let unitDigits = Decimal.FormatStyle(locale: locale)
        .precision(.fractionLength(2))
        .grouping(.automatic)

    /// "₪12.50"; negative values as "-₪3.00".
    static func string(_ price: Decimal) -> String {
        if price < 0 {
            return "-" + shekel + (-price).formatted(twoDigits)
        }
        return shekel + price.formatted(twoDigits)
    }

    /// "₪12.50", or `placeholder` for nil.
    static func string(_ price: Decimal?, placeholder: String = "—") -> String {
        guard let price else { return placeholder }
        return string(price)
    }

    /// "₪11.90–₪14.50", or a single price when both ends are equal.
    static func range(min: Decimal?, max: Decimal?) -> String {
        switch (min, max) {
        case let (low?, high?) where low != high:
            return "\(string(low))–\(string(high))"
        case let (low?, _):
            return string(low)
        case let (nil, high?):
            return string(high)
        case (nil, nil):
            return "—"
        }
    }

    /// Unit price, e.g. "₪9.47 לליטר" / "₪12.30 לק״ג".
    static func unitPrice(_ value: Decimal, unit: PriceUnit) -> String {
        shekel + value.formatted(unitDigits) + " " + unit.perName
    }

    /// Parses user input like "12.5", "12,50", "₪10" into a Decimal (nil when invalid or negative).
    static func parse(_ input: String) -> Decimal? {
        let cleaned = input
            .replacingOccurrences(of: shekel, with: "")
            .replacingOccurrences(of: ",", with: ".")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard let value = DecimalCoding.parse(cleaned), value >= 0 else { return nil }
        return value
    }
}

/// Quantities ("2", "1.5") in he_IL.
enum QuantityFormatter {
    private static let style = Decimal.FormatStyle(locale: PriceFormatter.locale)
        .precision(.fractionLength(0...3))
        .grouping(.never)

    static func string(_ qty: Decimal) -> String {
        qty.formatted(style)
    }

    /// "× 2"
    static func times(_ qty: Decimal) -> String {
        "× " + string(qty)
    }
}

/// The unit a `unit_price` is normalised to: per kilogram or per liter.
/// The single place that maps unit words to the unit-price label.
enum PriceUnit: String, Hashable, Sendable {
    case kilogram
    case liter

    /// From the API's per-row `unit_price_unit` (the parser's `Unit` values "kg" / "l").
    init?(apiValue: String?) {
        guard let raw = apiValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !raw.isEmpty else { return nil }
        switch raw {
        case "kg", "kilogram": self = .kilogram
        case "l", "liter", "litre", "ltr": self = .liter
        default: return nil
        }
    }

    /// From a product's `unit_type`. The parser writes "גרם", "קילוגרם", "מיליליטר",
    /// "ליטר", "יחידות", "מטרים", "ס\"מ"; only the weights and volumes have a unit price
    /// unit, everything else (units, meters, unknown) is nil.
    init?(unitType: String?) {
        guard let raw = unitType?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !raw.isEmpty else { return nil }
        let compact = raw
            .replacingOccurrences(of: "\"", with: "")
            .replacingOccurrences(of: "״", with: "")
            .replacingOccurrences(of: "'", with: "")
            .replacingOccurrences(of: "׳", with: "")
            .replacingOccurrences(of: ".", with: "")
            .replacingOccurrences(of: " ", with: "")
        let volume: Set<String> = [
            "ליטר", "ליטרים", "ל", "מל", "מיליליטר", "מיליליטרים",
            "l", "ml", "liter", "liters", "litre", "ltr",
        ]
        let weight: Set<String> = [
            "גרם", "גרמים", "גר", "ג", "קג", "קילו", "קילוגרם", "קילוגרמים",
            "kg", "g", "gr", "gram", "grams", "kilogram",
        ]
        if volume.contains(compact) || compact.contains("ליטר") {
            self = .liter
        } else if weight.contains(compact) || compact.contains("גרם") || compact.contains("קילו") {
            self = .kilogram
        } else {
            return nil
        }
    }

    /// "ק״ג" / "ליטר"
    var name: String {
        switch self {
        case .kilogram: return "ק״ג"
        case .liter: return "ליטר"
        }
    }

    /// "לק״ג" / "לליטר"
    var perName: String { "ל" + name }

    /// "קילוגרם" / "ליטר" for VoiceOver.
    var spokenName: String {
        switch self {
        case .kilogram: return "קילוגרם"
        case .liter: return "ליטר"
        }
    }
}

/// Distances: "850 מ׳", "2.4 ק״מ", "12 ק״מ". The one distance formatter of the app.
///
/// `approximate` is for stores whose location is only their city's centre (`geom_source`
/// "city", or not sent): a whole number of km with "כ־", and nil under
/// `approximateMinimumKm`, where the city-level distance says nothing about the store.
enum DistanceFormatter {
    static let approximateMinimumKm = 2.0

    static func string(km: Double?, approximate: Bool = false) -> String? {
        guard let km, km.isFinite, km >= 0 else { return nil }
        if approximate {
            guard km >= approximateMinimumKm else { return nil }
            return "כ־\(Int(km.rounded())) ק״מ"
        }
        if km < 1 {
            let meters = Int((km * 1000 / 10).rounded()) * 10
            return "\(meters) מ׳"
        }
        let style = FloatingPointFormatStyle<Double>(locale: PriceFormatter.locale)
            .precision(.fractionLength(km < 10 ? 1 : 0))
        return km.formatted(style) + " ק״מ"
    }

    /// VoiceOver text matching `string(km:approximate:)`: "350 מטרים", "2.4 קילומטרים",
    /// "בערך 12 קילומטרים".
    static func accessibilityLabel(km: Double?, approximate: Bool = false) -> String? {
        guard let km, km.isFinite, km >= 0 else { return nil }
        if approximate {
            guard km >= approximateMinimumKm else { return nil }
            return "בערך \(Int(km.rounded())) קילומטרים"
        }
        if km < 1 {
            let meters = Int((km * 1000 / 10).rounded()) * 10
            return "\(meters) מטרים"
        }
        let style = FloatingPointFormatStyle<Double>(locale: PriceFormatter.locale)
            .precision(.fractionLength(km < 10 ? 1 : 0))
        return km.formatted(style) + " קילומטרים"
    }

    /// "10 ק״מ" for radius controls.
    static func radius(_ km: Double) -> String {
        let style = FloatingPointFormatStyle<Double>(locale: PriceFormatter.locale)
            .precision(.fractionLength(0...1))
        return km.formatted(style) + " ק״מ"
    }
}

/// Dates in Hebrew (Israel time).
enum DateFormatting {
    static let israelTimeZone = TimeZone(identifier: "Asia/Jerusalem") ?? .current

    private static var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.locale = PriceFormatter.locale
        calendar.timeZone = israelTimeZone
        return calendar
    }

    /// "29.11.2026"
    static func day(_ date: Date) -> String {
        let style = Date.FormatStyle(
            date: .numeric, time: .omitted,
            locale: PriceFormatter.locale, calendar: calendar, timeZone: israelTimeZone
        )
        return date.formatted(style)
    }

    /// "29.11.2026, 13:07"
    static func dayTime(_ date: Date) -> String {
        let style = Date.FormatStyle(
            date: .numeric, time: .shortened,
            locale: PriceFormatter.locale, calendar: calendar, timeZone: israelTimeZone
        )
        return date.formatted(style)
    }

    /// "נוב׳ 26" style month label for charts.
    static func monthShort(_ date: Date) -> String {
        let style = Date.FormatStyle(locale: PriceFormatter.locale, calendar: calendar, timeZone: israelTimeZone)
            .month(.abbreviated)
            .year(.twoDigits)
        return date.formatted(style)
    }

    /// "לפני 5 דקות" relative to now.
    static func relative(_ date: Date) -> String {
        let style = Date.RelativeFormatStyle(
            presentation: .named, unitsStyle: .wide,
            locale: PriceFormatter.locale, calendar: calendar
        )
        return style.format(date)
    }

    /// "עודכן לפני 5 דקות"
    static func updated(_ date: Date) -> String {
        "עודכן " + relative(date)
    }

    /// Promotion validity: "בתוקף עד 31.12.2026"; nil when there is no end date.
    static func validUntil(_ end: Date?) -> String? {
        guard let end else { return nil }
        return "בתוקף עד " + day(end)
    }
}
