// ReceiptCard.swift — supermarket-receipt container for basket totals.
//
// PUBLIC API
//   ReceiptCard(title: String? = nil, subtitle: String? = nil, showsBarcode: Bool = false,
//               @ViewBuilder content: () -> Content)
//     Paper fill, scalloped (torn) bottom edge, soft shadow, centered header.
//   ReceiptDivider()                                   dashed rule between sections
//   ReceiptLine(_ title: String, detail: String? = nil, value: String,
//               tone: ReceiptLine.Tone = .normal)       one line item, value on the trailing side
//   ReceiptLine(_ title: String, detail: String? = nil, amount: Decimal,
//               originalAmount: Decimal? = nil, tone: ReceiptLine.Tone = .normal)
//     Tones: .normal (ink), .muted, .sale (red), .missing (muted, strikethrough title)
//   ReceiptTotal(_ title: String = "סה״כ", amount: Decimal)   bold total in sale red
//   ReceiptBarcode()                                   decorative barcode strip (hidden from VoiceOver)
//
//   Example (basket result for one store):
//     ReceiptCard(title: "רמי לוי תלפיות", subtitle: "ירושלים · 2.4 ק״מ", showsBarcode: true) {
//         ForEach(basket.lines) { line in
//             ReceiptLine(line.nameHe, detail: "× " + qtyText, amount: line.lineTotal)
//         }
//         ForEach(basket.missing, id: \.self) { code in
//             ReceiptLine(code, value: "חסר", tone: .missing)
//         }
//         ReceiptDivider()
//         ReceiptLine("קנס על פריטים חסרים", amount: basket.penalty, tone: .muted)
//         ReceiptTotal(amount: basket.total)
//     }
//
// Content is laid out in a leading-aligned VStack with 6pt spacing. Values use monospaced
// digits. Full width; place it in a padded ScrollView / List row.

import SwiftUI

struct ReceiptCard<Content: View>: View {
    private let title: String?
    private let subtitle: String?
    private let showsBarcode: Bool
    private let content: Content

    init(
        title: String? = nil,
        subtitle: String? = nil,
        showsBarcode: Bool = false,
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.subtitle = subtitle
        self.showsBarcode = showsBarcode
        self.content = content()
    }

    @ScaledMetric(relativeTo: .body) private var padding: CGFloat = 18

    private let toothRadius: CGFloat = 7
    private let toothPitch: CGFloat = 16

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if title != nil || subtitle != nil {
                VStack(spacing: Theme.Spacing.xxs) {
                    if let title {
                        Text(title)
                            .font(Theme.Typography.headline)
                            .foregroundStyle(Theme.Colors.ink)
                            .accessibilityAddTraits(.isHeader)
                    }
                    if let subtitle {
                        Text(subtitle)
                            .font(Theme.Typography.footnote)
                            .foregroundStyle(Theme.Colors.muted)
                    }
                }
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                ReceiptDivider()
            }

            content

            if showsBarcode {
                ReceiptBarcode()
                    .padding(.top, Theme.Spacing.s)
            }
        }
        .padding(.horizontal, padding)
        .padding(.top, padding)
        .padding(.bottom, padding + toothRadius)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            ReceiptPaperShape(toothRadius: toothRadius, toothPitch: toothPitch)
                .fill(Theme.Colors.paper)
                .shadow(color: Color.black.opacity(0.08), radius: 0, x: 0, y: 2)
                .shadow(color: Color.black.opacity(0.06), radius: 10, x: 0, y: 4)
        )
        .overlay(
            ReceiptPaperShape(toothRadius: toothRadius, toothPitch: toothPitch)
                .stroke(Theme.Colors.rule.opacity(0.7), lineWidth: Theme.Metrics.hairline)
        )
        .accessibilityElement(children: .contain)
    }
}

struct ReceiptDivider: View {
    var body: some View {
        ReceiptDashLine()
            .stroke(Theme.Colors.rule, style: StrokeStyle(lineWidth: 2, lineCap: .butt, dash: [5, 4]))
            .frame(height: 2)
            .padding(.vertical, Theme.Spacing.xs)
            .accessibilityHidden(true)
    }
}

struct ReceiptLine: View {
    enum Tone {
        case normal
        case muted
        case sale
        case missing
    }

    private let title: String
    private let detail: String?
    private let value: String
    private let valueAccessibility: String
    private let originalValue: String?
    private let tone: Tone

    init(_ title: String, detail: String? = nil, value: String, tone: Tone = .normal) {
        self.title = title
        self.detail = detail
        self.value = value
        self.valueAccessibility = value
        self.originalValue = nil
        self.tone = tone
    }

    init(
        _ title: String,
        detail: String? = nil,
        amount: Decimal,
        originalAmount: Decimal? = nil,
        tone: Tone = .normal
    ) {
        self.title = title
        self.detail = detail
        self.value = Theme.priceString(amount)
        var spoken = Theme.priceAccessibilityLabel(amount)
        if let originalAmount, originalAmount > amount {
            self.originalValue = Theme.priceString(originalAmount)
            spoken += ", במקום " + Theme.priceAccessibilityLabel(originalAmount)
        } else {
            self.originalValue = nil
        }
        self.valueAccessibility = spoken
        self.tone = tone
    }

    private var titleColor: Color {
        switch tone {
        case .normal, .sale: return Theme.Colors.ink
        case .muted, .missing: return Theme.Colors.muted
        }
    }

