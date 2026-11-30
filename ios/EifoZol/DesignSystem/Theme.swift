// Theme.swift — איפה זול? design tokens.
//
// Visual language: a supermarket receipt (paper, dashed rules, monospaced totals)
// plus the yellow shelf price tag. Ink is near-black, sale accents are red.
// System fonts only (SF / SF Hebrew); no bundled fonts, no asset catalog colors.
//
// PUBLIC API
//   Colors (all adapt to light/dark automatically):
//     Theme.Colors.background   screen background
//     Theme.Colors.panel        grouped / secondary background
//     Theme.Colors.paper        receipt paper, cards
//     Theme.Colors.ink          primary text
//     Theme.Colors.muted        secondary text
//     Theme.Colors.rule         hairlines, dashed receipt rules, borders
//     Theme.Colors.tag          shelf-tag yellow (price tag fill)
//     Theme.Colors.tagInk       text on `tag`
//     Theme.Colors.tagEdge      thin border around a tag
//     Theme.Colors.accent       bright yellow for primary buttons (same in both modes)
//     Theme.Colors.onAccent     text on `accent`
//     Theme.Colors.sale         sale red (totals, "מבצע")
//     Theme.Colors.onSale       text on `sale`
//     Theme.Colors.success      "below target" green
//     Theme.Colors.onSuccess    text on `success`
//     Theme.Colors.tint         app tint for system controls: `.tint(Theme.Colors.tint)`
//     Theme.Colors.skeleton     skeleton placeholder fill
//     Theme.Colors.clubFill     club badge / club band fill (text on it: `accent`)
//
//   Spacing (pt):   Theme.Spacing.xxs 2, xs 4, s 8, m 12, l 16, xl 24, xxl 32, screen 16
//   Radius (pt):    Theme.Radius.tag 4, chip 6, card 12, button 12
//   Metrics:        Theme.Metrics.minHitTarget 44, Theme.Metrics.hairline 1
//
//   Typography (Dynamic Type text styles, scale with the user's setting):
//     Theme.Typography.display, .title, .title2, .headline, .body, .bodyEmphasis,
//     .callout, .subheadline, .footnote, .caption, .captionEmphasis, .badge,
//     .priceLarge, .priceMedium, .priceSmall, .receipt, .receiptTotal
//     Usage: Text("איפה זול?").font(Theme.Typography.display)
//
//   Formatting (Hebrew, contract format "₪12.50"):
//     Theme.priceString(Decimal(string: "12.5")!)            -> "₪12.50"
//     Theme.amountString(Decimal(string: "1234.5")!)         -> "1,234.50" (no symbol)
//     Theme.shekelParts(Decimal(string: "12.9")!)            -> (shekels: 12, agorot: 90)
//     Theme.wholeShekelString(1249)                           -> "1,249"
//     Theme.priceAccessibilityLabel(Decimal(string: "12.5")!) -> "12 שקלים ו־50 אגורות"
//     Distances: DistanceFormatter.string(km:approximate:) / Store.distanceText (Formatters.swift)
//     Theme.unitName(forUnitType: "גרם")                      -> "ק״ג"  ("מ״ל" -> "ליטר", unknown -> nil)
//
//   View helpers:
//     .themeCard()                       paper card with hairline border and corner radius
//     .themeCard(padding: Theme.Spacing.m)
//     .themeScreenBackground()           fills the screen with Theme.Colors.background
//     .themeHebrewPreview()              RTL + he_IL locale, for #Preview blocks

import SwiftUI
import UIKit

enum Theme {

    // MARK: Colors

    enum Colors {
        static let background = dynamic(light: 0xFFFFFF, dark: 0x141210)
        static let panel = dynamic(light: 0xF7F4EC, dark: 0x1B1916)
        static let paper = dynamic(light: 0xFFFDF7, dark: 0x1E1C19)
        static let ink = dynamic(light: 0x151412, dark: 0xF2EFE8)
        static let muted = dynamic(light: 0x5C5850, dark: 0xB3ADA2)
        static let rule = dynamic(light: 0xE4DFD3, dark: 0x3A3630)
        static let tag = dynamic(light: 0xFFD21F, dark: 0x3A3110)
        static let tagInk = dynamic(light: 0x151412, dark: 0xFFE27A)
        static let tagEdge = dynamic(light: 0xE0B400, dark: 0x5C4D1A)
        static let accent = dynamic(light: 0xFFD21F, dark: 0xFFD21F)
        static let onAccent = dynamic(light: 0x151412, dark: 0x151412)
        static let sale = dynamic(light: 0xD7141F, dark: 0xFF5A5F)
        static let onSale = dynamic(light: 0xFFFFFF, dark: 0x141210)
        static let success = dynamic(light: 0x0F7A3D, dark: 0x4CC38A)
        static let onSuccess = dynamic(light: 0xFFFFFF, dark: 0x0D1F15)
        static let tint = dynamic(light: 0x151412, dark: 0xFFD21F)
        static let skeleton = dynamic(light: 0xECE7DC, dark: 0x2A2723)
        static let clubFill = dynamic(light: 0x151412, dark: 0x0B0A09)

