// SegmentedChannelPicker.swift — "בסניף" / "באתר" segmented control.
//
// PUBLIC API
//   Uses the models' `StoreChannel` (Core/Models/CatalogModels.swift: .store / .online,
//   `.title` = "בסניף" / "באתר").
//   SegmentedChannelPicker(selection: Binding<StoreChannel>,
//                          counts: [StoreChannel: Int] = [:],     // optional "בסניף 12"
//                          available: Set<StoreChannel> = all)    // unavailable segments disabled
//
//   Example (product detail, both channels exist):
//     @State private var channel: StoreChannel = .store
//     SegmentedChannelPicker(selection: $channel,
//                            counts: [.store: storePrices.count, .online: onlinePrices.count])
//     let shown = detail.prices.filter { $0.store.channel == channel }
//
// Shelf-yellow thumb slides between segments (no slide under Reduce Motion), 44pt tall,
// selection haptic. VoiceOver sees a native segmented picker labelled "ערוץ קנייה".

import SwiftUI

struct SegmentedChannelPicker: View {
    @Binding private var selection: StoreChannel
    private let counts: [StoreChannel: Int]
    private let available: Set<StoreChannel>

    @Namespace private var thumbNamespace
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(
        selection: Binding<StoreChannel>,
        counts: [StoreChannel: Int] = [:],
        available: Set<StoreChannel> = Set(StoreChannel.allCases)
    ) {
        self._selection = selection
        self.counts = counts
        self.available = available
    }

    var body: some View {
        HStack(spacing: Theme.Spacing.xxs) {
            ForEach(StoreChannel.allCases) { segment in
                segmentButton(segment)
            }
        }
        .padding(3)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                .fill(Theme.Colors.panel)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                .strokeBorder(Theme.Colors.rule, lineWidth: Theme.Metrics.hairline)
        )
        .sensoryFeedback(.selection, trigger: selection)
        .accessibilityRepresentation {
            Picker("ערוץ קנייה", selection: $selection) {
                ForEach(StoreChannel.allCases.filter { available.contains($0) }) { segment in
                    Text(label(for: segment)).tag(segment)
                }
            }
            .pickerStyle(.segmented)
        }
    }

    private static func systemImage(for segment: StoreChannel) -> String {
        switch segment {
        case .store: return "storefront"
        case .online: return "shippingbox"
        }
    }

    private func label(for segment: StoreChannel) -> String {
        if let count = counts[segment] {
            return segment.title + " · " + String(count)
        }
        return segment.title
    }

    private func segmentButton(_ segment: StoreChannel) -> some View {
        let isSelected = segment == selection
        let isAvailable = available.contains(segment)
        return Button {
            guard isAvailable, segment != selection else { return }
            if reduceMotion {
                selection = segment
            } else {
                withAnimation(.spring(response: 0.3, dampingFraction: 0.85)) {
                    selection = segment
                }
            }
        } label: {
            HStack(spacing: Theme.Spacing.xs) {
                Image(systemName: SegmentedChannelPicker.systemImage(for: segment))
                    .imageScale(.small)
                Text(segment.title)
                if let count = counts[segment] {
                    Text(String(count))
                        .monospacedDigit()
                        .foregroundStyle(isSelected ? Theme.Colors.onAccent.opacity(0.7) : Theme.Colors.muted)
                }
            }
            .font(isSelected ? Theme.Typography.bodyEmphasis : Theme.Typography.body)
            .foregroundStyle(isSelected ? Theme.Colors.onAccent : Theme.Colors.ink)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            .frame(maxWidth: .infinity, minHeight: Theme.Metrics.minHitTarget - 6)
            .background {
                if isSelected {
                    RoundedRectangle(cornerRadius: Theme.Radius.button - 3, style: .continuous)
                        .fill(Theme.Colors.accent)
                        .matchedGeometryEffect(id: "channelThumb", in: thumbNamespace)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!isAvailable)
        .opacity(isAvailable ? 1 : 0.4)
    }
}

// MARK: - Preview

private struct SegmentedChannelPickerPreview: View {
    @State private var selection: StoreChannel = .store

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.l) {
            SegmentedChannelPicker(selection: $selection)
            SegmentedChannelPicker(selection: $selection, counts: [.store: 37, .online: 4])
            SegmentedChannelPicker(selection: $selection, available: [.store])
            Text("נבחר: " + selection.title)
                .font(Theme.Typography.callout)
                .foregroundStyle(Theme.Colors.muted)
        }
        .padding(Theme.Spacing.screen)
    }
}

#Preview("Channel picker") {
    SegmentedChannelPickerPreview()
        .themeScreenBackground()
        .themeHebrewPreview()
}