    private var valueColor: Color {
        switch tone {
        case .normal: return Theme.Colors.ink
        case .muted, .missing: return Theme.Colors.muted
        case .sale: return Theme.Colors.sale
        }
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(titleColor)
                    .strikethrough(tone == .missing, color: Theme.Colors.muted)
                if let detail, !detail.isEmpty {
                    Text(detail)
                        .font(Theme.Typography.caption.monospacedDigit())
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)

            VStack(alignment: .trailing, spacing: 1) {
                Text(value)
                    .font(Theme.Typography.receipt)
                    .foregroundStyle(valueColor)
                    .fontWeight(.bold)
                if let originalValue {
                    Text(originalValue)
                        .font(Theme.Typography.caption.monospacedDigit())
                        .foregroundStyle(Theme.Colors.muted)
                        .strikethrough(true, color: Theme.Colors.muted)
                }
            }
            .lineLimit(1)
            .fixedSize()
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
    }

    private var accessibilityText: String {
        var parts = [title]
        if let detail, !detail.isEmpty { parts.append(detail) }
        parts.append(valueAccessibility)
        return parts.joined(separator: ", ")
    }
}

struct ReceiptTotal: View {
    private let title: String
    private let amount: Decimal

    init(_ title: String = "סה״כ", amount: Decimal) {
        self.title = title
        self.amount = amount
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.m) {
            Text(title)
                .font(Theme.Typography.title2)
                .foregroundStyle(Theme.Colors.ink)
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(Theme.priceString(amount))
                .font(Theme.Typography.receiptTotal)
                .foregroundStyle(Theme.Colors.sale)
                .lineLimit(1)
                .fixedSize()
        }
        .padding(.top, Theme.Spacing.xs)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title + ", " + Theme.priceAccessibilityLabel(amount))
    }
}

struct ReceiptBarcode: View {
    /// Bar widths in points, alternating bar / gap; fixed so it never changes between renders.
    private static let pattern: [CGFloat] = [2, 2, 1, 3, 3, 1, 1, 2, 2, 1, 3, 2, 1, 1, 2, 3, 1, 2, 3, 1, 2, 1, 1, 3]

    var body: some View {
        Canvas { context, size in
            var x: CGFloat = 0
            var index = 0
            var isBar = true
            while x < size.width {
                let width = ReceiptBarcode.pattern[index % ReceiptBarcode.pattern.count]
                if isBar {
                    let rect = CGRect(x: x, y: 0, width: min(width, size.width - x), height: size.height)
                    context.fill(Path(rect), with: .color(Theme.Colors.ink))
                }
                x += width
                index += 1
                isBar.toggle()
            }
        }
        .frame(height: 34)
        .frame(maxWidth: .infinity)
        .accessibilityHidden(true)
    }
}

// MARK: - Private shapes

/// Straight horizontal line through the middle of the rect.
private struct ReceiptDashLine: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: rect.minX, y: rect.midY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.midY))
        return path
    }
}

/// Rectangle whose bottom edge has semicircular bites (torn receipt). Bites are centered
/// on the bottom edge, `toothPitch` apart, radius `toothRadius`; the pattern is centered
/// horizontally so both corners look the same.
private struct ReceiptPaperShape: Shape {
    let toothRadius: CGFloat
    let toothPitch: CGFloat

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let r = min(toothRadius, toothPitch / 2)
        let bottom = rect.maxY
        // Cubic approximation constant for a quarter circle.
        let k: CGFloat = 0.5522847498 * r

        path.move(to: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: bottom))

        let count = max(0, Int((rect.width - 2) / toothPitch))
        let used = CGFloat(count) * toothPitch
        let inset = (rect.width - used) / 2

        // Walk the bottom edge from maxX to minX, carving a semicircle upward per tooth.
        var index = count - 1
        while index >= 0 {
            let cx = rect.minX + inset + CGFloat(index) * toothPitch + toothPitch / 2
            path.addLine(to: CGPoint(x: cx + r, y: bottom))
            path.addCurve(
                to: CGPoint(x: cx, y: bottom - r),
                control1: CGPoint(x: cx + r, y: bottom - k),
                control2: CGPoint(x: cx + k, y: bottom - r)
            )
            path.addCurve(
                to: CGPoint(x: cx - r, y: bottom),
                control1: CGPoint(x: cx - k, y: bottom - r),
                control2: CGPoint(x: cx - r, y: bottom - k)
            )
            index -= 1
        }

        path.addLine(to: CGPoint(x: rect.minX, y: bottom))
        path.closeSubpath()
        return path
    }
}

// MARK: - Preview

#Preview("Receipt card") {
    ScrollView {
        ReceiptCard(title: "רמי לוי תלפיות", subtitle: "ירושלים · 2.4 ק״מ", showsBarcode: true) {
            ReceiptLine("חלב תנובה 3% 1 ליטר", detail: "× 2", amount: Decimal(string: "13.8") ?? 0)
            ReceiptLine(
                "קפה טורקי עלית 200 גרם",
                detail: "מבצע 2 ב־24",
                amount: Decimal(string: "24") ?? 0,
                originalAmount: Decimal(string: "29.8"),
                tone: .sale
            )
            ReceiptLine("לחם אחיד פרוס", amount: Decimal(string: "7.9") ?? 0)
            ReceiptLine("שמן זית כתית 750 מ״ל", value: "חסר", tone: .missing)
            ReceiptDivider()
            ReceiptLine("קנס על פריט חסר", amount: Decimal(string: "25") ?? 0, tone: .muted)
            ReceiptTotal(amount: Decimal(string: "45.7") ?? 0)
        }
        .padding(Theme.Spacing.screen)
    }
    .background(Theme.Colors.panel.ignoresSafeArea())
    .themeHebrewPreview()
}