        /// Builds a color that resolves per trait collection (light / dark).
        static func dynamic(light: UInt32, dark: UInt32) -> Color {
            Color(uiColor: UIColor { traits in
                traits.userInterfaceStyle == .dark ? UIColor(themeHex: dark) : UIColor(themeHex: light)
            })
        }
    }

    // MARK: Spacing, radii, metrics

    enum Spacing {
        static let xxs: CGFloat = 2
        static let xs: CGFloat = 4
        static let s: CGFloat = 8
        static let m: CGFloat = 12
        static let l: CGFloat = 16
        static let xl: CGFloat = 24
        static let xxl: CGFloat = 32
        /// Horizontal screen gutter.
        static let screen: CGFloat = 16
    }

    enum Radius {
        static let tag: CGFloat = 4
        static let chip: CGFloat = 6
        static let card: CGFloat = 12
        static let button: CGFloat = 12
    }

    enum Metrics {
        /// Apple HIG minimum hit target.
        static let minHitTarget: CGFloat = 44
        static let hairline: CGFloat = 1
    }

    // MARK: Typography

    enum Typography {
        static let display = Font.system(.largeTitle, design: .default, weight: .black)
        static let title = Font.system(.title, design: .default, weight: .bold)
        static let title2 = Font.system(.title2, design: .default, weight: .bold)
        static let headline = Font.system(.headline, design: .default, weight: .semibold)
        static let body = Font.system(.body)
        static let bodyEmphasis = Font.system(.body, design: .default, weight: .semibold)
        static let callout = Font.system(.callout)
        static let subheadline = Font.system(.subheadline)
        static let footnote = Font.system(.footnote)
        static let caption = Font.system(.caption)
        static let captionEmphasis = Font.system(.caption, design: .default, weight: .semibold)
        static let badge = Font.system(.caption2, design: .default, weight: .bold)

        static let priceLarge = Font.system(.largeTitle, design: .default, weight: .heavy).monospacedDigit()
        static let priceMedium = Font.system(.title2, design: .default, weight: .heavy).monospacedDigit()
        static let priceSmall = Font.system(.headline, design: .default, weight: .bold).monospacedDigit()

        /// Receipt line values (monospaced digits, receipt feel).
        static let receipt = Font.system(.subheadline, design: .monospaced, weight: .medium)
        static let receiptTotal = Font.system(.title3, design: .monospaced, weight: .bold)
    }

    // MARK: Formatting

    private static let hebrewLocale = Locale(identifier: "he_IL")

    /// "1,234.50" — two fraction digits, he_IL grouping, no currency symbol.
    static func amountString(_ value: Decimal) -> String {
        value.formatted(
            .number
                .precision(.fractionLength(2))
                .grouping(.automatic)
                .locale(hebrewLocale)
        )
    }

    /// "₪12.50" — the contract price format.
    static func priceString(_ value: Decimal) -> String {
        "₪" + amountString(value)
    }

    /// "1,249" — whole shekels with he_IL grouping (used by PriceTag's big digits).
    static func wholeShekelString(_ shekels: Int) -> String {
        shekels.formatted(.number.grouping(.automatic).locale(hebrewLocale))
    }

    /// Splits a price into whole shekels and agorot (0...99), rounded to 2 places.
    static func shekelParts(_ value: Decimal) -> (shekels: Int, agorot: Int) {
        var input = value
        var rounded = Decimal()
        NSDecimalRound(&rounded, &input, 2, .plain)
        let cents = NSDecimalNumber(decimal: rounded * 100).intValue
        let absCents = abs(cents)
        return (absCents / 100, absCents % 100)
    }

