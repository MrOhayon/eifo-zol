// ChainBadge.swift — chain name badge with a deterministic color per chain id.
//
// PUBLIC API
//   ChainBadge(chainId: Int, name: String, style: ChainBadge.Style = .pill)
//     .pill      tinted capsule with the chain name ("שופרסל")
//     .monogram  36pt (scaled) circle with up to two initials ("רל" for "רמי לוי")
//   ChainBadge.color(for: chainId) -> Color   strong hue for that chain (text / fill)
//   ChainBadge.initials(for: name) -> String  monogram letters
//
//   Examples:
//     ChainBadge(chainId: store.chainId, name: store.chainName)
//     ChainBadge(chainId: 3, name: "רמי לוי", style: .monogram)
//     Circle().fill(ChainBadge.color(for: series.chainId))   // chart series color
//
// Colors come from a fixed 8-hue palette indexed by chainId, so a chain keeps its color
// across screens and launches. Pill text uses the strong hue on a 14% tint of it
// (passes 4.5:1 in both modes); monogram uses white / near-black text on the hue.

import SwiftUI

struct ChainBadge: View {
    enum Style {
        case pill
        case monogram
    }

    private let chainId: Int
    private let name: String
    private let style: Style

    init(chainId: Int, name: String, style: Style = .pill) {
        self.chainId = chainId
        self.name = name
        self.style = style
    }

    @ScaledMetric(relativeTo: .body) private var monogramSize: CGFloat = 36
    @ScaledMetric(relativeTo: .caption) private var pillHorizontalPadding: CGFloat = 8
    @ScaledMetric(relativeTo: .caption) private var pillVerticalPadding: CGFloat = 3

    var body: some View {
        switch style {
        case .pill:
            pill
        case .monogram:
            monogram
        }
    }

    private var pill: some View {
        let hue = ChainBadge.color(for: chainId)
        return Text(name)
            .font(Theme.Typography.captionEmphasis)
            .foregroundStyle(hue)
            .lineLimit(1)
            .padding(.horizontal, pillHorizontalPadding)
            .padding(.vertical, pillVerticalPadding)
            .background(Capsule(style: .continuous).fill(hue.opacity(0.14)))
            .overlay(Capsule(style: .continuous).strokeBorder(hue.opacity(0.35), lineWidth: Theme.Metrics.hairline))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("רשת " + name)
    }

    private var monogram: some View {
        let index = ChainBadge.paletteIndex(for: chainId)
        return Text(ChainBadge.initials(for: name))
            .font(Font.system(.subheadline, design: .default, weight: .heavy))
            .foregroundStyle(ChainBadge.onPalette[index])
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .padding(Theme.Spacing.xxs)
            .frame(width: monogramSize, height: monogramSize)
            .background(Circle().fill(ChainBadge.palette[index]))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("רשת " + name)
    }

    // MARK: Palette

    /// Strong hues; light values are dark enough for text on a light tint,
    /// dark values light enough for text on a dark tint.
    private static let palette: [Color] = [
        Theme.Colors.dynamic(light: 0x0B6E4F, dark: 0x5FD3A5), // green
        Theme.Colors.dynamic(light: 0x1D4ED8, dark: 0x7FA8FF), // blue
        Theme.Colors.dynamic(light: 0xB42318, dark: 0xFF8A80), // red
        Theme.Colors.dynamic(light: 0x7A3E9D, dark: 0xD3A6F2), // purple
        Theme.Colors.dynamic(light: 0xB54708, dark: 0xFFB26B), // orange
        Theme.Colors.dynamic(light: 0x0E7490, dark: 0x67D4EA), // teal
        Theme.Colors.dynamic(light: 0x9D174D, dark: 0xF59AC3), // magenta
        Theme.Colors.dynamic(light: 0x4D5B12, dark: 0xC5D86D), // olive
    ]

    /// Text color on top of a full-strength palette fill (monogram).
    private static let onPalette: [Color] = Array(
        repeating: Theme.Colors.dynamic(light: 0xFFFFFF, dark: 0x141210),
        count: 8
    )

    private static func paletteIndex(for chainId: Int) -> Int {
        let count = palette.count
        return ((chainId % count) + count) % count
    }

    /// Deterministic strong color for a chain (use for chart series, dots, accents).
    static func color(for chainId: Int) -> Color {
        palette[paletteIndex(for: chainId)]
    }

    /// First letters of up to the first two words: "רמי לוי" -> "רל", "שופרסל" -> "ש".
    static func initials(for name: String) -> String {
        let words = name
            .split(whereSeparator: { $0.isWhitespace || $0 == "-" || $0 == "־" })
            .filter { word in word.first.map { $0.isLetter || $0.isNumber } ?? false }
        let letters = words.prefix(2).compactMap { $0.first }
        if letters.isEmpty {
            return name.first.map { String($0) } ?? "?"
        }
        return String(letters)
    }
}

// MARK: - Preview

private struct ChainBadgePreviewItem: Identifiable {
    let id: Int
    let name: String
}

#Preview("Chain badges") {
    let chains: [ChainBadgePreviewItem] = [
        ChainBadgePreviewItem(id: 1, name: "שופרסל"),
        ChainBadgePreviewItem(id: 2, name: "רמי לוי"),
        ChainBadgePreviewItem(id: 3, name: "יוחננוף"),
        ChainBadgePreviewItem(id: 4, name: "ויקטורי"),
        ChainBadgePreviewItem(id: 5, name: "יינות ביתן וקרפור"),
        ChainBadgePreviewItem(id: 6, name: "מחסני השוק"),
        ChainBadgePreviewItem(id: 7, name: "טיב טעם"),
        ChainBadgePreviewItem(id: 8, name: "אושר עד"),
    ]
    ScrollView {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            ForEach(chains) { chain in
                HStack(spacing: Theme.Spacing.m) {
                    ChainBadge(chainId: chain.id, name: chain.name, style: .monogram)
                    ChainBadge(chainId: chain.id, name: chain.name)
                    Spacer(minLength: 0)
                }
            }
        }
        .padding(Theme.Spacing.screen)
    }
    .themeScreenBackground()
    .themeHebrewPreview()
}
