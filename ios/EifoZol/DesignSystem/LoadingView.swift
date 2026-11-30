// LoadingView.swift — skeleton placeholders with a shimmer that respects Reduce Motion.
//
// PUBLIC API
//   LoadingView(style: LoadingView.Style = .list(rows: 6))
//     .list(rows:)    rows shaped like StoreRow / search results (monogram, two lines, price tag)
//     .detail         product-detail shape (title block, price tag, a few rows)
//     .receipt        a ReceiptCard-like block of lines (basket results)
//   SkeletonBlock(width: CGFloat? = nil, height: CGFloat = 14, cornerRadius: CGFloat = Theme.Radius.chip)
//     A single placeholder bar; width nil = fill available width.
//   .themeShimmer(active: Bool = true)
//     Moving highlight masked to the view's own shape. Static under Reduce Motion.
//   .themeSkeleton(_ isLoading: Bool)
//     `.redacted(reason: .placeholder)` + shimmer + hit testing off while loading, so a
//     screen can render placeholder content in its real layout.
//
//   Examples:
//     if model.isLoading { LoadingView() }
//     LoadingView(style: .detail)
//     ResultsList(items: model.items.isEmpty ? .placeholders : model.items)
//         .themeSkeleton(model.isLoading)
//
// VoiceOver reads a LoadingView as a single "טוען…" element.

import SwiftUI

struct LoadingView: View {
    enum Style {
        case list(rows: Int)
        case detail
        case receipt
    }

    private let style: Style

    init(style: Style = .list(rows: 6)) {
        self.style = style
    }

    var body: some View {
        ScrollView {
            Group {
                switch style {
                case .list(let rows):
                    listSkeleton(rows: max(1, rows))
                case .detail:
                    detailSkeleton
                case .receipt:
                    receiptSkeleton
                }
            }
            .padding(Theme.Spacing.screen)
            .frame(maxWidth: .infinity, alignment: .top)
        }
        .scrollDisabled(true)
        .themeShimmer()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("טוען…")
        .accessibilityAddTraits(.updatesFrequently)
    }

    private func listSkeleton(rows: Int) -> some View {
        VStack(spacing: 0) {
            ForEach(0..<rows, id: \.self) { index in
                SkeletonRow(seed: index)
                if index < rows - 1 {
                    Rectangle()
                        .fill(Theme.Colors.rule)
                        .frame(height: Theme.Metrics.hairline)
                }
            }
        }
    }

    private var detailSkeleton: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.l) {
            SkeletonBlock(width: 220, height: 26)
            SkeletonBlock(width: 140, height: 14)
            HStack(spacing: Theme.Spacing.m) {
                SkeletonBlock(width: 110, height: 64, cornerRadius: Theme.Radius.tag)
                VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                    SkeletonBlock(width: 120, height: 14)
                    SkeletonBlock(width: 80, height: 12)
                }
            }
            SkeletonBlock(height: 36, cornerRadius: Theme.Radius.button)
            listSkeleton(rows: 3)
        }
    }

    private var receiptSkeleton: some View {
        VStack(spacing: Theme.Spacing.m) {
            SkeletonBlock(width: 160, height: 18)
            SkeletonBlock(width: 110, height: 12)
            ForEach(0..<5, id: \.self) { index in
                HStack {
                    SkeletonBlock(width: CGFloat(140 + (index * 37) % 80), height: 14)
                    Spacer(minLength: Theme.Spacing.l)
                    SkeletonBlock(width: 56, height: 14)
                }
            }
            HStack {
                SkeletonBlock(width: 70, height: 20)
                Spacer(minLength: Theme.Spacing.l)
                SkeletonBlock(width: 90, height: 20)
            }
        }
        .padding(Theme.Spacing.l)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.paper)
        )
    }
}

struct SkeletonBlock: View {
    var width: CGFloat? = nil
    var height: CGFloat = 14
    var cornerRadius: CGFloat = Theme.Radius.chip

    var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
            .fill(Theme.Colors.skeleton)
            .frame(width: width, height: height)
            .frame(maxWidth: width == nil ? .infinity : nil, alignment: .leading)
            .accessibilityHidden(true)
    }
}

extension View {
    /// Moving highlight across the view, masked to its shape. Static under Reduce Motion.
    func themeShimmer(active: Bool = true) -> some View {
        modifier(ThemeShimmerModifier(active: active))
    }

    /// Placeholder look while `isLoading`: redacted, shimmering, not interactive.
    func themeSkeleton(_ isLoading: Bool) -> some View {
        self
            .redacted(reason: isLoading ? .placeholder : [])
            .themeShimmer(active: isLoading)
            .allowsHitTesting(!isLoading)
    }
}

// MARK: - Private

private struct SkeletonRow: View {
    let seed: Int

    @ScaledMetric(relativeTo: .body) private var monogramSize: CGFloat = 36

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            Circle()
                .fill(Theme.Colors.skeleton)
                .frame(width: monogramSize, height: monogramSize)
            VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                SkeletonBlock(width: CGFloat(110 + (seed * 53) % 90), height: 14)
                SkeletonBlock(width: CGFloat(70 + (seed * 29) % 60), height: 11)
            }
            Spacer(minLength: Theme.Spacing.m)
            SkeletonBlock(width: 64, height: 40, cornerRadius: Theme.Radius.tag)
        }
        .padding(.vertical, Theme.Spacing.m)
        .frame(minHeight: Theme.Metrics.minHitTarget)
    }
}

private struct ThemeShimmerModifier: ViewModifier {
    let active: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme

    /// Seconds for one sweep.
    private let period: Double = 1.4

    @ViewBuilder
    func body(content: Content) -> some View {
        if active && !reduceMotion {
            content
                .overlay {
                    TimelineView(.animation) { context in
                        GeometryReader { proxy in
                            let width = proxy.size.width
                            let band = max(width * 0.45, 80)
                            let time = context.date.timeIntervalSinceReferenceDate
                            let phase = CGFloat(time.truncatingRemainder(dividingBy: period) / period)
                            LinearGradient(
                                colors: [
                                    Color.white.opacity(0),
                                    Color.white.opacity(colorScheme == .dark ? 0.10 : 0.55),
                                    Color.white.opacity(0),
                                ],
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                            .frame(width: band, height: proxy.size.height)
                            .offset(x: -band + phase * (width + band))
                        }
                    }
                    .mask { content }
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
                }
        } else {
            content
        }
    }
}

// MARK: - Preview

#Preview("Loading list") {
    LoadingView()
        .themeScreenBackground()
        .themeHebrewPreview()
}

#Preview("Loading detail") {
    LoadingView(style: .detail)
        .themeScreenBackground()
        .themeHebrewPreview()
}

#Preview("Loading receipt") {
    LoadingView(style: .receipt)
        .themeScreenBackground()
        .themeHebrewPreview()
}

#Preview("Skeleton modifier") {
    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
        Text("חלב תנובה 3% 1 ליטר")
            .font(Theme.Typography.headline)
        Text("תנובה")
            .font(Theme.Typography.subheadline)
        PriceText(Decimal(string: "6.9") ?? 0)
    }
    .padding(Theme.Spacing.screen)
    .themeSkeleton(true)
    .themeHebrewPreview()
}