    /// VoiceOver label: "12 שקלים ו־50 אגורות", "שקל אחד", "90 אגורות".
    static func priceAccessibilityLabel(_ value: Decimal) -> String {
        let parts = shekelParts(value)
        let shekelText: String? = {
            switch parts.shekels {
            case 0: return nil
            case 1: return "שקל אחד"
            default: return "\(parts.shekels) שקלים"
            }
        }()
        let agorotText: String? = {
            switch parts.agorot {
            case 0: return nil
            case 1: return "אגורה אחת"
            default: return "\(parts.agorot) אגורות"
            }
        }()
        switch (shekelText, agorotText) {
        case let (s?, a?): return "\(s) ו־\(a)"
        case let (s?, nil): return s
        case let (nil, a?): return a
        case (nil, nil): return "0 שקלים"
        }
    }

    /// Maps a product's `unit_type` to the normalised unit used by `unit_price`
    /// (the API normalises to per kg or per liter). Returns "ק״ג", "ליטר" or nil.
    /// Same rule as everywhere else: `PriceUnit(unitType:)`.
    static func unitName(forUnitType unitType: String?) -> String? {
        PriceUnit(unitType: unitType)?.name
    }
}

// MARK: - View helpers

extension View {
    /// Paper card: padding, paper fill, hairline border, rounded corners.
    func themeCard(padding: CGFloat = Theme.Spacing.l) -> some View {
        self
            .padding(padding)
            .background(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(Theme.Colors.paper)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .strokeBorder(Theme.Colors.rule, lineWidth: Theme.Metrics.hairline)
            )
    }

    /// Fills behind the view with the screen background, edge to edge.
    func themeScreenBackground() -> some View {
        self.background(Theme.Colors.background.ignoresSafeArea())
    }

    /// Hebrew RTL environment for previews (the app root sets the same).
    func themeHebrewPreview() -> some View {
        self
            .environment(\.layoutDirection, .rightToLeft)
            .environment(\.locale, Locale(identifier: "he_IL"))
    }
}

// MARK: - Private

fileprivate extension UIColor {
    convenience init(themeHex hex: UInt32) {
        let r = CGFloat((hex >> 16) & 0xFF) / 255
        let g = CGFloat((hex >> 8) & 0xFF) / 255
        let b = CGFloat(hex & 0xFF) / 255
        self.init(red: r, green: g, blue: b, alpha: 1)
    }
}

// MARK: - Preview

private struct ThemeSwatch: View {
    let name: String
    let color: Color

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                .fill(color)
                .frame(width: 44, height: 28)
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                        .strokeBorder(Theme.Colors.rule, lineWidth: 1)
                )
            Text(name)
                .font(Theme.Typography.callout)
                .foregroundStyle(Theme.Colors.ink)
            Spacer(minLength: 0)
        }
    }
}

#Preview("Theme") {
    ScrollView {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            Text("איפה זול?")
                .font(Theme.Typography.display)
                .foregroundStyle(Theme.Colors.ink)
            Text("השוואת מחירים בסופר, לפי הנתונים שהרשתות מפרסמות.")
                .font(Theme.Typography.body)
                .foregroundStyle(Theme.Colors.muted)
            Text(Theme.priceString(Decimal(string: "1234.5") ?? 0))
                .font(Theme.Typography.priceLarge)
                .foregroundStyle(Theme.Colors.ink)
            Text((DistanceFormatter.string(km: 0.348) ?? "") + " · " + (DistanceFormatter.string(km: 2.43) ?? ""))
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.muted)

            ThemeSwatch(name: "background", color: Theme.Colors.background)
            ThemeSwatch(name: "panel", color: Theme.Colors.panel)
            ThemeSwatch(name: "paper", color: Theme.Colors.paper)
            ThemeSwatch(name: "ink", color: Theme.Colors.ink)
            ThemeSwatch(name: "muted", color: Theme.Colors.muted)
            ThemeSwatch(name: "tag", color: Theme.Colors.tag)
            ThemeSwatch(name: "accent", color: Theme.Colors.accent)
            ThemeSwatch(name: "sale", color: Theme.Colors.sale)
            ThemeSwatch(name: "success", color: Theme.Colors.success)
        }
        .padding(Theme.Spacing.screen)
    }
    .themeScreenBackground()
    .themeHebrewPreview()
}
